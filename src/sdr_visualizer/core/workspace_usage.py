"""Versioned, strictly bound Workspace evidence; independent of catalog references."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.models import CalculatedMetric, Component, Implementation, Segment
from sdr_visualizer.core.structure_limits import MAX_SNAPSHOT_NODES, MAX_STRUCTURE_DEPTH

MAX_INPUT_BYTES = 2_097_152
# Room for the most components a run may request (2,000) with every result.
MAX_PAYLOAD_BYTES = 3_145_728
MAX_PROJECT_OCCURRENCES = 10_000
# One collection reads at most this many project definitions. The index stops at
# the same number, so every project that it finds can be read.
MAX_PROJECT_DETAILS = 1_000
MAX_INDEX_PAGES = 20
# The index pages, the project definitions, a few sign-in and identity requests,
# and room for retries.
MAX_REQUEST_ATTEMPTS = 1_280
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
DIGEST_ALGORITHM = "sdr-python-json-sha256-v1"
NO_RESULTS_LIMITATION = "No results were collected"
CLOCK_REVERSAL_LIMITATION = "Collection clock moved backwards; retrieval interval unavailable"


def _object(properties, optional=()):
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
        "additionalProperties": False,
    }


def _string(maximum=512, nullable=False, minimum=1, pattern=None):
    result = {
        "type": ["string", "null"] if nullable else "string",
        "minLength": minimum,
        "maxLength": maximum,
    }
    if pattern:
        result["pattern"] = pattern
    return result


def _enum(*values):
    return {"enum": list(values)}


def _array(items, maximum, minimum=0, unique=False):
    return {
        "type": "array",
        "items": items,
        "maxItems": maximum,
        "minItems": minimum,
        "uniqueItems": unique,
    }


ID = _string(pattern=r"^[^\u0000-\u001f\u007f-\u009f]+$")
LIMITATIONS = _array(_string(256), 20)
STATUS = _enum("complete", "partial", "failed")
FAILURE = _enum("permission_denied", "collection_error", "unsupported", "unknown")
COMPONENT = _object(
    {
        "type": _enum("metric", "dimension", "derived_field", "segment", "calculated_metric"),
        "id": ID,
    }
)
SCOPE = {
    "oneOf": [
        _object({"kind": _enum("accessible_projects")}),
        _object({"kind": _enum("explicit_projects"), "project_ids": _array(ID, 10_000, 1, True)}),
    ]
}
DIGEST = _object(
    {"algorithm": _enum(DIGEST_ALGORITHM), "value": _string(64, pattern=r"^[0-9a-f]{64}$")}
)
TARGET = {
    "oneOf": [
        _object(
            {
                "platform": _enum("cja"),
                "ims_org_id": ID,
                "data_view_id": ID,
                "snapshot_digest": DIGEST,
            }
        ),
        _object(
            {
                "platform": _enum("aa"),
                "ims_org_id": ID,
                "global_company_id": ID,
                "rsid": ID,
                "snapshot_digest": DIGEST,
            }
        ),
    ]
}
RETRIEVAL = _object(
    {
        "status": STATUS,
        "started_at": _string(64, True),
        "finished_at": _string(64, True),
        "include_type": _enum("all", "owned", "shared", "explicit"),
        **{
            key: {"type": "integer", "minimum": 0, "maximum": cap}
            for key, cap in [
                ("request_attempts", MAX_REQUEST_ATTEMPTS),
                ("pages_fetched", MAX_INDEX_PAGES),
                ("projects_discovered", 10_000),
                ("projects_fetched", MAX_PROJECT_DETAILS),
                ("projects_failed", MAX_PROJECT_DETAILS),
            ]
        },
        "limitations": LIMITATIONS,
    }
)
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Workspace project usage v1",
    **_object(
        {
            "schema_version": {"type": "integer", "enum": [1]},
            "target": TARGET,
            "collection": _object(
                {
                    "status": STATUS,
                    "project_scope": SCOPE,
                    "permission_visibility": _enum("limited", "unknown"),
                    "limitations": LIMITATIONS,
                    "failure": FAILURE,
                    "source": _object(
                        {
                            "kind": _enum("sdk_candidates"),
                            "sdk": _enum("cjapy", "aanalytics2"),
                            "version": _string(64, True),
                        }
                    ),
                    "retrieval": RETRIEVAL,
                },
                ("failure", "source", "retrieval"),
            ),
            "requested_components": _array(COMPONENT, 2000, 1, True),
            "results": _array(
                _object(
                    {
                        "component": COMPONENT,
                        "status": STATUS,
                        "checked_at": _string(64, True, 0),
                        "match_basis": _enum("exact_component_id", "unverified_lookup"),
                        "projects": _array(_object({"id": ID, "name": _string(256, True)}), 10_000),
                        "limitations": LIMITATIONS,
                        "failure": FAILURE,
                    },
                    ("failure",),
                ),
                2000,
            ),
        }
    ),
}


# The text that tells duplicate entries apart. One encoder serves every entry.
_canonical_json = json.JSONEncoder(sort_keys=True).encode


def _reject(path, reason):
    raise InvalidSnapshotError(f"Workspace usage {_path_text(path)}: {reason}")


def _path_text(path):
    """Write a location: text, or a ``(parent, key or index)`` pair of any depth."""
    steps = []
    while type(path) is tuple:
        path, step = path
        steps.append(f"[{step}]" if type(step) is int else f".{step}")
    return path + "".join(reversed(steps))


def validate_json_value(value, *, max_depth=20, max_nodes=100_000):
    """Iteratively bound native values before recursive serialization/validation."""
    # This runs once per JSON value, so the common kinds are written out here.
    stack = [(value, 0)]
    nodes = 0
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if nodes > max_nodes or depth > max_depth:
            _reject("$", "structure limit exceeded")
        kind = type(node)
        if kind is str:
            if not node.isascii():
                _unicode(node)
        elif kind is dict:
            for key in node:
                if type(key) is not str:
                    _reject("$", "object keys must be strings")
                if not key.isascii():
                    _unicode(key)
            below = depth + 1
            stack.extend([(child, below) for child in node.values()])
        elif kind is list:
            below = depth + 1
            stack.extend([(child, below) for child in node])
        elif node is not None and kind not in (int, float, bool):
            _reject("$", "not a JSON value")
        elif kind is float and not math.isfinite(node):
            _reject("$", "non-finite number")


def _unicode(value):
    if _SURROGATE_RE.search(value):
        _reject("$", "Unicode surrogate code point")


_KIND_BY_PYTHON_TYPE = {
    dict: "object",
    list: "array",
    str: "string",
    int: "integer",
    type(None): "null",
}


def _validate(value, schema, path="$"):
    # Only an error needs the text of a path, so a child gets a pair instead.
    if "oneOf" in schema:
        matches = 0
        for branch in schema["oneOf"]:
            try:
                _validate(value, branch, path)
                matches += 1
            except InvalidSnapshotError:
                # Rejected branches are expected; only successful matches count.
                pass
        if matches != 1:
            _reject(path, "invalid object variant")
        return
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    actual = _KIND_BY_PYTHON_TYPE.get(type(value))
    if kind and actual not in kinds:
        _reject(path, "invalid value type")
    if "enum" in schema and value not in schema["enum"]:
        _reject(path, "unsupported value")
    if actual == "object":
        if set(value) - schema["properties"].keys() or set(schema["required"]) - value.keys():
            _reject(path, "unknown or missing fields")
        for key, child in value.items():
            _validate(child, schema["properties"][key], (path, key))
    elif actual == "array":
        if not schema["minItems"] <= len(value) <= schema["maxItems"]:
            _reject(path, "item count exceeds bounds")
        if schema["uniqueItems"] and len(set(map(_canonical_json, value))) != len(value):
            _reject(path, "duplicate entries")
        for index, child in enumerate(value):
            _validate(child, schema["items"], (path, index))
    elif actual == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 512):
            _reject(path, "string length exceeds bounds")
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            _reject(path, "invalid string")
    elif actual == "integer" and not schema.get("minimum", value) <= value <= schema.get(
        "maximum", value
    ):
        _reject(path, "count exceeds bounds")


def snapshot_digest(raw: dict[str, Any]) -> dict[str, str]:
    """Fingerprint the original parsed snapshot using Python JSON normalization."""
    validate_json_value(raw, max_depth=MAX_STRUCTURE_DEPTH, max_nodes=MAX_SNAPSHOT_NODES)
    try:
        serialized = json.dumps(
            raw, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("utf-8")
    except (ValueError, RecursionError, OverflowError) as exc:
        raise InvalidSnapshotError("Workspace usage snapshot cannot be fingerprinted") from exc
    return {"algorithm": DIGEST_ALGORITHM, "value": hashlib.sha256(serialized).hexdigest()}


@lru_cache(maxsize=1024)
def _time(value):
    if (
        not value
        or re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value
        )
        is None
    ):
        return None
    if value[-1] != "Z" and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _failure(item, path):
    if (item["status"] == "failed" and "failure" not in item) or (
        item["status"] == "complete" and "failure" in item
    ):
        _reject(path, "failure category contradicts status")


def _retrieval(collection):
    r = collection.get("retrieval")
    if r is None:
        return
    explicit = collection["project_scope"]["kind"] == "explicit_projects"
    if (r["include_type"] == "explicit") != explicit:
        _reject("collection.retrieval", "scope mismatch")
    discovered, fetched, failed = (
        r[k] for k in ("projects_discovered", "projects_fetched", "projects_failed")
    )
    if (
        (not explicit and discovered > MAX_PROJECT_DETAILS)
        or (explicit and discovered != len(collection["project_scope"]["project_ids"]))
        or fetched + failed > min(MAX_PROJECT_DETAILS, discovered)
        or r["pages_fetched"] + fetched + failed > r["request_attempts"]
        or (explicit and r["pages_fetched"] != 0)
    ):
        _reject("collection.retrieval", "inconsistent counters")
    if r["status"] == "complete" and (fetched != discovered or failed or r["limitations"]):
        _reject("collection.retrieval", "incomplete retrieval claimed complete")
    start, end = r["started_at"], r["finished_at"]
    parsed_start, parsed_end = _time(start), _time(end)
    if start is None and end is None:
        if CLOCK_REVERSAL_LIMITATION not in r["limitations"]:
            _reject("collection.retrieval", "missing interval requires clock reversal limitation")
    elif (
        start is None
        or end is None
        or parsed_start is None
        or parsed_end is None
        or parsed_end < parsed_start
    ):
        _reject("collection.retrieval", "invalid retrieval interval")


def component_inventory(implementation: Implementation) -> list[dict[str, str]]:
    """Return full typed catalog identities in stable catalog order, before filtering."""
    kinds: tuple[tuple[str, Sequence[Component | Segment | CalculatedMetric]], ...] = (
        ("metric", implementation.metrics),
        ("dimension", implementation.dimensions),
        ("derived_field", implementation.derived_fields),
        ("segment", implementation.segments),
        ("calculated_metric", implementation.calculated_metrics),
    )
    return [{"type": kind, "id": c.id} for kind, components in kinds for c in components]


Identity = tuple[str, str]


def shared_component_ids(
    identities: Iterable[Identity],
) -> tuple[dict[Identity, Identity], list[tuple[str, list[str]]]]:
    """Split repeated IDs into derived-field pairs and every other repeat.

    cja_auto_sdr writes each derived field twice by design: as a metric or
    dimension row, and in ``derived_fields.fields[]`` with the same ID. Those two
    entries are one component. Returns ``(pairs, conflicts)``: ``pairs`` maps each
    typed identity of such a pair to the other one, and ``conflicts`` lists every
    other repeated ID with all of its types, in first-seen order.
    """
    kinds_by_id: dict[str, list[str]] = {}
    for kind, identity in identities:
        kinds_by_id.setdefault(identity, []).append(kind)
    pairs: dict[Identity, Identity] = {}
    conflicts: list[tuple[str, list[str]]] = []
    for identity, kinds in kinds_by_id.items():
        if len(kinds) == 1:
            continue
        other = [kind for kind in kinds if kind != "derived_field"]
        if len(kinds) == 2 and len(other) == 1 and other[0] in ("metric", "dimension"):
            pairs[(other[0], identity)] = ("derived_field", identity)
            pairs[("derived_field", identity)] = (other[0], identity)
        else:
            conflicts.append((identity, kinds))
    return pairs, conflicts


def bind_workspace_usage(
    value: dict[str, Any],
    implementation: Implementation,
    *,
    organization_context: str,
    company_context: str | None = None,
) -> BoundWorkspaceUsage:
    """Validate and bind evidence atomically against the complete catalog inventory."""
    validate_json_value(value)
    _validate(value, SCHEMA)
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
        _reject("$", "input byte limit exceeded")
    # A copy of its own: the schema accepts only values that JSON keeps exactly.
    # json.dumps wrote this text above, so no key occurs twice.
    # ast-grep-ignore: json-loads-unique
    data = json.loads(text)
    target, collection = data["target"], data["collection"]
    platform = implementation.platform
    if (
        target["platform"] != platform
        or not organization_context
        or target["ims_org_id"] != organization_context
    ):
        _reject("target", "platform or organization mismatch")
    if platform == "aa":
        if not company_context or company_context != target["global_company_id"]:
            _reject("target.global_company_id", "company mismatch")
    elif company_context is not None:
        _reject("target", "company context forbidden for CJA")
    if (
        not implementation.instance_id
        or target["data_view_id" if platform == "cja" else "rsid"] != implementation.instance_id
    ):
        _reject("target", "instance mismatch")
    if target["snapshot_digest"] != snapshot_digest(implementation.raw):
        _reject("target.snapshot_digest", "snapshot mismatch")
    inventory = [(c["type"], c["id"]) for c in component_inventory(implementation)]
    pairs, conflicts = shared_component_ids(inventory)
    conflicted = {identity for identity, _ in conflicts}
    known = set(inventory)
    requested = {(c["type"], c["id"]) for c in data["requested_components"]}
    for kind, identity in requested:
        if (
            (kind, identity) not in known
            or identity in conflicted
            or (platform == "aa" and kind == "derived_field")
            or ((kind, identity) in pairs and pairs[(kind, identity)] not in requested)
        ):
            _reject("requested_components", "unknown or ambiguous exact component identity")
    _failure(collection, "collection")
    _retrieval(collection)
    source = collection.get("source")
    if source and source["sdk"] != ("cjapy" if platform == "cja" else "aanalytics2"):
        _reject("collection.source", "SDK platform mismatch")
    seen: dict[Identity, dict[str, Any]] = {}
    names: dict[str, Any] = {}
    occurrences = 0
    allowed_projects = set(collection["project_scope"].get("project_ids", ()))
    for record in data["results"]:
        key = (record["component"]["type"], record["component"]["id"])
        if key not in requested or key in seen:
            _reject("results", "unrequested or duplicate component")
        seen[key] = record
        _failure(record, "results")
        if source and record["match_basis"] != "unverified_lookup":
            _reject("results.match_basis", "SDK candidates must remain unverified")
        if record["status"] == "partial" and not (
            record["limitations"] or collection["limitations"]
        ):
            _reject("results.limitations", "partial result requires limitation")
        if (
            collection["status"] == "complete"
            and record["status"] != "complete"
            or collection["status"] == "failed"
            and record["status"] != "failed"
        ):
            _reject("results.status", "collection status contradiction")
        unique = {}
        for project in record["projects"]:
            occurrences += 1
            identity, name = project["id"], project["name"]
            if identity in names and names[identity] != name:
                _reject("results.projects", "conflicting project names")
            names[identity] = name
            if (
                collection["project_scope"]["kind"] == "explicit_projects"
                and identity not in allowed_projects
            ):
                _reject("results.projects", "project outside declared scope")
            unique[identity] = project
        record["projects"] = [unique[k] for k in sorted(unique)]
    if occurrences > MAX_PROJECT_OCCURRENCES or len(names) > MAX_PROJECT_OCCURRENCES:
        _reject(
            "results.projects",
            "project occurrence limit exceeded; choose fewer components or projects",
        )
    # Both entries of a derived-field pair are one component, so they show one usage.
    for key, partner in pairs.items():
        mine, theirs = seen.get(key), seen.get(partner)
        if (mine is None) != (theirs is None) or (
            mine is not None
            and theirs is not None
            and {**mine, "component": None} != {**theirs, "component": None}
        ):
            _reject("results", "one shared component has different results")
    if collection["status"] == "complete" and len(seen) != len(data["requested_components"]):
        _reject("collection", "complete collection requires every result")
    if (
        collection["status"] == "partial"
        and not seen
        and NO_RESULTS_LIMITATION not in collection["limitations"]
    ):
        _reject("collection.limitations", "no results collected requires explicit limitation")
    return BoundWorkspaceUsage(
        json.dumps(data, ensure_ascii=False, allow_nan=False), tuple(inventory)
    )


@dataclass(frozen=True)
class BoundWorkspaceUsage:
    """Validated evidence retained as immutable JSON; projections cannot mutate it."""

    _json: str
    _inventory: tuple[tuple[str, str], ...]

    @property
    def evidence(self):
        # json.dumps wrote this text, so no key occurs twice.
        # ast-grep-ignore: json-loads-unique
        return json.loads(self._json)

    def with_evidence(self, evidence: dict[str, Any]) -> BoundWorkspaceUsage:
        """Other evidence for the same snapshot, to measure it. Bind it before it is used."""
        return replace(self, _json=json.dumps(evidence, ensure_ascii=False, allow_nan=False))

    def project(self, generated_at: str) -> dict[str, Any]:
        generated = _time(generated_at)
        if generated is None:
            _reject("generated_at", "aware report timestamp required")
        data = self.evidence
        collection = data["collection"]
        retrieval = collection.get("retrieval")
        collection_limitations = list(collection["limitations"])
        if retrieval is not None:
            collection_limitations.extend(retrieval["limitations"])
        requested = {(c["type"], c["id"]) for c in data["requested_components"]}
        records, indices = {}, {}
        for index, record in enumerate(data["results"]):
            key = (record["component"]["type"], record["component"]["id"])
            records[key], indices[key] = record, index
        components = []
        for kind, identity in self._inventory:
            key = (kind, identity)
            if key not in requested:
                # A component without a row was not included in the collection.
                continue
            r = records.get(key)
            failed = collection["status"] == "failed"
            row: dict[str, Any] = {
                "component": {"type": kind, "id": identity},
                "state": "failed" if failed else "not_checked",
                "reason": "collection_failed" if failed else "no_result_collected",
                "time_quality": "missing",
                "checked_at_utc": None,
                "age_at_generation": None,
                "limitations": list(collection_limitations),
                # Preserve the effective limitations above for compatibility and
                # state derivation, while giving the catalog presentation the
                # narrower limitations attached to this component's result.
                "component_limitations": [],
            }
            if r is None:
                if "failure" in collection:
                    row["failure"] = collection["failure"]
            else:
                checked = _time(r["checked_at"])
                quality = (
                    ("missing" if not r["checked_at"] else "invalid")
                    if checked is None
                    else ("future" if checked > generated else "valid")
                )
                row.update(
                    time_quality=quality,
                    result_index=indices[key],
                    match_basis=r["match_basis"],
                    status=r["status"],
                    checked_at=r["checked_at"],
                    project_count=len(r["projects"]),
                )
                row["limitations"].extend(r["limitations"])
                row["component_limitations"].extend(r["limitations"])
                if "failure" in r or "failure" in collection:
                    row["failure"] = r.get("failure", collection.get("failure"))
                if checked:
                    row["checked_at_utc"] = checked.isoformat().replace("+00:00", "Z")
                if quality == "valid":
                    row["age_at_generation"] = (
                        "older_than_24h"
                        if (generated - checked).total_seconds() > 86400
                        else "within_24h"
                    )
                complete = (
                    collection["status"] == r["status"] == "complete"
                    and (retrieval is None or retrieval["status"] == "complete")
                    and not row["limitations"]
                )
                exact = r["match_basis"] == "exact_component_id"
                if r["status"] == "failed" and not r["projects"]:
                    state = "failed"
                elif r["projects"]:
                    state = "references_found" if exact and complete else "partial"
                else:
                    state = (
                        "no_references_found"
                        if complete and exact and quality == "valid"
                        else "partial"
                    )
                row.update(state=state, reason="attempted_result")
            components.append(row)
        summary = {
            status: sum(r["status"] == status for r in records.values())
            for status in ("complete", "partial", "failed")
        }
        summary.update(attempted=len(records), requested=len(requested))
        payload = {
            "schema_version": 1,
            "evidence": data,
            "generated_at": generated_at,
            "binding": {
                "organization_context": "operator_asserted",
                "snapshot": "matched",
                **(
                    {"company_context": "operator_asserted"}
                    if data["target"]["platform"] == "aa"
                    else {}
                ),
            },
            "summary": summary,
            "display": components,
        }
        if (
            len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            > MAX_PAYLOAD_BYTES
        ):
            _reject("$", "normalized payload byte limit exceeded; choose a narrower scope")
        return payload
