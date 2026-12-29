"""Optional bounded API acquisition; pure report rendering never imports SDKs."""

from __future__ import annotations

import contextlib
import importlib.metadata
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.interrupts import hold_interrupts, interrupt_on_termination
from sdr_visualizer.core.terminal import visible_text
from sdr_visualizer.core.workspace_usage import (
    CLOCK_REVERSAL_LIMITATION,
    MAX_INDEX_PAGES,
    MAX_PROJECT_DETAILS,
    MAX_REQUEST_ATTEMPTS,
    NO_RESULTS_LIMITATION,
    bind_workspace_usage,
    component_inventory,
    shared_component_ids,
    snapshot_digest,
)
from sdr_visualizer.usage import aa_api, auth, cja_api
from sdr_visualizer.usage.credential_source import (
    is_masked_client_id,
    mask_client_id,
    select_source,
)
from sdr_visualizer.usage.fit import NAMES_LIMITATION, shorten_project_lists
from sdr_visualizer.usage.normalize import (
    API_SECONDS,
    CANDIDATE_LIMITATION,
    EXCLUDED_PROJECTS_LIMITATION,
    MATCHING_SECONDS,
    MAX_IPC_BYTES,
    MAX_PROJECT_BYTES,
    SDK_VERSIONS,
    bounded_json,
    bounded_lifetime,
    candidate_record,
    identifier,
    sanitize_projects,
    validate_components,
    worker_command,
)
from sdr_visualizer.usage.sdk_worker import match_projects
from sdr_visualizer.usage.transport import BoundedTransport, TransportError, decode_json

LIMITATIONS = {
    "index": "Workspace project index traversal was incomplete",
    "detail": "Some Workspace project details were unavailable or inconsistent",
    "projects": f"The checked scope holds more than {MAX_PROJECT_DETAILS:,} projects; "
    f"only {MAX_PROJECT_DETAILS:,} were read",
    "cap": "Workspace project collection reached its source-data budget",
    "worker": "Workspace API collection was interrupted or exceeded its deadline",
    "access": "Workspace resource inaccessible",
    "error": "Workspace API collection failed",
}


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def preflight_collection(
    implementation,
    *,
    organization_context,
    company_context=None,
    components=None,
    scope="all",
    project_ids=None,
):
    """Validate selection and dependencies without credentials or network access."""
    platform = implementation.platform
    if platform not in SDK_VERSIONS or not identifier(organization_context):
        raise InvalidSnapshotError("Invalid Workspace platform or organization context")
    if (platform == "aa" and not identifier(company_context)) or (
        platform == "cja" and company_context is not None
    ):
        raise InvalidSnapshotError("Invalid Workspace company context")
    if not identifier(implementation.instance_id) or scope not in ("all", "owned", "shared"):
        raise InvalidSnapshotError("Invalid Workspace instance or scope")
    if project_ids is not None and (
        not isinstance(project_ids, list)
        or not 1 <= len(project_ids) <= 10000
        or any(not identifier(p) for p in project_ids)
        or len(set(project_ids)) != len(project_ids)
        or scope != "all"
    ):
        raise InvalidSnapshotError("Invalid explicit Workspace project scope")
    inventory = component_inventory(implementation)
    pairs, conflicts = shared_component_ids((c["type"], c["id"]) for c in inventory)
    selected = inventory
    if components is None:
        refused = conflicts
    else:
        selected = validate_components(platform, components)
        if any(c not in inventory for c in selected):
            raise InvalidSnapshotError("Unknown Workspace component identity")
        chosen = {c["id"] for c in selected}
        refused = [conflict for conflict in conflicts if conflict[0] in chosen]
    if refused:
        raise InvalidSnapshotError(_repeated_ids_message(refused))
    # A derived field and its metric or dimension row are one component: select both.
    wanted = {(c["type"], c["id"]) for c in selected}
    wanted.update(pairs[key] for key in list(wanted) if key in pairs)
    selected = validate_components(platform, [{"type": t, "id": i} for t, i in wanted])
    name, version = SDK_VERSIONS[platform]
    try:
        installed = importlib.metadata.version(name)
        importlib.metadata.version("requests")
    except importlib.metadata.PackageNotFoundError:
        raise InvalidSnapshotError(
            "Install the selected Workspace SDK extra before collection"
        ) from None
    if installed != version:
        raise InvalidSnapshotError("Workspace collection requires the pinned selected SDK version")
    return selected


def _repeated_ids_message(conflicts, shown=3):
    names = [
        f"{visible_text(identity)} ({', '.join(kinds)})" for identity, kinds in conflicts[:shown]
    ]
    more = f", and {len(conflicts) - shown} more" if len(conflicts) > shown else ""
    return (
        "Workspace usage cannot check a component ID that repeats in the snapshot. "
        f"These IDs repeat: {', '.join(names)}{more}. "
        "Use --workspace-usage-component TYPE=ID to choose components whose IDs do not repeat."
    )


def _initial(scope, project_ids, started_at):
    return {
        "status": "partial",
        "started_at": started_at,
        "finished_at": started_at,
        "include_type": "explicit" if project_ids is not None else scope,
        "request_attempts": 0,
        "pages_fetched": 0,
        "projects_discovered": len(project_ids) if project_ids is not None else 0,
        "projects_fetched": 0,
        "projects_failed": 0,
        "limitations": [],
    }


def _limit(retrieval, value):
    if value not in retrieval["limitations"]:
        retrieval["limitations"].append(value)


def _metadata(value):
    if not isinstance(value, dict) or not identifier(value.get("id")):
        raise TransportError("Workspace project identity is malformed")
    if "name" not in value or not (
        value["name"] is None or isinstance(value["name"], str) and 1 <= len(value["name"]) <= 256
    ):
        raise TransportError("Workspace project name is malformed")
    if (
        "modified" not in value
        or not isinstance(value["modified"], str)
        or not 1 <= len(value["modified"]) <= 256
    ):
        raise TransportError("Workspace project revision is malformed")
    # Validate scalar Unicode even for synthetic/injected transports.
    bounded_json({key: value[key] for key in ("id", "name", "modified")}, 4096)
    return {key: value[key] for key in ("id", "name", "modified")}


def _page(data, number):
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("content"), list)
        or len(data["content"]) > 50
    ):
        raise TransportError("Workspace project index is malformed")
    if (
        any(
            type(data.get(k)) is not int or data[k] < 0
            for k in ("number", "totalPages", "totalElements")
        )
        or type(data.get("lastPage")) is not bool
    ):
        raise TransportError("Workspace project pagination is malformed")
    total, pages = data["totalElements"], data["totalPages"]
    if (
        data["number"] != number
        or total > 10000000
        or pages > 10000000
        or pages != (total + 49) // 50
        or data["lastPage"] != (number >= pages - 1)
        or (total and number >= pages)
    ):
        raise TransportError("Workspace project pagination is inconsistent")
    expected = min(50, max(0, total - 50 * number))
    if len(data["content"]) != expected:
        raise TransportError("Workspace project page count is inconsistent")
    rows, invalid_ids, malformed = [], set(), False
    for project in data["content"]:
        try:
            rows.append(_metadata(project))
        except (TransportError, InvalidSnapshotError):
            malformed = True
            if isinstance(project, dict) and identifier(project.get("id")):
                invalid_ids.add(project["id"])
    return rows, (pages, total), data["lastPage"], invalid_ids, malformed


def collect_api(
    transport,
    headers,
    *,
    platform,
    instance_id,
    org_id,
    company_id=None,
    scope="all",
    project_ids=None,
    emit=None,
    started_at=None,
):
    """Run provider requests under an already installed guard (also fakeable in tests)."""
    retrieval = _initial(scope, project_ids, started_at or _now())
    projects: list[Any] = []
    receipts: list[Any] = []
    index: dict[str, Any] = {}
    matching_limitations: list[Any] = []
    source_bytes = 0
    last_receipt = retrieval["started_at"]
    failure = None

    def progress(received_at=None, project=None):
        nonlocal last_receipt
        if received_at is not None:
            if received_at < last_receipt:
                _limit(retrieval, CLOCK_REVERSAL_LIMITATION)
            last_receipt = received_at
        retrieval["request_attempts"] = transport.request_attempts
        retrieval["finished_at"] = _now()
        if (
            retrieval["finished_at"] < last_receipt
            or retrieval["finished_at"] < retrieval["started_at"]
        ):
            _limit(retrieval, CLOCK_REVERSAL_LIMITATION)
        if emit:
            emit({"kind": "progress", "retrieval": retrieval.copy()})
            if project is not None:
                emit({"kind": "project", "project": project, "received_at": received_at})

    try:
        provider = cja_api if platform == "cja" else aa_api
        receipt = provider.verify_identity(transport, headers, instance_id, org_id, company_id)
        progress(receipt.received_at)
        if project_ids is None:
            totals = None
            previous_ids = set()
            invalid_ids = set()
            for number in range(MAX_INDEX_PAGES):
                params = {
                    "page": number,
                    "limit": 50,
                    "pagination": "true",
                    "expansion": "modified",
                }
                if scope != "owned":
                    params["includeType"] = scope
                try:
                    receipt = transport.get_json(
                        transport.route_url("projects"), headers=headers, params=params
                    )
                    rows, new_totals, last, bad_ids, malformed = _page(receipt.data, number)
                    invalid_ids.update(bad_ids)
                    if totals is not None and totals != new_totals:
                        raise TransportError("Workspace project totals changed")
                    totals = new_totals
                    retrieval["pages_fetched"] += 1
                    conflicts = False
                    for row in rows:
                        prior = index.get(row["id"])
                        if prior is not None and prior != row:
                            conflicts = True
                            invalid_ids.add(row["id"])
                        if prior is None:
                            index[row["id"]] = row
                    for bad_id in invalid_ids:
                        index.pop(bad_id, None)
                    retrieval["projects_discovered"] = len(set(index) | invalid_ids)
                    progress(receipt.received_at)
                    if conflicts or malformed:
                        # Leave out the bad entry and read the other pages.
                        failure = "collection_error"
                        _limit(retrieval, LIMITATIONS["index"])
                    if (last and len(index) != totals[1]) or (
                        number and rows and all(row["id"] in previous_ids for row in rows)
                    ):
                        raise TransportError("Workspace project index identities conflict")
                    previous_ids = set(index)
                    if last:
                        break
                except TransportError as exc:
                    failure = exc.failure
                    _limit(retrieval, LIMITATIONS["index"])
                    break
            else:
                # Every page was full and Adobe has more.
                _limit(retrieval, LIMITATIONS["projects"])
        else:
            index = dict.fromkeys(sorted(project_ids))
        if len(index) > MAX_PROJECT_DETAILS:
            _limit(retrieval, LIMITATIONS["projects"])
        for identity in sorted(index)[:MAX_PROJECT_DETAILS]:
            attempts_before = transport.request_attempts
            fetched = False
            try:
                receipt = transport.get_json(
                    transport.route_url("project", identity),
                    headers=headers,
                    params={"expansion": "definition,externalReferences,modified"},
                )
                metadata = _metadata(receipt.data)
                if metadata["id"] != identity or (
                    index[identity] is not None and metadata != index[identity]
                ):
                    raise TransportError("Workspace project detail identity conflicts")
                clean, excluded = sanitize_projects(platform, [receipt.data])
                # Successful API retrieval and SDK parser coverage are separate.
                size = len(bounded_json(clean[0])) if clean else 0
                retrieval["projects_fetched"] += 1
                fetched = True
                if excluded:
                    if not matching_limitations:
                        matching_limitations.append(EXCLUDED_PROJECTS_LIMITATION)
                        if emit:
                            emit({"kind": "limitation", "value": EXCLUDED_PROJECTS_LIMITATION})
                    progress(receipt.received_at)
                    continue
                if source_bytes + size > MAX_PROJECT_BYTES:
                    _limit(retrieval, LIMITATIONS["cap"])
                    progress(receipt.received_at)
                    break
                source_bytes += size
                projects.append(clean[0])
                receipts.append(receipt.received_at)
                progress(receipt.received_at, clean[0])
            except (TransportError, InvalidSnapshotError) as exc:
                failure = exc.failure if isinstance(exc, TransportError) else "collection_error"
                if transport.request_attempts > attempts_before and not fetched:
                    retrieval["projects_failed"] += 1
                _limit(retrieval, LIMITATIONS["detail"])
                progress()
                if (
                    transport.request_attempts == attempts_before
                    # More requests would only prolong the rate limit.
                    or getattr(exc, "status", None) == 429
                    or transport.request_attempts >= MAX_REQUEST_ATTEMPTS
                ):
                    break
    except TransportError as exc:
        failure = exc.failure
        _limit(
            retrieval,
            LIMITATIONS["access"] if failure == "permission_denied" else LIMITATIONS["error"],
        )
    progress()
    if CLOCK_REVERSAL_LIMITATION in retrieval["limitations"]:
        retrieval["started_at"] = retrieval["finished_at"] = None
    retrieval["status"] = "partial" if retrieval["limitations"] else "complete"
    if not projects and retrieval["status"] != "complete":
        retrieval["status"] = "failed"
        failure = failure or "collection_error"
    return {
        "retrieval": retrieval,
        "projects": projects,
        "checked_at": min(receipts)
        if receipts
        else last_receipt
        if retrieval["status"] == "complete" and retrieval["projects_discovered"] == 0
        else None,
        "failure": failure or ("unsupported" if matching_limitations and not projects else None),
        "matching_limitations": matching_limitations,
    }


# Five seconds past the receive deadline of the parent.
WORKER_LIFETIME_SECONDS = API_SECONDS + 5


def _child():
    with bounded_lifetime(WORKER_LIFETIME_SECONDS):
        _api_child()


def _api_child():
    output = sys.stdout.buffer  # noqa: TID251

    def emit(message):
        output.write(bounded_json(message) + b"\n")
        output.flush()

    request = decode_json(sys.stdin.buffer.read(MAX_IPC_BYTES + 1), max_depth=10, max_nodes=25000)
    started = _now()
    transport = BoundedTransport(
        request["platform"],
        request["company_id"],
        on_attempt=lambda count: emit({"kind": "attempt", "count": count}),
    )
    try:
        with auth.quiet_sdk(), transport:
            credentials = auth.resolve_credentials(
                request["config_path"], expected_org=request["org_id"]
            )
            # Only the masked client ID leaves the worker. No part of the secret does.
            emit({"kind": "credential", "client_id": mask_client_id(credentials.client_id)})
            client = auth.initialize_sdk(
                request["platform"], credentials, transport, request["company_id"]
            )
            result = collect_api(
                transport,
                client.header,
                platform=request["platform"],
                instance_id=request["instance_id"],
                org_id=request["org_id"],
                company_id=request["company_id"],
                scope=request["scope"],
                project_ids=request["project_ids"],
                emit=emit,
                started_at=started,
            )
            result.pop("projects")
            result.pop("matching_limitations")
            emit({"kind": "done", **result})
    except InvalidSnapshotError:
        emit({"kind": "input_error"})
    except Exception as exc:
        retrieval = _initial(request["scope"], request["project_ids"], started)
        retrieval.update(
            status="failed",
            finished_at=_now(),
            request_attempts=transport.request_attempts,
            limitations=[LIMITATIONS["error"]],
        )
        if retrieval["finished_at"] < started:
            retrieval.update(started_at=None, finished_at=None)
            retrieval["limitations"].append(CLOCK_REVERSAL_LIMITATION)
        emit(
            {
                "kind": "done",
                "retrieval": retrieval,
                "checked_at": None,
                "failure": exc.failure if isinstance(exc, TransportError) else "collection_error",
            }
        )


def _stop(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            # The child may have exited before signalling; the wait below reaps it.
            pass
        except PermissionError as error:
            # On macOS an exiting process group can reject a signal before
            # waitpid reports its leader's exit. Only accept cleanup once the
            # child has actually exited, within the existing wait bound;
            # otherwise kill the leader directly so the Popen context can finish
            # once it exits, then report the refused group signal.
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    process.kill()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=2)
                raise error from None
            return
    process.wait(timeout=2)


def _validate_progress(value, previous, scope, project_ids):
    if not isinstance(value, dict) or set(value) != set(previous):
        raise ValueError
    for key, cap in (
        ("request_attempts", MAX_REQUEST_ATTEMPTS),
        ("pages_fetched", MAX_INDEX_PAGES),
        ("projects_discovered", 10000 if project_ids is not None else MAX_PROJECT_DETAILS),
        ("projects_fetched", MAX_PROJECT_DETAILS),
        ("projects_failed", MAX_PROJECT_DETAILS),
    ):
        if type(value[key]) is not int or not previous[key] <= value[key] <= cap:
            raise ValueError
    if value["projects_failed"] + value["projects_fetched"] > min(
        MAX_PROJECT_DETAILS, value["projects_discovered"]
    ):
        raise ValueError
    if (
        value["pages_fetched"] + value["projects_fetched"] + value["projects_failed"]
        > value["request_attempts"]
        or project_ids is not None
        and value["pages_fetched"] != 0
    ):
        raise ValueError
    if value["include_type"] != ("explicit" if project_ids is not None else scope) or value[
        "status"
    ] not in ("partial", "failed", "complete"):
        raise ValueError
    if (
        not isinstance(value["limitations"], list)
        or len(value["limitations"]) > 20
        or any(
            v not in (*LIMITATIONS.values(), CLOCK_REVERSAL_LIMITATION)
            for v in value["limitations"]
        )
    ):
        raise ValueError
    for key in ("started_at", "finished_at"):
        stamp = value[key]
        if stamp is not None and (
            not isinstance(stamp, str)
            or datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%dT%H:%M:%SZ")
            != stamp
        ):
            raise ValueError
    return value


def _receive(process, request, timeout=API_SECONDS):
    retrieval = _initial(request["scope"], request["project_ids"], _now())
    projects: list[Any] = []
    receipts: list[Any] = []
    buffer = bytearray()
    matching_limitations: list[Any] = []
    client_id = None
    deadline, transferred = time.monotonic() + timeout, 0
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if not selector.select(max(0, deadline - time.monotonic())):
                    break
                block = os.read(process.stdout.fileno(), 65536)
                if not block:
                    break
                transferred += len(block)
                if transferred > MAX_IPC_BYTES:
                    break
                buffer.extend(block)
                while b"\n" in buffer:
                    line, _, buffer = buffer.partition(b"\n")
                    message = decode_json(line)
                    if not isinstance(message, dict):
                        raise ValueError
                    kind = message.get("kind")
                    if kind == "attempt" and set(message) == {"kind", "count"}:
                        count = message["count"]
                        if (
                            type(count) is not int
                            or count != retrieval["request_attempts"] + 1
                            or count > MAX_REQUEST_ATTEMPTS
                        ):
                            raise ValueError
                        retrieval["request_attempts"] = count
                        continue
                    if kind == "input_error" and set(message) == {"kind"}:
                        raise InvalidSnapshotError(
                            "Workspace authentication or environment identity is invalid"
                        )
                    if kind == "credential" and set(message) == {"kind", "client_id"}:
                        masked = message["client_id"]
                        if client_id is not None or not is_masked_client_id(masked):
                            raise ValueError
                        client_id = masked
                        continue
                    if kind == "limitation" and message == {
                        "kind": "limitation",
                        "value": EXCLUDED_PROJECTS_LIMITATION,
                    }:
                        if not matching_limitations:
                            matching_limitations.append(EXCLUDED_PROJECTS_LIMITATION)
                        continue
                    if kind == "progress" and set(message) == {"kind", "retrieval"}:
                        retrieval = _validate_progress(
                            message["retrieval"],
                            retrieval,
                            request["scope"],
                            request["project_ids"],
                        )
                    elif kind == "project" and set(message) == {"kind", "project", "received_at"}:
                        clean, excluded = sanitize_projects(
                            request["platform"], [message["project"]]
                        )
                        stamp = message["received_at"]
                        if (
                            excluded
                            or clean[0] != message["project"]
                            or len(projects) >= MAX_PROJECT_DETAILS
                            or any(p["id"] == clean[0]["id"] for p in projects)
                            or (
                                request["project_ids"] is not None
                                and clean[0]["id"] not in request["project_ids"]
                            )
                        ):
                            raise ValueError
                        if (
                            not isinstance(stamp, str)
                            or datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").strftime(
                                "%Y-%m-%dT%H:%M:%SZ"
                            )
                            != stamp
                        ):
                            raise ValueError
                        projects.append(clean[0])
                        receipts.append(stamp)
                    elif kind == "done" and set(message) == {
                        "kind",
                        "retrieval",
                        "checked_at",
                        "failure",
                    }:
                        retrieval = _validate_progress(
                            message["retrieval"],
                            retrieval,
                            request["scope"],
                            request["project_ids"],
                        )
                        if message["failure"] not in (
                            None,
                            "permission_denied",
                            "collection_error",
                            "unsupported",
                            "unknown",
                        ):
                            raise ValueError
                        checked = min(receipts) if receipts else message["checked_at"]
                        if checked is not None and (
                            not isinstance(checked, str)
                            or datetime.strptime(checked, "%Y-%m-%dT%H:%M:%SZ").strftime(
                                "%Y-%m-%dT%H:%M:%SZ"
                            )
                            != checked
                        ):
                            raise ValueError
                        return {
                            "retrieval": retrieval,
                            "projects": projects,
                            "checked_at": checked,
                            "failure": message["failure"],
                            "matching_limitations": matching_limitations,
                            "client_id": client_id,
                        }
                    else:
                        raise ValueError
    except (ValueError, TypeError, KeyError, IndexError, TransportError):
        # Malformed or failed worker output falls through to a bounded partial/failure
        # result below, retaining project observations that already passed validation.
        pass
    _limit(retrieval, LIMITATIONS["worker"])
    end = _now()
    if (
        retrieval["started_at"] is None
        or end < retrieval["started_at"]
        or CLOCK_REVERSAL_LIMITATION in retrieval["limitations"]
    ):
        retrieval["started_at"] = retrieval["finished_at"] = None
        _limit(retrieval, CLOCK_REVERSAL_LIMITATION)
    else:
        retrieval["finished_at"] = end
    retrieval["status"] = "partial" if projects else "failed"
    return {
        "retrieval": retrieval,
        "projects": projects,
        "checked_at": min(receipts) if receipts else None,
        "failure": "collection_error",
        "matching_limitations": matching_limitations,
        "client_id": client_id,
    }


def _acquire(request, credentials=None):
    environment = {
        key: os.environ[key]
        for key in ("PATH", "SYSTEMROOT", "WINDIR", "ORG_ID", "CLIENT_ID", "SECRET", "SCOPES")
        if key in os.environ
    }
    if credentials is not None:
        # A profile was read by the main process, because the worker has no HOME.
        # Its four values replace the same four variables, so sources never mix.
        environment.update(
            ORG_ID=credentials.org_id,
            CLIENT_ID=credentials.client_id,
            SECRET=credentials.secret,
            SCOPES=credentials.scopes,
        )
    # No PYTHONPATH: it would put site-packages before the standard library.
    environment.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    with tempfile.TemporaryFile() as source:
        source.write(bounded_json(request))
        source.seek(0)
        with (
            hold_interrupts() as held,
            subprocess.Popen(
                worker_command(__name__),
                stdin=source,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=environment,
                start_new_session=True,
            ) as process,
        ):
            try:
                held.release()
                return _receive(process, request)
            finally:
                _stop(process)


def collect_workspace_usage(
    implementation,
    *,
    organization_context,
    company_context=None,
    config_path=None,
    profile=None,
    scope="all",
    project_ids=None,
    components=None,
    report=None,
):
    """Collect optional evidence; return the same bound contract as offline replay.

    ``report`` receives ``(kind, text)`` pairs: a ``notice`` or ``warning`` about
    the credential source and one ``info`` line about the wait before collection,
    and one ``info`` line that names the source afterward. No pair ever holds any part of the secret.
    """
    selected = preflight_collection(
        implementation,
        organization_context=organization_context,
        company_context=company_context,
        components=components,
        scope=scope,
        project_ids=project_ids,
    )
    # Fingerprint before credentials or network work: an unfingerprintable
    # snapshot (for example NaN) is invalid input, not a reason to collect.
    digest = snapshot_digest(implementation.raw)
    request = {
        "platform": implementation.platform,
        "instance_id": implementation.instance_id,
        "org_id": organization_context,
        "company_id": company_context,
        "config_path": str(config_path) if config_path is not None else None,
        "scope": scope,
        "project_ids": project_ids,
    }

    def announce(chosen):
        if report is not None:
            for code, text in chosen.notices:
                report("notice", f"{code}: {text}")
            for _, text in chosen.warnings:
                report("warning", text)

    try:
        source = select_source(
            implementation.platform,
            config_path=config_path,
            profile=profile,
            expected_org=organization_context,
        )
    except InvalidSnapshotError as error:
        # A profile file that was found and then failed its checks is reported
        # as a config file is: the warning, then the source, then the error.
        failed = getattr(error, "source", None)
        if failed is not None:
            announce(failed)
            if report is not None:
                report("info", failed.describe())
        raise
    announce(source)
    if report is not None:
        minutes = (API_SECONDS + MATCHING_SECONDS) // 60
        report("info", f"reading Workspace projects; this can take up to {minutes} minutes")
    with interrupt_on_termination():
        try:
            acquired = (
                _acquire(request)
                if source.credentials is None
                else _acquire(request, source.credentials)
            )
        except InvalidSnapshotError:
            if report is not None:
                report("info", source.describe())
            raise
        if report is not None:
            report("info", source.describe(acquired.get("client_id")))
        retrieval = acquired["retrieval"]
        if report is not None:
            for reason in ("projects", "cap"):
                if LIMITATIONS[reason] in retrieval["limitations"]:
                    report(
                        "warning",
                        f"{LIMITATIONS[reason]}; "
                        "use --workspace-usage-project ID to choose the projects",
                    )
        limitations = list(retrieval["limitations"]) + acquired.get("matching_limitations", [])
        # Ask the SDK about a shared derived-field ID once, under its metric or
        # dimension type, then give the derived-field entry the same result.
        pairs, _ = shared_component_ids((c["type"], c["id"]) for c in selected)
        lookup = [
            c for c in selected if c["type"] != "derived_field" or (c["type"], c["id"]) not in pairs
        ]
        matches = (
            match_projects(
                implementation.platform, acquired["projects"], lookup, acquired["checked_at"]
            )
            if acquired["projects"]
            else None
        )
    if matches is not None:
        results = list(matches.results)
        for record in matches.results:
            partner = pairs.get((record["component"]["type"], record["component"]["id"]))
            if partner is not None:
                results.append(
                    {**deepcopy(record), "component": {"type": partner[0], "id": partner[1]}}
                )
        results.sort(key=lambda r: (r["component"]["type"], r["component"]["id"]))
        limitations.extend(matches.limitations)
    elif retrieval["status"] == "complete" and retrieval["projects_discovered"] == 0:
        results = [candidate_record(c, acquired["checked_at"], []) for c in selected]
        limitations.append("No projects were visible in the checked project scope")
    else:
        results = []
    collection = {
        "status": "partial" if results or acquired["projects"] else "failed",
        "project_scope": {"kind": "explicit_projects", "project_ids": project_ids}
        if project_ids is not None
        else {"kind": "accessible_projects"},
        "permission_visibility": "limited",
        "limitations": list(dict.fromkeys(limitations + [CANDIDATE_LIMITATION])),
        "source": {
            "kind": "sdk_candidates",
            "sdk": SDK_VERSIONS[implementation.platform][0],
            "version": SDK_VERSIONS[implementation.platform][1],
        },
        "retrieval": retrieval,
    }
    if acquired["failure"] or collection["status"] == "failed":
        collection["failure"] = acquired["failure"] or "collection_error"
    if not results and collection["status"] == "partial":
        collection["limitations"].append(NO_RESULTS_LIMITATION)
    target = {
        "platform": implementation.platform,
        "ims_org_id": organization_context,
        "data_view_id" if implementation.platform == "cja" else "rsid": implementation.instance_id,
        "snapshot_digest": digest,
    }
    if implementation.platform == "aa":
        target["global_company_id"] = company_context
    context = {
        "organization_context": organization_context,
        "company_context": company_context,
    }
    evidence, shortened = shorten_project_lists(
        {
            "schema_version": 1,
            "target": target,
            "collection": collection,
            "requested_components": selected,
            "results": results,
        },
        implementation,
        generated_at=_now(),
        **context,
    )
    if shortened and report is not None:
        report(
            "warning",
            f"{shortened:,} components have more matching projects than the report can hold; "
            "their lists are shortened, and each one states its full count",
        )
    if NAMES_LIMITATION in evidence["collection"]["limitations"] and report is not None:
        report("warning", NAMES_LIMITATION)
    return bind_workspace_usage(evidence, implementation, **context)


if __name__ == "__main__":
    _child()
