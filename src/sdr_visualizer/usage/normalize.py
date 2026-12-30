"""Small allowlisted boundary between project definitions and SDK candidates."""

from __future__ import annotations

import contextlib
import json
import math
import signal
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.structure_limits import (
    MAX_STRUCTURE_DEPTH,
    MAX_STRUCTURE_NODES,
    validate_unicode_scalars,
)
from sdr_visualizer.core.workspace_usage import MAX_PROJECT_DETAILS

# The definitions of one collection, after unneeded fields are removed.
MAX_PROJECT_BYTES = 64 * 1024 * 1024
# One transfer between processes. It also holds the progress messages, or the IDs
# of the requested components, next to the most definitions.
MAX_IPC_BYTES = MAX_PROJECT_BYTES + 8 * 1024 * 1024
# Deadlines that the parent process keeps for the two workers.
API_SECONDS = 600
MATCHING_SECONDS = 120
# One string of a project definition.
MAX_TEXT_CHARACTERS = 2 * 1024 * 1024
# The node limit holds for one API response. A set of projects is bounded by
# MAX_IPC_BYTES instead, because every JSON value takes a byte.
MAX_PROJECT_SET_NODES = MAX_IPC_BYTES
SDK_VERSIONS = {"cja": ("cjapy", "0.3.2.post1"), "aa": ("aanalytics2", "0.5.7.post1")}
EXCLUDED_PROJECTS_LIMITATION = "Malformed or unsupported projects were excluded from SDK matching"
CANDIDATE_LIMITATION = (
    "SDK matching is incomplete; exact component and environment match remain unverified"
)


# Worker interpreters run in safe-path mode (-P) so modules in the caller's
# working directory never shadow the standard library or SDK imports. They also
# start without site (-S), so sys.path holds only the standard library. The
# bootstrap then appends the package folder and runs site, which appends the
# site-packages folders. No installed module can then replace a standard library
# module, e.g. the PyPI "pathlib" 1.0.1 that aanalytics2 installed up to 0.5.6.
WORKER_PYTHON_FLAGS = ("-P", "-S", "-c")
WORKER_BOOTSTRAP = (
    "import sys\n"
    "root, name = sys.argv[1:]\n"
    "del sys.argv[1:]\n"
    "sys.path.append(root)\n"
    "import site\n"
    "site.main()\n"
    "import runpy\n"
    "runpy.run_module(name, run_name='__main__', alter_sys=True)\n"
)


def worker_command(module: str) -> list[str]:
    """Return the argv that starts one worker module with the standard library first."""
    root = str(Path(__file__).resolve().parents[2])
    return [sys.executable, *WORKER_PYTHON_FLAGS, WORKER_BOOTSTRAP, root, module]  # noqa: TID251


@contextlib.contextmanager
def bounded_lifetime(seconds: int):
    """End a worker by SIGALRM if a terminated parent can no longer stop it.

    The parent enforces the real deadline; this ceiling only covers a parent that
    was killed before its cleanup ran. Platforms without SIGALRM rely on the parent.
    """
    alarm = getattr(signal, "alarm", None)
    if alarm is None:
        yield
        return
    # An ignored or blocked SIGALRM survives exec and would defeat the ceiling.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)  # noqa: TID251
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})
    alarm(seconds)
    try:
        yield
    finally:
        alarm(0)


@dataclass
class MatchResult:
    results: list[dict] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


def _check_json(value: Any, *, max_nodes: int, maximum: int) -> None:
    """Hold a value to the JSON types and the limits in one walk, before it is encoded."""
    stack = [(value, 0)]
    nodes = size = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if depth > MAX_STRUCTURE_DEPTH:
            raise InvalidSnapshotError(
                f"Workspace SDK input exceeds the maximum structure depth of {MAX_STRUCTURE_DEPTH}"
            )
        if nodes > max_nodes:
            raise InvalidSnapshotError(
                f"Workspace SDK input exceeds the maximum of {max_nodes:,} nodes"
            )
        if isinstance(item, str):
            size += _check_text(item)
        elif isinstance(item, dict):
            for key in item:
                if not isinstance(key, str):
                    raise InvalidSnapshotError("Workspace SDK input requires string keys")
                size += _check_text(key)
            stack.extend([(child, depth + 1) for child in item.values()])
        elif isinstance(item, list):
            stack.extend([(child, depth + 1) for child in item])
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise InvalidSnapshotError("Workspace SDK input contains a nonfinite value")
        elif item is not None and not isinstance(item, int):
            raise InvalidSnapshotError("Workspace SDK input contains a non-JSON value")
        if size > maximum:
            raise InvalidSnapshotError("Workspace SDK JSON exceeds byte limit")


def _check_text(text: str) -> int:
    if len(text) > MAX_TEXT_CHARACTERS:
        raise InvalidSnapshotError("Workspace SDK input string exceeds limit")
    if not text.isascii():
        validate_unicode_scalars(text, label="Workspace SDK input")
    return len(text)


def _encode(value: Any, maximum: int = MAX_IPC_BYTES) -> bytes:
    """Encode a value that _check_json accepted."""
    output = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    if len(output) > maximum:
        raise InvalidSnapshotError("Workspace SDK JSON exceeds byte limit")
    return output.encode("ascii")


def bounded_json(
    value: Any, maximum: int = MAX_IPC_BYTES, *, max_nodes: int = MAX_STRUCTURE_NODES
) -> bytes:
    """Check structure and text, then return the encoded value within ``maximum`` bytes."""
    _check_json(value, max_nodes=max_nodes, maximum=maximum)
    return _encode(value, maximum)


def identifier(value: Any) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 512
        and not any(
            ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in value
        )
    )


def sanitize_projects(platform: str, projects: list[dict]) -> tuple[list[dict], list[str]]:
    if (
        platform not in SDK_VERSIONS
        or not isinstance(projects, list)
        or len(projects) > MAX_PROJECT_DETAILS
    ):
        raise InvalidSnapshotError("Workspace SDK platform or project count is invalid")
    # Bound even ignored fields before sanitization, without serializing owner metadata.
    for project in projects:
        _check_json(project, max_nodes=MAX_STRUCTURE_NODES, maximum=MAX_IPC_BYTES)
    accepted: dict[str, Any] = {}
    excluded = False
    for project in projects:
        if (
            not isinstance(project, dict)
            or not identifier(project.get("id"))
            or not (
                project.get("name") is None
                or isinstance(project.get("name"), str)
                and 1 <= len(project["name"]) <= 256
            )
            or "name" not in project
            or not isinstance(project.get("definition"), dict)
            or platform == "cja"
            and project.get("type") not in ("project", "guidedAnalysis")
        ):
            excluded = True
            continue
        clean = {
            key: project[key]
            for key in (
                "id",
                "name",
                "definition",
                "modified",
                "externalReferences",
                "rsid",
                "dataId",
            )
            if key in project
        }
        if platform == "cja":
            clean["type"] = project["type"]
        clean["owner"] = {}
        if clean["id"] in accepted and accepted[clean["id"]] != clean:
            raise InvalidSnapshotError("Workspace SDK project identities conflict")
        accepted[clean["id"]] = clean
    result = [accepted[key] for key in sorted(accepted)]
    _encode(result)
    return result, [EXCLUDED_PROJECTS_LIMITATION] if excluded else []


def validate_components(platform: str, components: list[dict]) -> list[dict]:
    kinds = {"metric", "dimension", "segment", "calculated_metric"}
    if platform == "cja":
        kinds.add("derived_field")
    if not isinstance(components, list) or not 1 <= len(components) <= 2000:
        raise InvalidSnapshotError("Workspace SDK component count is invalid")
    seen = set()
    for component in components:
        if (
            not isinstance(component, dict)
            or set(component) != {"type", "id"}
            or not isinstance(component["type"], str)
            or component["type"] not in kinds
            or not identifier(component["id"])
        ):
            raise InvalidSnapshotError("Workspace SDK component identity is invalid")
        key = component["type"], component["id"]
        if key in seen:
            raise InvalidSnapshotError("Workspace SDK component identities repeat")
        seen.add(key)
    return [{"type": kind, "id": identity} for kind, identity in sorted(seen)]


def candidate_record(
    component: dict, checked_at: str | None, projects: list[dict], failure: str | None = None
) -> dict:
    record = {
        "component": component,
        "status": "failed" if failure else "partial",
        "checked_at": checked_at,
        "match_basis": "unverified_lookup",
        "projects": projects,
        "limitations": [CANDIDATE_LIMITATION],
    }
    if failure:
        record["failure"] = failure
    return record


def normalize_findings(raw: Any, component: dict, metadata: dict[str, dict]) -> list[dict]:
    """Pinned helpers return component IDs -> projects -> one-entry name/ID maps."""
    if not isinstance(raw, dict) or set(raw) != {component["id"]}:
        raise ValueError("Invalid SDK result")
    value = raw[component["id"]]
    if not isinstance(value, dict) or not isinstance(value.get("projects"), list):
        raise ValueError("Invalid SDK projects")
    if len(value["projects"]) > 10_000:
        raise ValueError("Too many SDK project occurrences")
    found = {}
    for entry in value["projects"]:
        if not isinstance(entry, dict) or len(entry) != 1:
            raise ValueError("Invalid SDK project")
        name, project_id = next(iter(entry.items()))
        if not identifier(project_id) or project_id not in metadata:
            raise ValueError("Unknown SDK project")
        if name != metadata[project_id]["name"]:
            raise ValueError("Conflicting SDK project name")
        found[project_id] = {"id": project_id, "name": name}
    return [found[key] for key in sorted(found)]
