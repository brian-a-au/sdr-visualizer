"""Tests for the installed-wheel Workspace collection release check."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "workspace_collection_smoke.py"

spec = importlib.util.spec_from_file_location("workspace_collection_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def test_install_sets_cover_each_extra_alone_and_all_together():
    extras = smoke.extras_from_pyproject()
    assert extras == ["workspace-cja", "workspace-aa"]
    assert smoke.install_sets(extras) == [
        ("workspace-cja", ["workspace-cja"], ["cja"]),
        ("workspace-aa", ["workspace-aa"], ["aa"]),
        ("all extras", ["workspace-cja", "workspace-aa"], ["cja", "aa"]),
    ]


def test_an_unknown_extra_stops_the_check():
    with pytest.raises(smoke.CollectionSmokeFailure, match="unknown extra"):
        smoke.install_sets(["workspace-cja", "browser"])


def test_find_wheel_requires_exactly_one(tmp_path):
    with pytest.raises(smoke.CollectionSmokeFailure, match="found 0"):
        smoke.find_wheel(tmp_path)
    (tmp_path / "a.whl").touch()
    assert smoke.find_wheel(tmp_path) == (tmp_path / "a.whl").resolve()


def _evidence(tmp_path, *, failure=None, status="complete", attempts=4, projects=None):
    projects = (
        [{"id": smoke.PROJECT_ID, "name": smoke.PROJECT_NAME}] if projects is None else projects
    )
    collection = {"retrieval": {"status": status, "request_attempts": attempts}}
    if failure:
        collection["failure"] = failure
    path = tmp_path / "report.workspace-usage.json"
    path.write_text(
        json.dumps(
            {
                "collection": collection,
                "results": [
                    {
                        "component": {"type": "dimension", "id": "variables/evar1"},
                        "projects": projects,
                    }
                ],
            }
        )
    )
    return path


def _events(requests=4, processes=3, network=0, unknown=0):
    events = [{"kind": "loaded", "pid": pid, "detail": ""} for pid in range(processes)]
    events += [{"kind": "request", "pid": 1, "detail": "GET"}] * requests
    events += [{"kind": "network", "pid": 1, "detail": "host"}] * network
    events += [{"kind": "unknown", "pid": 1, "detail": "GET other"}] * unknown
    return events


def _check(tmp_path, *, returncode=0, stderr="", events=None, **evidence):
    return smoke.check_run(
        "set",
        "cja",
        returncode=returncode,
        stderr=stderr,
        evidence_path=_evidence(tmp_path, **evidence),
        events=_events() if events is None else events,
        component="variables/evar1",
    )


def test_a_collection_through_the_stub_passes(tmp_path):
    assert _check(tmp_path) == 4


@pytest.mark.parametrize(
    "overrides,message",
    [
        ({"events": _events(requests=0)}, "made 0 requests"),
        (
            {"stderr": "sdr-visualizer: warning: Workspace lookup failed; retaining"},
            "reported a failed lookup",
        ),
        ({"returncode": 3}, "exit 3"),
        ({"events": _events(network=1)}, "tried to open a connection"),
        ({"events": _events(unknown=1)}, "no stub answer"),
        ({"events": _events(processes=2)}, "the stub ran in 2 processes"),
        ({"failure": "collection_error"}, "collection failure='collection_error'"),
        ({"status": "partial"}, "retrieval status='partial'"),
        ({"attempts": 0}, "0 request attempts"),
        ({"projects": []}, "stub project was not matched"),
    ],
)
def test_each_failed_collection_fails_the_check(tmp_path, overrides, message):
    with pytest.raises(smoke.CollectionSmokeFailure, match=message):
        _check(tmp_path, **overrides)


def test_missing_evidence_fails_the_check(tmp_path):
    with pytest.raises(smoke.CollectionSmokeFailure, match="no usage evidence"):
        smoke.check_run(
            "set",
            "aa",
            returncode=0,
            stderr="",
            evidence_path=tmp_path / "absent.json",
            events=_events(),
            component="variables/evar1",
        )


def test_stub_blocks_connections_and_answers_only_known_routes(tmp_path):
    """Run the generated stub in its own interpreter, never in the test process."""
    log = tmp_path / "log.jsonl"
    stub = tmp_path / "stub.py"
    stub.write_text(smoke.stub_source(log), encoding="utf-8")
    _, cja_id, component = smoke.snapshot_target("cja")
    _, aa_id, _ = smoke.snapshot_target("aa")
    code = f"""
import json, runpy, socket
stub = runpy.run_path({str(stub)!r})
try:
    socket.create_connection(("192.0.2.1", 9), timeout=2)
except OSError:
    pass
else:
    raise SystemExit("connected")
answer = stub["answer"]
co = "/api/{smoke.COMPANY}"
print(json.dumps({{
    "token": answer("POST", "ims-na1.adobelogin.com", "/ims/token/v3"),
    "other_post": answer("POST", "cja.adobe.io", "/projects"),
    "dataview": answer("GET", "cja.adobe.io", "/data/dataviews/{cja_id}"),
    "cja_page": answer("GET", "cja.adobe.io", "/projects"),
    "cja_project": answer("GET", "cja.adobe.io", "/projects/{smoke.PROJECT_ID}"),
    "discovery": answer("GET", "analytics.adobe.io", "/discovery/me"),
    "suite": answer("GET", "analytics.adobe.io", co + "/reportsuites/collections/suites/{aa_id}"),
    "aa_page": answer("GET", "analytics.adobe.io", co + "/projects"),
    "other_host": answer("GET", "example.com", "/projects"),
    "other_path": answer("GET", "cja.adobe.io", "/data/dataviews/other"),
}}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    answers = json.loads(completed.stdout)
    assert answers["token"]["access_token"] == "stub-token"
    assert answers["other_post"] is None
    assert answers["dataview"] == {"id": cja_id}
    assert answers["cja_page"]["content"][0]["id"] == smoke.PROJECT_ID
    assert component in json.dumps(answers["cja_project"]["definition"])
    assert answers["discovery"]["imsOrgs"][0]["companies"] == [{"globalCompanyId": smoke.COMPANY}]
    assert answers["suite"] == {"rsid": aa_id}
    assert answers["aa_page"]["totalElements"] == 1
    assert answers["other_host"] is None
    assert answers["other_path"] is None
    assert [event["kind"] for event in smoke.read_log(log)] == ["loaded", "network"]


def test_release_workflow_and_checklist_run_the_check():
    workflow = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    releasing = (REPO / "docs" / "RELEASING.md").read_text(encoding="utf-8")
    command = "uv run python scripts/workspace_collection_smoke.py dist/packages/"
    assert command.replace("uv run", "uv run --no-sync") in workflow
    assert command in releasing


REAL_HOSTS = ("adobe.io", "adobelogin.com", "adobe.com")


def test_probe_targets_no_real_host():
    assert not any(host in smoke.PROBE_CODE for host in REAL_HOSTS)
    assert "192.0.2.1" in smoke.PROBE_CODE
    assert ".invalid" in smoke.PROBE_CODE


def test_probe_runs_under_the_jail():
    python = Path("/venv/bin/python")
    assert smoke.probe_command(python, ["jail", "-x"]) == [
        "jail",
        "-x",
        str(python),
        "-c",
        smoke.PROBE_CODE,
    ]
    assert smoke.probe_command(python, []) == [str(python), "-c", smoke.PROBE_CODE]


def test_probe_fails_when_the_stub_did_not_block_the_attempt():
    """A block that is not the stub's own, e.g. a firewall, does not count."""
    other_block = (
        "import socket\n"
        "def refuse(*args, **kwargs):\n"
        "    raise OSError('refused by something else')\n"
        "socket.socket.connect = refuse\n"
        "socket.create_connection = refuse\n"
        "socket.getaddrinfo = refuse\n"
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-c", other_block + smoke.PROBE_CODE],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode != 0
    assert "stub did not block" in completed.stderr


def _run_result(returncode):
    return subprocess.CompletedProcess([], returncode)


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_jail_is_used_only_when_it_works(monkeypatch, platform):
    monkeypatch.setattr(smoke.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(smoke.subprocess, "run", lambda *args, **kwargs: _run_result(1))
    assert smoke.network_jail(platform) == []
    monkeypatch.setattr(smoke.subprocess, "run", lambda *args, **kwargs: _run_result(0))
    assert smoke.network_jail(platform)[0] == (
        "sandbox-exec" if platform == "darwin" else "unshare"
    )


def test_no_jail_without_the_tool_or_on_other_platforms(monkeypatch):
    monkeypatch.setattr(smoke.shutil, "which", lambda name: None)
    assert smoke.network_jail("darwin") == []
    assert smoke.network_jail("linux") == []
    assert smoke.network_jail("win32") == []
