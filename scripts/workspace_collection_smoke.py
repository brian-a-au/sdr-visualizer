"""Collect Workspace usage from the installed wheel against a local Adobe stub.

The wheel is installed into a fresh virtual environment once for each optional
extra in ``pyproject.toml`` and once with all extras. Each environment then runs
the installed ``sdr-visualizer --collect-workspace-usage`` for every platform
that its extras support.

A stub module is placed in the environment's site-packages and loaded through a
``.pth`` file, so it runs at the start of the CLI process and of both collection
workers. The stub:

- makes every socket connect and every DNS lookup fail and records the attempt;
- answers each request that reaches the ``requests`` HTTP adapter with fixed
  synthetic data, and never calls the real adapter.

No request can therefore leave the machine. The check fails when a run makes no
request, reports a failed lookup, does not find the synthetic project, or when
any process tried to open a network connection.

Run after ``uv build``:

    uv run python scripts/workspace_collection_smoke.py dist/packages/
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures"
ORG = "STUB0000000000000000000@AdobeOrg"
COMPANY = "stubcompany"
PROJECT_ID = "stub-project"
PROJECT_NAME = "Synthetic stub project"
LOOKUP_FAILED = "Workspace lookup failed"
# Made-up values. The stub accepts any credential, and none can reach Adobe.
CREDENTIALS = {
    "ORG_ID": ORG,
    "CLIENT_ID": "stubclient0000000000000000000000",
    "SECRET": "stub-secret-not-a-real-value",
    "SCOPES": "openid,AdobeID,additional_info.projectedProductContext",
}
# Parent variables that could select another credential source.
DROPPED_VARIABLES = (
    "ORG_ID",
    "CLIENT_ID",
    "SECRET",
    "SCOPES",
    "SANDBOX",
    "AA_PROFILE",
    "CJA_PROFILE",
    "PYTHONPATH",
    "PYTHONHOME",
)
STUB_MODULE = "_sdr_visualizer_adobe_stub"

STUB_SOURCE = r'''"""Release check stub: no network, synthetic Adobe answers. Not shipped."""

import io
import json
import os
import socket

LOG = __LOG__
DATA = __DATA__


def record(kind, detail):
    entry = {"kind": kind, "pid": os.getpid(), "detail": str(detail)[:200]}
    with open(LOG, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\n")


def blocked(*args, **kwargs):
    record("network", [item for item in args if not isinstance(item, socket.socket)])
    raise OSError("network access is blocked by the release check stub")


# Block the network first, before anything else can fail.
socket.socket.connect = blocked
socket.socket.connect_ex = blocked
socket.create_connection = blocked
socket.getaddrinfo = blocked
record("loaded", "")


def project(platform):
    target = DATA[platform]
    return {
        "id": DATA["project_id"],
        "name": DATA["project_name"],
        "modified": "2026-01-01T00:00:00Z",
        "type": "project",
        "owner": {"name": "Synthetic owner"},
        "definition": {
            "workspaces": [
                {
                    "id": "w",
                    "panels": [
                        {
                            "id": "panel",
                            "rsid": target["instance_id"],
                            "subPanels": [
                                {
                                    "reportlet": {
                                        "type": "FreeformReportlet",
                                        "freeformTable": {
                                            "dimension": {"id": target["component"]},
                                            "staticRows": [],
                                        },
                                        "columnTree": {"nodes": []},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        },
    }


def page(platform):
    item = project(platform)
    return {
        "content": [{key: item[key] for key in ("id", "name", "modified")}],
        "number": 0,
        "lastPage": True,
        "totalPages": 1,
        "totalElements": 1,
    }


def answer(method, host, path):
    if method == "POST":
        if host == "ims-na1.adobelogin.com" and path == "/ims/token/v3":
            return {"access_token": "stub-token", "token_type": "bearer", "expires_in": 86399000}
        return None
    if host == "cja.adobe.io":
        platform, base = "cja", ""
    elif host == "analytics.adobe.io":
        platform, base = "aa", "/api/" + DATA["company"]
        if path == "/discovery/me":
            return {
                "imsOrgs": [
                    {"imsOrgId": DATA["org"], "companies": [{"globalCompanyId": DATA["company"]}]}
                ]
            }
        if path == base + "/reportsuites/collections/suites/" + DATA["aa"]["instance_id"]:
            return {"rsid": DATA["aa"]["instance_id"]}
    else:
        return None
    if platform == "cja" and path == "/data/dataviews/" + DATA["cja"]["instance_id"]:
        return {"id": DATA["cja"]["instance_id"]}
    if path == base + "/projects":
        return page(platform)
    if path == base + "/projects/" + DATA["project_id"]:
        return project(platform)
    return None


try:
    import requests.adapters
    import requests.exceptions
    import requests.models
    import requests.structures
except Exception:  # The base install has no requests. Sockets stay blocked.
    requests = None

if requests is not None:
    from urllib.parse import unquote, urlsplit

    def send(adapter, request, **kwargs):
        parts = urlsplit(request.url)
        path = unquote(parts.path)
        body = answer(request.method, parts.netloc, path)
        route = request.method + " " + parts.netloc + path
        record("request" if body is not None else "unknown", route)
        if body is None:
            raise requests.exceptions.ConnectionError("no stub answer for this route")
        response = requests.models.Response()
        response.status_code = 200
        response.reason = "OK"
        response.headers = requests.structures.CaseInsensitiveDict(
            {"Content-Type": "application/json"}
        )
        response.raw = io.BytesIO(json.dumps(body).encode("utf-8"))
        response.encoding = "utf-8"
        response.url = request.url
        response.request = request
        response.connection = adapter
        return response

    requests.adapters.HTTPAdapter.send = send
'''


class CollectionSmokeFailure(RuntimeError):
    """One installed collection run failed the check."""


def extras_from_pyproject(pyproject: Path = REPO / "pyproject.toml") -> list[str]:
    """Return the optional extra names in the order the project declares them."""
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    return list(project.get("optional-dependencies", {}))


def platform_of(extra: str) -> str:
    """Map an extra such as ``workspace-cja`` to its collection platform."""
    platform = extra.removeprefix("workspace-")
    if extra == platform or platform not in ("aa", "cja"):
        raise CollectionSmokeFailure(
            f"[{extra}] unknown extra; teach this check which collection it enables"
        )
    return platform


def install_sets(extras: list[str]) -> list[tuple[str, list[str], list[str]]]:
    """Return (label, extras, platforms): each extra alone, then all extras together."""
    sets = [(extra, [extra], [platform_of(extra)]) for extra in extras]
    if len(extras) > 1:
        sets.append(("all extras", list(extras), [platform_of(e) for e in extras]))
    return sets


def find_wheel(dist_dir: Path) -> Path:
    wheels = sorted(dist_dir.glob("*.whl"))
    if len(wheels) != 1:
        raise CollectionSmokeFailure(
            f"[artifacts] expected exactly one wheel in {dist_dir}, found {len(wheels)}"
        )
    return wheels[0].resolve()


def snapshot_target(platform: str) -> tuple[Path, str, str]:
    """Return the bundled fixture, its instance ID and its first dimension ID."""
    fixture = FIXTURES / f"{platform}_snapshot_clean.json"
    snapshot = json.loads(fixture.read_text(encoding="utf-8"))
    if platform == "cja":
        instance_id = snapshot["data_view"]["data_view_id"]
    else:
        instance_id = snapshot["report_suite"]["rsid"]
    return fixture, instance_id, snapshot["dimensions"][0]["id"]


def stub_source(log: Path) -> str:
    data = {"org": ORG, "company": COMPANY, "project_id": PROJECT_ID, "project_name": PROJECT_NAME}
    for platform in ("cja", "aa"):
        _, instance_id, component = snapshot_target(platform)
        data[platform] = {"instance_id": instance_id, "component": component}
    return STUB_SOURCE.replace("__LOG__", repr(str(log))).replace("__DATA__", repr(data))


def read_log(log: Path) -> list[dict]:
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def check_run(
    label: str,
    platform: str,
    *,
    returncode: int,
    stderr: str,
    evidence_path: Path,
    events: list[dict],
    component: str,
) -> int:
    """Raise unless one run collected through the stub; return its request count."""
    name = f"[{label}: {platform}]"
    network = [event["detail"] for event in events if event["kind"] == "network"]
    if network:
        raise CollectionSmokeFailure(f"{name} a process tried to open a connection: {network}")
    unknown = [event["detail"] for event in events if event["kind"] == "unknown"]
    if unknown:
        raise CollectionSmokeFailure(f"{name} requests with no stub answer: {unknown}")
    served = sum(event["kind"] == "request" for event in events)
    problems = [f"exit {returncode}"] if returncode != 0 else []
    if LOOKUP_FAILED in stderr:
        problems.append("reported a failed lookup")
    if served == 0:
        problems.append("made 0 requests")
    if problems:
        raise CollectionSmokeFailure(
            f"{name} the collection {' and '.join(problems)}; stderr: {stderr.strip()}"
        )
    loaded = {event["pid"] for event in events if event["kind"] == "loaded"}
    if len(loaded) < 3:
        raise CollectionSmokeFailure(
            f"{name} the stub ran in {len(loaded)} processes; expected the CLI and both workers"
        )
    if not evidence_path.is_file():
        raise CollectionSmokeFailure(f"{name} no usage evidence was written")
    collection = json.loads(evidence_path.read_text(encoding="utf-8"))["collection"]
    retrieval = collection.get("retrieval", {})
    if collection.get("failure") or retrieval.get("status") != "complete":
        raise CollectionSmokeFailure(
            f"{name} collection failure={collection.get('failure')!r} "
            f"retrieval status={retrieval.get('status')!r}"
        )
    if not retrieval.get("request_attempts"):
        raise CollectionSmokeFailure(f"{name} the evidence records 0 request attempts")
    results = json.loads(evidence_path.read_text(encoding="utf-8"))["results"]
    found = [
        result["projects"]
        for result in results
        if result["component"]["id"] == component and result["component"]["type"] == "dimension"
    ]
    if found != [[{"id": PROJECT_ID, "name": PROJECT_NAME}]]:
        raise CollectionSmokeFailure(f"{name} the stub project was not matched: {found!r}")
    return served


SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"


def network_jail(platform: str = sys.platform) -> list[str]:
    """Return an OS command prefix that denies all network access, when one works here.

    The stub already blocks every connection inside each Python process. This is a
    second wall for the platforms that offer one without extra privileges. Each
    prefix is tried once with ``true``, because it can fail where it exists, e.g.
    ``sandbox-exec`` inside another sandbox.
    """
    if platform == "darwin":
        tool, prefix = "sandbox-exec", ["sandbox-exec", "-p", SANDBOX_PROFILE]
    elif platform.startswith("linux"):
        tool, prefix = "unshare", ["unshare", "--net", "--map-root-user"]
    else:
        return []
    if not shutil.which(tool):
        return []
    probe = subprocess.run([*prefix, "true"], capture_output=True, check=False)
    return prefix if probe.returncode == 0 else []


# The probe aims only at targets that no real host can answer, so it reaches
# nothing even when the stub is missing and no jail exists. 192.0.2.1 is in the
# documentation range TEST-NET-1, and .invalid is a reserved name that never
# resolves. Each attempt must fail with the stub's own error.
PROBE_CODE = """
import socket
STUB = "blocked by the release check stub"
for attempt in (
    lambda: socket.create_connection(("192.0.2.1", 9), timeout=2),
    lambda: socket.getaddrinfo("sdr-visualizer-probe.invalid", 443),
):
    try:
        attempt()
    except OSError as error:
        if STUB not in str(error):
            raise SystemExit("the stub did not block the attempt: " + str(error))
    else:
        raise SystemExit("the stub did not block the attempt: a connection was opened")
"""


def probe_command(python: Path, jail: list[str]) -> list[str]:
    """Return the probe command, under the same jail as the collection."""
    return [*jail, str(python), "-c", PROBE_CODE]


def _venv_paths(venv: Path) -> tuple[Path, Path]:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe", venv / "Scripts" / "sdr-visualizer.exe"
    return venv / "bin" / "python", venv / "bin" / "sdr-visualizer"


def _site_packages(python: Path) -> Path:
    result = subprocess.run(
        [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(result.stdout.strip())


def _run(command: list[str], *, label: str, stage: str, cwd: Path, env: dict[str, str]):
    result = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, timeout=600, check=False
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "no output").strip()
        raise CollectionSmokeFailure(f"[{label}: {stage}] exit {result.returncode}: {detail}")
    return result


def smoke_install_set(
    wheel: Path,
    label: str,
    extras: list[str],
    platforms: list[str],
    *,
    uv: str,
    jail: list[str],
) -> int:
    """Install the wheel with *extras*, collect each platform; return the failure count."""
    failures = 0
    with tempfile.TemporaryDirectory(prefix="sdr-visualizer-collection-") as temp:
        root = Path(temp)
        venv, home, work = root / "venv", root / "home", root / "work"
        home.mkdir()
        work.mkdir()
        env = {key: value for key, value in os.environ.items() if key not in DROPPED_VARIABLES}
        env["PYTHONNOUSERSITE"] = "1"
        # The collection gets an empty home, so no profile or config file is found.
        run_env = {**env, **CREDENTIALS, "HOME": str(home), "USERPROFILE": str(home)}
        _run(
            [uv, "venv", "--python", sys.executable, str(venv)],
            label=label,
            stage="create environment",
            cwd=work,
            env=env,
        )
        python, console = _venv_paths(venv)
        requirement = f"{wheel}[{','.join(extras)}]"
        _run(
            [uv, "pip", "install", "--python", str(python), requirement],
            label=label,
            stage="install",
            cwd=work,
            env=env,
        )
        site = _site_packages(python)
        log = root / "stub-log.jsonl"
        (site / f"{STUB_MODULE}.py").write_text(stub_source(log), encoding="utf-8")
        (site / f"{STUB_MODULE}.pth").write_text(f"import {STUB_MODULE}\n", encoding="utf-8")
        # Prove that the block is active in this environment before any collection.
        _run(probe_command(python, jail), label=label, stage="probe", cwd=work, env=run_env)
        if [event["kind"] for event in read_log(log)] != ["loaded", "network", "network"]:
            raise CollectionSmokeFailure(f"[{label}: probe] the stub did not block a connection")
        for platform in platforms:
            fixture, _, component = snapshot_target(platform)
            run_dir = work / platform
            run_dir.mkdir()
            snapshot = run_dir / "snapshot.json"
            shutil.copy2(fixture, snapshot)
            report = run_dir / "report.html"
            command = [
                str(console),
                str(snapshot),
                "--collect-workspace-usage",
                "--workspace-usage-org",
                ORG,
                "--output",
                str(report),
            ]
            if platform == "aa":
                command += ["--workspace-usage-company", COMPANY]
            if log.exists():
                log.unlink()
            result = subprocess.run(
                [*jail, *command],
                cwd=run_dir,
                env=run_env,
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
            try:
                served = check_run(
                    label,
                    platform,
                    returncode=result.returncode,
                    stderr=result.stderr,
                    evidence_path=report.with_name("report.workspace-usage.json"),
                    events=read_log(log),
                    component=component,
                )
            except CollectionSmokeFailure as exc:
                failures += 1
                print(f"FAIL: {exc}", flush=True)
                continue
            print(
                f"OK: {label}: {platform} collection made {served} stubbed requests, "
                "0 network connections, and matched the stub project",
                flush=True,
            )
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path, help="Directory that holds exactly one wheel")
    parser.add_argument(
        "--extra",
        action="append",
        help="Check only this install set (an extra name or 'all extras'); repeatable",
    )
    args = parser.parse_args(argv)
    uv = shutil.which("uv")
    if not uv:
        print("FAIL: uv executable not found", file=sys.stderr)
        return 1
    try:
        wheel = find_wheel(args.dist.resolve())
        selected = install_sets(extras_from_pyproject())
        if args.extra:
            selected = [item for item in selected if item[0] in args.extra]
            if not selected:
                raise CollectionSmokeFailure(f"[arguments] no install set named {args.extra!r}")
        jail = network_jail()
        print(f"Python {sysconfig.get_python_version()}; wheel {wheel.name}")
        print(
            "Network: blocked in every Python process by the stub; OS wall: "
            + (jail[0] if jail else "none available here")
        )
        failures = sum(
            smoke_install_set(wheel, label, extras, platforms, uv=uv, jail=jail)
            for label, extras, platforms in selected
        )
    except (CollectionSmokeFailure, subprocess.TimeoutExpired) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if failures:
        print(f"FAIL: {failures} installed Workspace collection run(s) failed", file=sys.stderr)
        return 1
    print("OK: installed Workspace collection checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
