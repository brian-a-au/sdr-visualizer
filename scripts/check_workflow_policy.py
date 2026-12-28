"""Validate immutable GitHub Actions pins, permissions, and release ordering.

Run locally with:

    uv run python scripts/check_workflow_policy.py
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
DOCKER_DIGEST_RE = re.compile(r"^docker://.+@sha256:[0-9a-fA-F]{64}$")
AUTO_MERGE_NAMES = {"dependabot-auto-merge.yml", "dependabot-auto-merge.yaml"}
WRITE_CAPABILITIES = {
    "contents": "repository contents",
    "pages": "GitHub Pages",
    "id-token": "OIDC identity token",
    "security-events": "code-scanning results",
}
EXPECTED_CODEQL_MATRIX = {
    ("python", "none"),
    ("javascript-typescript", "none"),
}
EXPECTED_CODEQL_CONFIG_FILE = "./.github/codeql/codeql-config.yml"
EXPECTED_CODEQL_IGNORES = ["examples/**"]
# The one job guard release.yml may use: it skips publication on manual dry
# runs and, lacking a status function, still implies success().
RELEASE_PUBLISH_GUARD = "github.event_name == 'push'"
# The tag publishes with no manual approval, so these build steps are the gates
# that must pass before the upload. Each is matched by text in its run command.
# The tag gates may use the push guard, because a dry run has no tag.
RELEASE_GATES = {
    "tag version gate": ('TAG_VERSION="${GITHUB_REF_NAME#v}"', True),
    "signed tag on main gate": ("scripts/release_gates.py tag ", True),
    "changelog gate": ("scripts/release_gates.py changelog ", False),
    "lint gate": ("ruff check", False),
    "type gate": ("uv run mypy", False),
    "pattern rule gate": ("uv run ast-grep scan src", False),
    "test gate": ("pytest", False),
}
# These two gates are matched by their exact run command, so a step whose
# command is changed, shortened or commented out no longer counts.
VERSION_GATE = "uv run python scripts/release_gates.py versions"
VERSION_SYNC_CHECK = "python3 scripts/release_gates.py versions"
README_LINK_GATE = (
    "uv run --no-sync python scripts/release_gates.py readme-links --dist dist/packages"
)
PR_README_LINK_GATE = (
    "uv run --locked python scripts/release_gates.py readme-links --dist dist/packages"
)
WORKSPACE_COLLECTION = (
    "uv run --no-sync python scripts/workspace_collection_smoke.py dist/packages/"
)
# Each line has to stand alone in a step of the lint job (docs/GUARDRAILS.md).
STATIC_CHECKS = (
    "uv run --locked ruff check",
    "uv run --locked ruff format --check",
    "uv run --locked mypy",
    "uv run --locked ast-grep test --skip-snapshot-tests",
    "uv run --locked ast-grep scan src",
)
# The name of a Pages artifact can be used once in a run, and a second attempt
# of a failed run counts as the same run.
PAGES_ARTIFACT = "github-pages-${{ github.run_attempt }}"
PUBLICATION_CHECK = "scripts/release_gates.py publication "
# The build job installs only the build backend, from the `build` group of
# uv.lock, so that no development package can change what the release
# publishes. Lint, tests and every check of the built files run in other jobs.
BUILD_SYNC = "uv sync --locked --only-group build --no-install-project"
BUILD_COMMAND = "uv build --no-build-isolation --out-dir dist/packages"
BUILD_DIGESTS = (
    "cd dist/packages && sha256sum -- *.whl *.tar.gz > ../SHA256SUMS\n"
    "sums_sha256=\"$(sha256sum ../SHA256SUMS | cut -d ' ' -f 1)\"\n"
    'test -n "$sums_sha256"\n'
    'echo "sums_sha256=$sums_sha256" >> "$GITHUB_OUTPUT"'
)
# check-dist installs only the groups that its checks need, not the dev group
# and not the runtime dependencies of the project.
CHECK_DIST_SYNC = "uv sync --locked --only-group release-check --only-group browser"
SUMS_EXPECTED = "${{ needs.build.outputs.sums_sha256 }}"
SUMS_COMPARE = "\n".join(
    [
        'test -n "$EXPECTED_SUMS"',
        'test "$(sha256sum dist/SHA256SUMS | cut -d \' \' -f 1)" = "$EXPECTED_SUMS"',
        "find dist/packages -mindepth 1 -printf '%P\\n' | LC_ALL=C sort > \"$RUNNER_TEMP/actual.txt\"",
        "awk '{print $2}' dist/SHA256SUMS | LC_ALL=C sort > \"$RUNNER_TEMP/listed.txt\"",
        'diff "$RUNNER_TEMP/actual.txt" "$RUNNER_TEMP/listed.txt"',
    ]
)
VERIFY_DIGESTS = "cd dist/packages && sha256sum -c ../SHA256SUMS"
SMOKE_CHECK = "uv run --no-sync python scripts/package_smoke_check.py dist/packages/ --browser"
FORBIDDEN_IN_BUILD = re.compile(r"(?:^|\s)(?:uvx|--dev|--all-extras|--extra(?:=|\s|$))")


def _error(path: Path, message: str) -> str:
    return f"{path.name}: {message}"


def _remote_action(uses: str) -> tuple[str, str] | None:
    if uses.startswith("./") or uses.startswith("docker://"):
        return None
    if "@" not in uses:
        return uses, ""
    action, ref = uses.rsplit("@", 1)
    return action.lower(), ref


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps = job.get("steps", [])
    return [step for step in steps if isinstance(step, dict)] if isinstance(steps, list) else []


def _job_actions(job: dict[str, Any]) -> list[str]:
    actions = []
    reusable = job.get("uses")
    if isinstance(reusable, str):
        actions.append(reusable)
    for step in _steps(job):
        uses = step.get("uses")
        if isinstance(uses, str):
            actions.append(uses)
    return actions


def _job_run(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in _steps(job))


def _review_applies(run: str) -> bool:
    """True when the review script runs with an uncommented --apply inside its args=( block."""
    lines = [line.strip() for line in run.splitlines()]
    in_args = False
    applies = False
    for line in lines:
        if line.startswith("args=("):
            in_args = True
        elif in_args and line == ")":
            in_args = False
        elif in_args and line == "--apply":
            applies = True
    return applies and any(
        line.startswith("uv run")
        and "scripts/dependabot_review.py" in line
        and '"${args[@]}"' in line
        for line in lines
    )


def _required_write_permissions(path: Path, job_name: str, job: dict[str, Any]) -> set[str]:
    actions = [(_remote_action(uses) or ("", ""))[0] for uses in _job_actions(job)]
    run = _job_run(job)
    required = set()
    if any(action == "softprops/action-gh-release" for action in actions) or re.search(
        r"(?m)^\s*git\s+push(?:\s|$)", run
    ):
        required.add("contents")
    if any(action == "actions/deploy-pages" for action in actions):
        required.update({"pages", "id-token"})
    if any(action == "pypa/gh-action-pypi-publish" for action in actions):
        required.add("id-token")
    if any(action == "github/codeql-action/analyze" for action in actions):
        required.add("security-events")
    if path.name in AUTO_MERGE_NAMES and job_name == "review-and-merge" and _review_applies(run):
        required.update({"contents", "pull-requests"})
    return required


def _permission_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    errors = []
    top_permissions = workflow.get("permissions")
    if top_permissions == "write-all":
        errors.append(_error(path, "top-level write permission 'write-all' is forbidden"))
    if isinstance(top_permissions, dict):
        for permission, value in top_permissions.items():
            if value == "write":
                errors.append(
                    _error(path, f"top-level write permission {permission!r} is forbidden")
                )

    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return [*errors, _error(path, "jobs must be a mapping")]
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            errors.append(_error(path, f"job {job_name!r} must be a mapping"))
            continue
        permissions = job.get("permissions")
        if not isinstance(permissions, dict):
            errors.append(_error(path, f"job {job_name!r} must declare mapping permissions"))
            continue
        actual_writes = {key for key, value in permissions.items() if value == "write"}
        required_writes = _required_write_permissions(path, job_name, job)
        for permission in sorted(actual_writes - required_writes):
            label = WRITE_CAPABILITIES.get(permission, permission)
            errors.append(
                _error(path, f"job {job_name!r} has unneeded write permission for {label}")
            )
        for permission in sorted(required_writes - actual_writes):
            label = WRITE_CAPABILITIES.get(permission, permission)
            errors.append(
                _error(path, f"job {job_name!r} is missing required write permission for {label}")
            )
    return errors


def _action_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    errors = []
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return errors
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        for uses in _job_actions(job):
            if uses.startswith("docker://"):
                if not DOCKER_DIGEST_RE.fullmatch(uses):
                    errors.append(
                        _error(
                            path,
                            f"job {job_name!r} Docker action must use an immutable "
                            f"sha256 digest, got {uses!r}",
                        )
                    )
                continue
            remote = _remote_action(uses)
            if remote is None:
                continue
            action, ref = remote
            if not SHA_RE.fullmatch(ref):
                errors.append(
                    _error(
                        path,
                        f"job {job_name!r} action {action!r} must use an immutable "
                        f"40-character SHA, got {ref!r}",
                    )
                )
    return errors


def _needs(job: dict[str, Any]) -> set[str]:
    value = job.get("needs", [])
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {str(item) for item in value}
    return set()


def _step_index(job: dict[str, Any], predicate) -> int | None:
    for index, step in enumerate(_steps(job)):
        if predicate(step):
            return index
    return None


def _uses_action(step: dict[str, Any], action: str) -> bool:
    uses = step.get("uses")
    if not isinstance(uses, str):
        return False
    remote = _remote_action(uses)
    return remote is not None and remote[0] == action


def _run_is(step: dict[str, Any], command: str) -> bool:
    return str(step.get("run", "")).strip() == command


def _uses_default_success_gating(item: dict[str, Any]) -> bool:
    return item.get("if") is None and item.get("continue-on-error") in {None, False}


def _require_default_success(
    errors: list[str],
    *,
    path: Path,
    label: str,
    item: dict[str, Any],
) -> None:
    if not _uses_default_success_gating(item):
        errors.append(_error(path, f"{label} must use default success gating"))


def _lock_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    errors = []
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return errors
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        for step in _steps(job):
            for line in str(step.get("run", "")).splitlines():
                command = line.strip()
                if re.match(r"^uv\s+sync(?:\s|$)", command) and not re.search(
                    r"(?:^|\s)--locked(?:\s|$)", command
                ):
                    errors.append(_error(path, f"job {job_name!r} uv sync must include --locked"))
    return errors


def _release_gate_errors(path: Path, gates: dict[str, Any]) -> list[str]:
    errors = []
    for label, (text, push_only) in RELEASE_GATES.items():
        index = _step_index(gates, lambda step, text=text: text in str(step.get("run", "")))
        if index is None:
            errors.append(_error(path, f"gates must run the {label}"))
            continue
        step = _steps(gates)[index]
        if push_only and step.get("if") == RELEASE_PUBLISH_GUARD:
            step = {key: value for key, value in step.items() if key != "if"}
        _require_default_success(errors, path=path, label=label, item=step)
    versions = _step_index(gates, lambda step: _run_is(step, VERSION_GATE))
    if versions is None:
        errors.append(_error(path, "gates must run the version files gate"))
    else:
        _require_default_success(
            errors, path=path, label="version files gate", item=_steps(gates)[versions]
        )
    return errors


def _setup_uv_errors(path: Path, job_name: str, job: dict[str, Any]) -> list[str]:
    errors = []
    for step in _steps(job):
        if _uses_action(step, "astral-sh/setup-uv"):
            options = step.get("with", {})
            if not isinstance(options, dict):
                options = {}
            version = options.get("version")
            if not isinstance(version, str) or not version.strip():
                errors.append(_error(path, f"job {job_name!r} setup-uv must pin the uv version"))
            if job_name == "build" and str(options.get("enable-cache")).lower() != "false":
                errors.append(_error(path, "build job setup-uv must set enable-cache: false"))
    return errors


def _build_step_allowlist_errors(path: Path, build: dict[str, Any], checksum: int) -> list[str]:
    """Before the digests, the build job may run only these steps."""
    errors = []
    builds = 0
    for step in _steps(build)[:checksum]:
        run = str(step.get("run", "")).strip()
        if _uses_action(step, "actions/checkout") or _uses_action(step, "astral-sh/setup-uv"):
            continue
        if re.fullmatch(r"uv python install [0-9.]+", run) or run == BUILD_SYNC:
            continue
        if run == BUILD_COMMAND:
            builds += 1
            continue
        errors.append(
            _error(path, f"build job must not contain the step {step.get('name', run)!r}")
        )
    if builds != 1:
        errors.append(_error(path, "build job must run uv build exactly once"))
    return errors


def _build_job_errors(path: Path, build: dict[str, Any]) -> list[str]:
    errors = []
    if _step_index(build, lambda step: _uses_action(step, "astral-sh/setup-uv")) is None:
        errors.append(_error(path, "build job must install uv, pinned, with enable-cache: false"))
    sync = _step_index(build, lambda step: _run_is(step, BUILD_SYNC))
    for step in _steps(build):
        for line in str(step.get("run", "")).splitlines():
            command = line.strip()
            if re.match(r"^uv\s+sync(?:\s|$)", command) and command != BUILD_SYNC:
                errors.append(_error(path, "build job must install only the build group"))
            if FORBIDDEN_IN_BUILD.search(command) or re.match(r"^uv\s+run(?:\s|$)", command):
                errors.append(_error(path, f"build job must not run {command!r}"))
    if sync is None:
        errors.append(_error(path, "build job must install only the build group"))
    build_distribution = _step_index(build, lambda step: _run_is(step, BUILD_COMMAND))
    checksum = _step_index(build, lambda step: _run_is(step, BUILD_DIGESTS))
    upload = _step_index(build, lambda step: _uses_action(step, "actions/upload-artifact"))
    if build_distribution is None:
        errors.append(_error(path, f"build must run {BUILD_COMMAND}"))
    if None in {build_distribution, checksum, upload}:
        errors.append(_error(path, "build must build, checksum, then upload distributions"))
        return errors
    if sync is not None and sync > build_distribution:
        errors.append(_error(path, "build job must install the build group before building"))
    if not (build_distribution < checksum < upload):
        errors.append(
            _error(path, "build artifact stages must be ordered build -> digest -> upload")
        )
    elif "SHA256SUMS" not in str(_steps(build)[upload].get("with", {}).get("path", "")):
        errors.append(_error(path, "build artifact upload must include SHA256SUMS"))
    if any(
        index not in {checksum, upload}
        for index in range(build_distribution + 1, len(_steps(build)))
    ):
        errors.append(
            _error(path, "build must run only the digest and upload steps after uv build")
        )
    errors.extend(_build_step_allowlist_errors(path, build, checksum))
    for step in _steps(build):
        if _uses_action(step, "actions/checkout"):
            options = step.get("with", {})
            if (
                not isinstance(options, dict)
                or str(options.get("persist-credentials")).lower() != "false"
            ):
                errors.append(
                    _error(path, "build job checkout must set persist-credentials: false")
                )
        _require_default_success(errors, path=path, label="build job step", item=step)
    outputs = build.get("outputs", {})
    step_id = _steps(build)[checksum].get("id")
    expected_output = "${{ steps." + str(step_id) + ".outputs.sums_sha256 }}"
    if (
        not step_id
        or not isinstance(outputs, dict)
        or outputs.get("sums_sha256") != expected_output
    ):
        errors.append(
            _error(path, "build must output sums_sha256 from the step that writes SHA256SUMS")
        )
    for label, index in (
        ("build distribution step", build_distribution),
        ("digest generation step", checksum),
        ("artifact upload step", upload),
    ):
        _require_default_success(errors, path=path, label=label, item=_steps(build)[index])
    return errors


def _sums_compare_errors(
    path: Path, name: str, job: dict[str, Any], fetch: int | None, verify: int | None
) -> list[str]:
    """The job compares the hash of SHA256SUMS with the build job output, then verifies."""
    errors = []
    if "build" not in _needs(job):
        errors.append(_error(path, f"{name} must need build"))
    index = _step_index(job, lambda step: _run_is(step, SUMS_COMPARE))
    if index is None or _steps(job)[index].get("env") != {"EXPECTED_SUMS": SUMS_EXPECTED}:
        errors.append(
            _error(path, f"{name} must compare SHA256SUMS with the sums_sha256 output of build")
        )
        return errors
    if fetch is not None and verify is not None and not (fetch < index < verify):
        errors.append(
            _error(path, f"{name} must compare SHA256SUMS after the fetch and before sha256sum -c")
        )
    _require_default_success(
        errors, path=path, label=f"{name} SHA256SUMS comparison", item=_steps(job)[index]
    )
    return errors


def _check_dist_errors(path: Path, check_dist: dict[str, Any]) -> list[str]:
    """The job after the build checks the built files, with the digests verified first."""
    errors = []
    fetch = _step_index(check_dist, lambda step: _uses_action(step, "actions/download-artifact"))
    verify = _step_index(check_dist, lambda step: _run_is(step, VERIFY_DIGESTS))
    readme = _step_index(check_dist, lambda step: _run_is(step, README_LINK_GATE))
    smoke = _step_index(check_dist, lambda step: _run_is(step, SMOKE_CHECK))
    collection = _step_index(check_dist, lambda step: _run_is(step, WORKSPACE_COLLECTION))
    checks = {
        "check-dist must check the README links of the built packages": readme,
        "check-dist must run the installed-artifact smoke check with --browser": smoke,
        "check-dist must collect Workspace usage from the installed wheel": collection,
    }
    for message, index in checks.items():
        if index is None:
            errors.append(_error(path, message))
    for step in _steps(check_dist):
        _require_default_success(errors, path=path, label="check-dist step", item=step)
        for line in str(step.get("run", "")).splitlines():
            command = line.strip()
            if re.match(r"^uv\s+sync(?:\s|$)", command) and command != CHECK_DIST_SYNC:
                errors.append(_error(path, "check-dist must install only the groups it needs"))
            if re.match(r"^uv\s+run(?:\s|$)", command) and "--no-sync" not in command:
                errors.append(_error(path, f"check-dist must run {command!r} with --no-sync"))
    for step in _steps(check_dist):
        if "scripts/install_browsers.sh" in str(step.get("run", "")) and "--no-sync" not in str(
            step.get("run", "")
        ):
            errors.append(_error(path, "check-dist must run install_browsers.sh with --no-sync"))
    if _step_index(check_dist, lambda step: _run_is(step, CHECK_DIST_SYNC)) is None:
        errors.append(_error(path, "check-dist must install only the groups it needs"))
    if (
        _step_index(check_dist, lambda step: _uses_action(step, "actions/upload-artifact"))
        is not None
    ):
        errors.append(_error(path, "check-dist must not upload an artifact"))
    if fetch is not None:
        options = _steps(check_dist)[fetch].get("with", {})
        if not isinstance(options, dict) or (options.get("name"), options.get("path")) != (
            "dist",
            "dist",
        ):
            errors.append(_error(path, "check-dist must download the artifact dist into dist"))
    if fetch is None or verify is None or fetch > verify:
        errors.append(_error(path, "check-dist must fetch the distributions, then verify digests"))
    elif any(index is not None and index < verify for index in checks.values()):
        errors.append(_error(path, "check-dist must verify the digests before it runs any check"))
    if smoke is not None and collection is not None and collection < smoke:
        errors.append(_error(path, "Workspace collection must run after the smoke check"))
    for label, index in (
        ("check-dist artifact fetch step", fetch),
        ("check-dist digest verification step", verify),
        ("README link gate", readme),
        ("installed-artifact smoke step", smoke),
        ("Workspace collection step", collection),
    ):
        if index is not None:
            _require_default_success(errors, path=path, label=label, item=_steps(check_dist)[index])
    return errors


def _release_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    if path.name not in {"release.yml", "release.yaml"}:
        return []
    errors = []
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return [_error(path, "release jobs must be a mapping")]
    required_jobs = {"gates", "build", "check-dist", "publish", "github-release"}
    missing_jobs = sorted(required_jobs - jobs.keys())
    if missing_jobs:
        return [_error(path, f"release workflow is missing jobs: {', '.join(missing_jobs)}")]
    gates = jobs["gates"]
    build = jobs["build"]
    check_dist = jobs["check-dist"]
    publish = jobs["publish"]
    github_release = jobs["github-release"]
    if not all(
        isinstance(job, dict) for job in (gates, build, check_dist, publish, github_release)
    ):
        return [*errors, _error(path, "release jobs must be mappings")]
    for job, name, needed in (
        (gates, "gates", "browser-perf"),
        (build, "build", "gates"),
        (check_dist, "check-dist", "build"),
    ):
        if (needed != "browser-perf" or needed in jobs) and needed not in _needs(job):
            errors.append(_error(path, f"{name} must need {needed}"))
    for needed in ("build", "check-dist", "gates"):
        if needed not in _needs(publish):
            errors.append(_error(path, f"publish must need {needed}"))
    if "browser-perf" not in jobs:
        errors.append(_error(path, "release workflow must keep the browser-perf job"))
    elif "browser-perf" not in _needs(publish):
        errors.append(_error(path, "publish must need browser-perf"))
    for job_name, job in jobs.items():
        if isinstance(job, dict):
            errors.extend(_setup_uv_errors(path, job_name, job))
            for step in _steps(job):
                if re.search(
                    r"\buvx\b|\buv\s+tool\b|\bpipx\b|\bpip3?\s+install\b|\buv\s+run\b[^\n]*--with\b",
                    str(step.get("run", "")),
                ):
                    errors.append(
                        _error(path, f"job {job_name!r} must not download a tool by name")
                    )
    environment = publish.get("environment")
    if isinstance(environment, dict):
        environment = environment.get("name")
    if environment != "pypi":
        errors.append(_error(path, "publish must use the pypi environment"))
    if "publish" not in _needs(github_release):
        errors.append(_error(path, "github-release must need publish"))
    for job_name, job in jobs.items():
        if isinstance(job, dict):
            item = job
            if job_name == "publish" and job.get("if") == RELEASE_PUBLISH_GUARD:
                item = {key: value for key, value in job.items() if key != "if"}
            _require_default_success(
                errors,
                path=path,
                label=f"job {job_name!r}",
                item=item,
            )
    # PyYAML reads the bare `on` key as boolean True.
    triggers = workflow.get("on", workflow.get(True))
    trigger_names = set(triggers) if isinstance(triggers, (dict, list)) else {triggers}
    if trigger_names != {"push"} and publish.get("if") != RELEASE_PUBLISH_GUARD:
        errors.append(
            _error(
                path,
                f"publish must use 'if: {RELEASE_PUBLISH_GUARD}' when release has "
                "triggers other than push",
            )
        )

    # Only the two jobs that upload files may write. Every other job runs code
    # from the repository or its development packages, so it only reads.
    for job_name, job in jobs.items():
        if (
            job_name not in {"publish", "github-release"}
            and isinstance(job, dict)
            and job.get("permissions") != {"contents": "read"}
        ):
            errors.append(
                _error(path, f"job {job_name!r} must have only 'contents: read' permission")
            )
    errors.extend(_build_job_errors(path, build))
    errors.extend(_check_dist_errors(path, check_dist))
    errors.extend(_release_gate_errors(path, gates))
    verify = jobs.get("verify-publication")
    if not isinstance(verify, dict) or "github-release" not in _needs(verify):
        errors.append(_error(path, "verify-publication must need github-release"))
    else:
        verify_fetch = _step_index(
            verify, lambda step: _uses_action(step, "actions/download-artifact")
        )
        verify_check = _step_index(
            verify, lambda step: PUBLICATION_CHECK in str(step.get("run", ""))
        )
        if verify_fetch is None or verify_check is None or verify_fetch > verify_check:
            errors.append(
                _error(
                    path,
                    "verify-publication must fetch the distributions, then check PyPI and "
                    "the GitHub release",
                )
            )
        for label, index in (
            ("publication artifact fetch step", verify_fetch),
            ("publication check step", verify_check),
        ):
            if index is not None:
                _require_default_success(errors, path=path, label=label, item=_steps(verify)[index])

    publish_fetch = _step_index(
        publish, lambda step: _uses_action(step, "actions/download-artifact")
    )
    publish_verify = _step_index(
        publish,
        lambda step: _run_is(
            step,
            "cd dist/packages && sha256sum -c ../SHA256SUMS",
        ),
    )
    pypi = _step_index(publish, lambda step: _uses_action(step, "pypa/gh-action-pypi-publish"))
    if publish_verify is None:
        errors.append(_error(path, "publish must verify SHA256SUMS"))
    if publish_fetch is None:
        errors.append(_error(path, "publish must fetch verified distributions"))
    if pypi is None:
        errors.append(_error(path, "publish must invoke pypa/gh-action-pypi-publish"))
    if None not in {publish_fetch, publish_verify, pypi} and not (
        publish_fetch < publish_verify < pypi
    ):
        errors.append(_error(path, "publish stages must be ordered fetch -> verify -> PyPI"))
    if pypi is not None:
        packages_dir = str(_steps(publish)[pypi].get("with", {}).get("packages-dir", ""))
        if packages_dir.rstrip("/") != "dist/packages":
            errors.append(_error(path, "PyPI packages-dir must exclude the SHA256SUMS manifest"))
    errors.extend(_sums_compare_errors(path, "publish", publish, publish_fetch, publish_verify))
    for label, index in (
        ("publish artifact fetch step", publish_fetch),
        ("publish digest verification step", publish_verify),
        ("PyPI publication step", pypi),
    ):
        if index is not None:
            _require_default_success(
                errors,
                path=path,
                label=label,
                item=_steps(publish)[index],
            )

    release_fetch = _step_index(
        github_release, lambda step: _uses_action(step, "actions/download-artifact")
    )
    release_verify = _step_index(
        github_release,
        lambda step: _run_is(
            step,
            "cd dist/packages && sha256sum -c ../SHA256SUMS",
        ),
    )
    release_action = _step_index(
        github_release, lambda step: _uses_action(step, "softprops/action-gh-release")
    )
    if release_verify is None:
        errors.append(_error(path, "github-release must verify SHA256SUMS"))
    if release_fetch is None:
        errors.append(_error(path, "github-release must fetch verified distributions"))
    if release_action is None:
        errors.append(_error(path, "github-release must invoke softprops/action-gh-release"))
    if None not in {release_fetch, release_verify, release_action} and not (
        release_fetch < release_verify < release_action
    ):
        errors.append(
            _error(path, "github-release stages must be ordered fetch -> verify -> release")
        )
    if release_action is not None:
        files = str(_steps(github_release)[release_action].get("with", {}).get("files", ""))
        if "SHA256SUMS" not in files:
            errors.append(_error(path, "GitHub release files must include SHA256SUMS"))
    errors.extend(
        _sums_compare_errors(path, "github-release", github_release, release_fetch, release_verify)
    )
    for label, index in (
        ("release artifact fetch step", release_fetch),
        ("release digest verification step", release_verify),
        ("GitHub release step", release_action),
    ):
        if index is not None:
            _require_default_success(
                errors,
                path=path,
                label=label,
                item=_steps(github_release)[index],
            )

    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        for step in _steps(job):
            if _uses_action(step, "pypa/gh-action-pypi-publish") and job_name != "publish":
                errors.append(_error(path, "PyPI publication is allowed only in publish"))
            if _uses_action(step, "actions/upload-artifact") and job_name != "build":
                errors.append(_error(path, "artifact upload is allowed only in build"))
            if _uses_action(step, "softprops/action-gh-release") and job_name != "github-release":
                errors.append(_error(path, "GitHub release creation is allowed only after publish"))
    return errors


def _version_sync_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    if path.name not in {"version-sync.yml", "version-sync.yaml"}:
        return []
    jobs = workflow.get("jobs", {})
    job = jobs.get("check") if isinstance(jobs, dict) else None
    if not isinstance(job, dict):
        return [_error(path, "version-sync must define the required 'check' job")]
    index = _step_index(job, lambda step: _run_is(step, VERSION_SYNC_CHECK))
    if index is None:
        return [_error(path, "version-sync must run the release version files gate")]
    errors: list[str] = []
    _require_default_success(errors, path=path, label="job 'check'", item=job)
    _require_default_success(errors, path=path, label="version-sync gate", item=_steps(job)[index])
    return errors


def _on_section(workflow: dict[str, Any]) -> dict[str, Any]:
    # YAML 1.1 reads the key "on" as the boolean True.
    section = workflow.get("on", workflow.get(True))
    return section if isinstance(section, dict) else {}


def _trusted_review_errors(path: Path, job: dict[str, Any], ref: str) -> list[str]:
    """The review runs code from a trusted ref, with no cache and no project install."""
    errors: list[str] = []
    steps = _steps(job)
    checkouts = [s for s in steps if "actions/checkout@" in str(s.get("uses", ""))]
    setups = [s for s in steps if "astral-sh/setup-uv@" in str(s.get("uses", ""))]
    if len(checkouts) != 1 or len(setups) != 1:
        errors.append(_error(path, "the review job must have one checkout and one setup-uv step"))
    for checkout in checkouts:
        with_ = checkout.get("with")
        with_ = with_ if isinstance(with_, dict) else {}
        if with_.get("ref") != ref or with_.get("persist-credentials") is not False:
            errors.append(
                _error(path, f"checkout must use ref {ref!r} and persist-credentials: false")
            )
    for setup in setups:
        setup_with = setup.get("with")
        setup_with = setup_with if isinstance(setup_with, dict) else {}
        if setup_with.get("enable-cache") is not False or not setup_with.get("version"):
            errors.append(_error(path, "setup-uv must pin a version and set enable-cache: false"))
    if "uv run --no-project" not in _job_run(job):
        errors.append(_error(path, "the review must run with uv run --no-project"))
    return errors


def _policy_workflow_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    if path.name not in {"dependabot-policy.yml", "dependabot-policy.yaml"}:
        return []
    jobs = workflow.get("jobs", {})
    job = jobs.get("dependabot-policy") if isinstance(jobs, dict) else None
    if not isinstance(job, dict):
        return [_error(path, "dependabot-policy must define the job 'dependabot-policy'")]
    return _trusted_review_errors(path, job, "${{ github.event.pull_request.base.sha }}")


def _auto_merge_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    """Rules of the auto-merge workflow in version 1 of the Dependabot standard."""
    if path.name not in AUTO_MERGE_NAMES:
        return []
    errors: list[str] = []
    triggers = _on_section(workflow)
    if "pull_request" in triggers or "pull_request_target" in triggers:
        errors.append(_error(path, "auto-merge must start on workflow_run, not on a pull request"))
    run_trigger = triggers.get("workflow_run")
    if not isinstance(run_trigger, dict) or run_trigger.get("branches") != ["dependabot/uv/**"]:
        errors.append(
            _error(path, "auto-merge must filter workflow_run on branches 'dependabot/uv/**'")
        )
    if "concurrency" in workflow:
        errors.append(_error(path, "auto-merge must set concurrency on the job, not the workflow"))
    jobs = workflow.get("jobs", {})
    job = jobs.get("review-and-merge") if isinstance(jobs, dict) else None
    if not isinstance(job, dict):
        return [*errors, _error(path, "auto-merge must define the job 'review-and-merge'")]
    if len(jobs) != 1:
        errors.append(_error(path, "auto-merge must define only the job 'review-and-merge'"))
    concurrency = job.get("concurrency")
    if not isinstance(concurrency, dict) or concurrency.get("cancel-in-progress") is not False:
        errors.append(
            _error(
                path, "job 'review-and-merge' must set concurrency with cancel-in-progress: false"
            )
        )
    if "startsWith(github.event.workflow_run.head_branch, 'dependabot/uv/')" not in str(
        job.get("if", "")
    ):
        errors.append(_error(path, "job 'review-and-merge' must check the dependabot/uv/ branch"))
    run = _job_run(job)
    if re.search(r"--approve|gh\s+pr\s+review|--auto\b", run):
        errors.append(_error(path, "auto-merge must not approve a pull request or use --auto"))
    if job.get("permissions") != {
        "contents": "write",
        "pull-requests": "write",
        "checks": "read",
        "actions": "read",
    }:
        errors.append(
            _error(path, "job 'review-and-merge' must have exactly the four standard permissions")
        )
    if isinstance(run_trigger, dict) and run_trigger.get("types") != ["completed"]:
        errors.append(_error(path, "workflow_run must start only on types: [completed]"))
    condition = str(job.get("if", ""))
    for needle in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        if needle not in condition:
            errors.append(_error(path, f"job 'review-and-merge' if must check {needle}"))
    if "--admin" in run:
        errors.append(_error(path, "auto-merge must not use administrator rights"))
    errors.extend(_trusted_review_errors(path, job, "main"))
    if not _review_applies(run):
        errors.append(_error(path, "auto-merge must run the review script with --apply"))
    return errors


def _dependabot_config_errors(repo: Path) -> list[str]:
    """Rules of .github/dependabot.yml in version 1 of the Dependabot standard."""
    path = repo / ".github" / "dependabot.yml"
    if not path.exists():
        return [_error(path, "repository must have .github/dependabot.yml")]
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [_error(path, f"could not parse dependabot config: {exc}")]
    updates = config.get("updates") if isinstance(config, dict) else None
    if not isinstance(updates, list):
        return [_error(path, "dependabot config must define updates")]
    by_name = {item.get("package-ecosystem"): item for item in updates if isinstance(item, dict)}
    errors: list[str] = []
    for name, day, days, prefix in (
        ("uv", "monday", 4, "build"),
        ("github-actions", "wednesday", 7, "ci"),
    ):
        item = by_name.get(name)
        if item is None:
            errors.append(_error(path, f"dependabot config must update {name}"))
            continue
        schedule = item.get("schedule") or {}
        if schedule.get("interval") != "weekly" or schedule.get("day") != day:
            errors.append(_error(path, f"{name} must run weekly on {day}"))
        if item.get("cooldown") != {"default-days": days}:
            errors.append(_error(path, f"{name} must have cooldown with only default-days: {days}"))
        if (item.get("commit-message") or {}).get("prefix") != prefix:
            errors.append(_error(path, f"{name} must use the commit prefix {prefix!r}"))
    minor_patch = ["minor", "patch"]
    uv_groups = (by_name.get("uv") or {}).get("groups")
    if not isinstance(uv_groups, dict) or list(uv_groups) != [
        "dev-minor-and-patch",
        "runtime-minor-and-patch",
    ]:
        errors.append(
            _error(
                path, "uv must have the groups dev-minor-and-patch, then runtime-minor-and-patch"
            )
        )
    else:
        dev = uv_groups["dev-minor-and-patch"]
        runtime = uv_groups["runtime-minor-and-patch"]
        patterns = dev.get("patterns") if isinstance(dev, dict) else None
        if (
            not isinstance(patterns, list)
            or not patterns
            or any(
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", str(pattern))
                for pattern in patterns
            )
        ):
            errors.append(_error(path, "dev-minor-and-patch must name exact trusted tools"))
        if not isinstance(dev, dict) or set(dev) != {"patterns", "update-types"}:
            errors.append(
                _error(path, "dev-minor-and-patch must have only patterns and update-types")
            )
        if not isinstance(dev, dict) or dev.get("update-types") != minor_patch:
            errors.append(_error(path, "dev-minor-and-patch must cover minor and patch only"))
        if runtime != {"patterns": ["*"], "update-types": minor_patch}:
            errors.append(_error(path, "runtime-minor-and-patch must match * for minor and patch"))
    actions_groups = (by_name.get("github-actions") or {}).get("groups")
    if actions_groups != {
        "actions-minor-and-patch": {"patterns": ["*"], "update-types": minor_patch}
    }:
        errors.append(_error(path, "github-actions must have only actions-minor-and-patch"))
    ignored = {
        entry.get("dependency-name")
        for entry in (by_name.get("uv") or {}).get("ignore") or []
        if isinstance(entry, dict)
    }
    ignore_entries = (by_name.get("uv") or {}).get("ignore") or []
    if any(
        set(entry) != {"dependency-name"} for entry in ignore_entries if isinstance(entry, dict)
    ):
        errors.append(_error(path, "uv ignores must name a package with no version limit"))
    if ignored != {"aanalytics2", "cjapy"}:
        errors.append(_error(path, "uv must ignore exactly aanalytics2 and cjapy"))
    return errors


def _lint_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    """The lint job builds the package and runs the release README link gate on it."""
    if path.name not in {"lint.yml", "lint.yaml"}:
        return []
    jobs = workflow.get("jobs", {})
    job = jobs.get("lint") if isinstance(jobs, dict) else None
    if not isinstance(job, dict):
        return [_error(path, "lint workflow must define the 'lint' job")]
    build = _step_index(job, lambda step: _run_is(step, "uv build --out-dir dist/packages"))
    readme = _step_index(job, lambda step: _run_is(step, PR_README_LINK_GATE))
    if build is None or readme is None or build > readme:
        return [_error(path, "lint must build the package, then run the README link gate on it")]
    errors: list[str] = []
    _require_default_success(errors, path=path, label="job 'lint'", item=job)
    for label, index in (("lint build step", build), ("lint README link gate", readme)):
        _require_default_success(errors, path=path, label=label, item=_steps(job)[index])
    for command in STATIC_CHECKS:
        index = _step_index(
            job, lambda step, c=command: c in map(str.strip, str(step.get("run", "")).splitlines())
        )
        if index is None:
            errors.append(_error(path, f"the lint job must run '{command}'"))
        else:
            _require_default_success(errors, path=path, label=command, item=_steps(job)[index])
    return errors


def _examples_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    if path.name not in {"examples.yml", "examples.yaml"}:
        return []
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return [_error(path, "examples jobs must be a mapping")]
    run = "\n".join(_job_run(job) for job in jobs.values() if isinstance(job, dict))
    errors = []
    if re.search(r"(?m)^\s*git\s+push(?:\s|$)", run):
        errors.append(_error(path, "examples workflow must not push directly to main"))
    if "generate_examples.py" not in run or not all(
        token in run for token in ("git diff", "--exit-code", "examples/")
    ):
        errors.append(_error(path, "examples workflow must regenerate and fail on tracked drift"))
    return errors


def _pages_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    if path.name not in {"pages.yml", "pages.yaml"}:
        return []
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return [_error(path, "Pages jobs must be a mapping")]
    deploy = jobs.get("deploy")
    if not isinstance(deploy, dict):
        return [_error(path, "Pages workflow must define a 'deploy' job")]
    if deploy.get("if") != "github.ref == 'refs/heads/main'":
        return [_error(path, "Pages deploy job must be restricted to refs/heads/main")]
    names = {
        "actions/upload-pages-artifact": "name",
        "actions/deploy-pages": "artifact_name",
    }
    return [
        _error(path, f"{action} must set {key} to '{PAGES_ARTIFACT}' (run_attempt)")
        for step in _steps(deploy)
        for action, key in names.items()
        if _uses_action(step, action) and (step.get("with") or {}).get(key) != PAGES_ARTIFACT
    ]


def _codeql_errors(path: Path, workflow: dict[str, Any]) -> list[str]:
    if path.name not in {"codeql.yml", "codeql.yaml"}:
        return []
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return [_error(path, "CodeQL jobs must be a mapping")]
    analyze = jobs.get("analyze")
    if not isinstance(analyze, dict):
        return [_error(path, "CodeQL workflow must define an 'analyze' job")]

    strategy = analyze.get("strategy")
    if not isinstance(strategy, dict):
        return [_error(path, "CodeQL analyze job strategy must be a mapping")]
    matrix = strategy.get("matrix")
    include = matrix.get("include") if isinstance(matrix, dict) else None
    if not isinstance(include, list):
        return [
            _error(
                path,
                "CodeQL must use the exact shipped-language matrix: "
                "python/none and javascript-typescript/none",
            )
        ]
    rows: list[tuple[Any, Any]] = [
        (row.get("language"), row.get("build-mode")) for row in include if isinstance(row, dict)
    ]
    if (
        len(rows) != len(EXPECTED_CODEQL_MATRIX)
        or len(rows) != len(include)
        or set(rows) != EXPECTED_CODEQL_MATRIX
    ):
        return [
            _error(
                path,
                "CodeQL must use the exact shipped-language matrix: "
                "python/none and javascript-typescript/none",
            )
        ]

    steps = analyze.get("steps")
    if not isinstance(steps, list) or any(not isinstance(step, dict) for step in steps):
        return [_error(path, "CodeQL analyze job steps must be a list of mappings")]

    init_steps = [step for step in steps if _uses_action(step, "github/codeql-action/init")]
    if len(init_steps) != 1:
        return [_error(path, "CodeQL analyze job must have exactly one initialization step")]
    init_with = init_steps[0].get("with")
    if not isinstance(init_with, dict):
        return [_error(path, "CodeQL initialization must declare matrix inputs")]

    errors = []
    if init_with.get("languages") != "${{ matrix.language }}":
        errors.append(_error(path, "CodeQL languages must use matrix.language"))
    if init_with.get("build-mode") != "${{ matrix.build-mode }}":
        errors.append(_error(path, "CodeQL build-mode must use matrix.build-mode"))
    if init_with.get("queries") != "security-and-quality":
        errors.append(_error(path, "CodeQL queries must include security-and-quality"))
    if init_with.get("config-file") != EXPECTED_CODEQL_CONFIG_FILE:
        errors.append(_error(path, "CodeQL must use the repository's narrow analysis config"))

    analysis_steps = [step for step in steps if _uses_action(step, "github/codeql-action/analyze")]
    if len(analysis_steps) != 1:
        errors.append(_error(path, "CodeQL analyze job must have exactly one analysis step"))
        return errors
    if steps.index(analysis_steps[0]) <= steps.index(init_steps[0]):
        errors.append(_error(path, "CodeQL analysis step must run after initialization"))
    _require_default_success(
        errors,
        path=path,
        label="CodeQL analysis step",
        item=analysis_steps[0],
    )
    return errors


def _codeql_config_errors(repo: Path) -> list[str]:
    path = repo / EXPECTED_CODEQL_CONFIG_FILE.removeprefix("./")
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [_error(path, f"could not parse CodeQL config: {exc}")]
    if not isinstance(config, dict):
        return [_error(path, "CodeQL config root must be a mapping")]

    errors = []
    unexpected = sorted(set(config) - {"name", "paths-ignore"})
    if unexpected:
        errors.append(
            _error(
                path,
                "CodeQL config may only name the config and exclude generated examples; "
                f"unexpected keys: {', '.join(unexpected)}",
            )
        )
    if config.get("paths-ignore") != EXPECTED_CODEQL_IGNORES:
        errors.append(
            _error(
                path,
                "CodeQL config must exclude exactly the generated examples path",
            )
        )
    return errors


def check(path: Path) -> list[str]:
    """Return policy violations for one workflow path."""
    try:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [_error(path, f"could not parse workflow: {exc}")]
    if not isinstance(workflow, dict):
        return [_error(path, "workflow root must be a mapping")]
    return [
        *_action_errors(path, workflow),
        *_permission_errors(path, workflow),
        *_lock_errors(path, workflow),
        *_release_errors(path, workflow),
        *_version_sync_errors(path, workflow),
        *_auto_merge_errors(path, workflow),
        *_policy_workflow_errors(path, workflow),
        *_lint_errors(path, workflow),
        *_examples_errors(path, workflow),
        *_pages_errors(path, workflow),
        *_codeql_errors(path, workflow),
    ]


def check_repository(repo: Path) -> list[str]:
    """Return policy violations for every repository workflow."""
    workflow_dir = repo / ".github" / "workflows"
    paths = sorted([*workflow_dir.glob("*.yml"), *workflow_dir.glob("*.yaml")])
    errors = [error for path in paths for error in check(path)]
    codeql_paths = [path for path in paths if path.name in {"codeql.yml", "codeql.yaml"}]
    if len(codeql_paths) != 1:
        errors.append(
            _error(
                workflow_dir / "codeql.yml",
                "repository must define exactly one CodeQL workflow named "
                "codeql.yml or codeql.yaml",
            )
        )
    errors.extend(_codeql_config_errors(repo))
    errors.extend(_dependabot_config_errors(repo))
    for required in ("dependabot-policy.yml", "dependabot-auto-merge.yml"):
        if not (workflow_dir / required).exists():
            errors.append(_error(workflow_dir / required, f"repository must have {required}"))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "repo",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root (defaults to this checkout)",
    )
    args = parser.parse_args()
    errors = check_repository(args.repo.resolve())
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("OK: workflow policy passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
