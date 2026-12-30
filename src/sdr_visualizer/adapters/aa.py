"""AA adapter: aa_auto_sdr JSON output -> normalized Implementation.

eVars and props both map to dimensions (with platform_specific preserving
allocation/expiration/prop-specific flags); events map to metrics;
classifications attach as tags on the parent dimension.
"""

from __future__ import annotations

import json
import math
import re

from sdr_visualizer.adapters.owners import owner_text
from sdr_visualizer.core.attribution import allocation_models
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.models import (
    CalculatedMetric,
    Component,
    Implementation,
    Polarity,
    Segment,
)
from sdr_visualizer.core.structure_limits import (
    validate_decoded_structure,
    validate_definition_structure,
    validate_snapshot_structure,
    validate_unicode_scalars,
)
from sdr_visualizer.input.json_io import DuplicateJSONKeyError, unique_object

# A custom variable slot: an eVar, prop, event, list variable or hierarchy
# with its slot number, optionally followed by a derived part such as
# "variables/evar12.merchandising". Adobe also makes an entry and an exit
# dimension for each prop and list variable ("variables/entryprop4") and an
# instances metric for each eVar ("metrics/evar12instances"); they take the
# customer's name for the slot, so they are not built-ins either. Other
# numbered IDs, such as "variables/pageeventvar2", are Adobe's own.
# Mirrors sdr-grader (#207).
_CUSTOM_SLOT_ID = re.compile(
    r"(?:[a-z]+/)?"
    r"(?:(?:entry|exit)?(?:prop|listvariable)\d+|evar\d+(?:instances)?|event\d+|hier\d+)"
    r"(?![a-z0-9])",
    re.IGNORECASE,
)


def adapt(snapshot: dict[str, object], *, source: str = "<unknown>") -> Implementation:
    """Convert a parsed aa_auto_sdr JSON snapshot into an Implementation."""
    if not isinstance(snapshot, dict):
        raise InvalidSnapshotError(f"expected top-level JSON object, got {type(snapshot).__name__}")
    validate_snapshot_structure(snapshot, label="AA snapshot")

    if "report_suite" in snapshot:
        rs = snapshot["report_suite"]
    elif "reportSuite" in snapshot:
        rs = snapshot["reportSuite"]
    else:
        raise InvalidSnapshotError("AA snapshot missing 'report_suite' object; not an AA snapshot?")
    if not isinstance(rs, dict):
        raise InvalidSnapshotError(
            f"AA snapshot 'report_suite' must be an object; got {type(rs).__name__}"
        )
    instance_id = _present(rs.get("rsid")) or _present(rs.get("RSID"))
    if not instance_id:
        raise InvalidSnapshotError("AA snapshot 'report_suite' missing 'rsid'")
    instance_name = _present(rs.get("name")) or instance_id
    snapshot_taken_at = snapshot.get("captured_at") or snapshot.get("captured")
    if isinstance(snapshot_taken_at, str):
        snapshot_taken_at = snapshot_taken_at.strip() or None
    else:
        snapshot_taken_at = None
    adapter_version = _present(snapshot.get("tool_version")) or "unknown"

    dims_raw = _ensure_list(snapshot, "dimensions")
    metrics_raw = _ensure_list(snapshot, "metrics")
    classifications_by_parent = _index_classifications(snapshot.get("classifications"))

    dimensions = [
        _component_from_record(r, "dimension", classifications_by_parent, index=index)
        for index, r in enumerate(dims_raw)
    ]
    metrics = [
        _component_from_record(r, "metric", classifications_by_parent, index=index)
        for index, r in enumerate(metrics_raw)
    ]
    calculated_metrics = [
        _calc_from_record(r, index=index)
        for index, r in enumerate(_optional_list(snapshot, "calculated_metrics"))
    ]
    segments = [
        _segment_from_record(r, index=index)
        for index, r in enumerate(_optional_list(snapshot, "segments"))
    ]

    return Implementation(
        platform="aa",
        instance_id=instance_id,
        instance_name=instance_name,
        snapshot_taken_at=snapshot_taken_at,
        snapshot_source=source,
        adapter_version=adapter_version,
        metrics=metrics,
        dimensions=dimensions,
        segments=segments,
        calculated_metrics=calculated_metrics,
        derived_fields=[],  # CJA-only concept
        raw=snapshot,
    )


# ---------------------------------------------------------------------------
# Components (dimensions and metrics)
# ---------------------------------------------------------------------------


def _component_from_record(
    record: object,
    component_type: str,
    classifications_by_parent: dict[str, list[str]],
    *,
    index: int | None = None,
) -> Component:
    context = _record_context(f"{component_type}s", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected {component_type} record to be an object, "
            f"got {type(record).__name__}"
        )
    component_id = _present(record.get("id"))
    if not component_id:
        raise InvalidSnapshotError(
            f"{context}: {component_type} record is missing 'id' (required key)"
        )

    name = _present(record.get("name")) or component_id
    description = _normalize_description(record.get("description"))
    data_type = _present(record.get("type"))
    polarity = _normalize_polarity(record.get("polarity"))
    tags = _parse_tag_list(record.get("tags"))
    # Pick up classifications attached to this component as tags.
    extra_class_tags = classifications_by_parent.get(component_id, [])
    if extra_class_tags:
        tags = sorted(set([*tags, *extra_class_tags]))

    handled = {"id", "name", "description", "type", "polarity", "tags"}
    platform_specific = {k: v for k, v in record.items() if k not in handled}
    # Adobe ships every component that is not a numbered custom slot, and a
    # customer cannot rename one. Same platform_specific key as sdr-grader.
    platform_specific["aa_builtin"] = _CUSTOM_SLOT_ID.match(component_id) is None

    return Component(
        id=component_id,
        name=name,
        description=description,
        component_type=component_type,  # type: ignore[arg-type]
        data_type=data_type,
        polarity=polarity,
        created_at=_optional_timestamp(record.get("created")),
        modified_at=_optional_timestamp(record.get("modified")),
        owner=owner_text(record.get("owner_id")),
        tags=tags,
        platform_specific=platform_specific,
    )


def _index_classifications(classifications: object) -> dict[str, list[str]]:
    """AA classifications attach to a parent dimension by ID; surface as tags."""
    out: dict[str, list[str]] = {}
    if not isinstance(classifications, list):
        return out
    for entry in classifications:
        if not isinstance(entry, dict):
            continue
        parent = _present(entry.get("parent"))
        if not parent:
            continue
        label = _present(entry.get("name")) or _present(entry.get("id"))
        if not label:
            continue
        out.setdefault(parent, []).append(label)
    return out


# ---------------------------------------------------------------------------
# Calculated metrics
# ---------------------------------------------------------------------------


def _stringify_formula(formula: dict[str, object]) -> str:
    func = _text(formula.get("func"))
    if not func:
        if "formula" in formula:
            return ", ".join(
                f"{key}={_formula_value(value)}" for key, value in sorted(formula.items())
            )
        return ""
    args = formula.get("args") or []
    if not isinstance(args, list):
        args = [args]
    parts = [_stringify_formula_arg(a) for a in args]
    parts.extend(
        f"{key}={_formula_value(value)}"
        for key, value in sorted(formula.items())
        if key not in ("func", "args")
    )
    return f"{func}({', '.join(parts)})"


def _formula_value(value: object) -> str:
    if isinstance(value, dict) and ("func" in value or "formula" in value):
        return _stringify_formula(value)
    if isinstance(value, list):
        return "[" + ", ".join(_formula_value(item) for item in value) + "]"
    # Text for people, not JSON for a program, so NaN may show.
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=True)


def _stringify_formula_arg(arg: object) -> str:
    if isinstance(arg, dict):
        # Nested formula: render it the same way instead of leaking a
        # Python dict repr into user-facing formula summaries.
        rendered = _stringify_formula(arg)
        return rendered or _text(arg.get("func")) or "?"
    if isinstance(arg, str) and arg.startswith(
        ("metrics/", "variables/", "segments/", "calculatedMetrics/")
    ):
        return arg
    return _formula_value(arg)


def _calc_from_record(record: object, *, index: int | None = None) -> CalculatedMetric:
    context = _record_context("calculated_metrics", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected calculated metric to be an object, got {type(record).__name__}"
        )
    metric_id = _present(record.get("id"))
    if not metric_id:
        raise InvalidSnapshotError(f"{context}: calc metric missing 'id' (required key)")
    name = _present(record.get("name")) or metric_id
    description = _normalize_description(record.get("description"))
    definition = record.get("definition") or {}
    if not isinstance(definition, dict):
        definition = {}
    formula = definition.get("formula")
    if isinstance(formula, dict) and set(definition) - {"func", "version", "formula"}:
        formula = definition
    if isinstance(formula, dict):
        validate_definition_structure(formula, label=f"calculated metric formula {metric_id!r}")
        formula_text = _stringify_formula(formula)
    else:
        formula_text = ""
    # Reference extraction walks the whole definition, not only its formula.
    validate_definition_structure(definition, label=f"calculated metric definition {metric_id!r}")
    references, reference_types = _extract_aa_references(definition, include_args=True)

    attribution_model = _str_or_none(record.get("attribution") or record.get("attribution_model"))
    allocation = _str_or_none(record.get("allocation"))
    if not attribution_model and not allocation:
        # aa_auto_sdr writes neither field. It keeps the formula as Adobe returns it.
        attribution_model, allocation = allocation_models(formula)

    return CalculatedMetric(
        id=metric_id,
        name=name,
        description=description,
        formula=formula if isinstance(formula, dict) else {},
        formula_text=formula_text,
        attribution_model=attribution_model,
        allocation=allocation,
        complexity_score=_as_float(record.get("complexity_score")),
        references=references,
        reference_types=reference_types,
        tags=_parse_tag_list(record.get("tags")),
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=owner_text(record.get("owner_id")),
    )


def _extract_aa_references(
    definition: object, *, include_args: bool = False
) -> tuple[list[str], dict[str, list[str]]]:
    """Read typed AST slots and legacy formula args, never predicate literals."""
    refs: dict[str, list[str]] = {}
    ordered: dict[str, None] = {}
    seen: set[tuple[str, str]] = set()

    def add(scope: str, value: object) -> None:
        if isinstance(value, str) and value and (scope, value) not in seen:
            seen.add((scope, value))
            refs.setdefault(scope, []).append(value)
            ordered[value] = None

    def walk(node: object) -> None:
        if isinstance(node, dict):
            func = node.get("func")
            if func in ("attr", "event", "metric"):
                add("dimension" if func == "attr" else "metric", node.get("name"))
            elif func == "segment-ref":
                add("segment", node.get("id"))
            elif func == "segment" and not any(
                k in node for k in ("container", "pred", "definition")
            ):
                # The same keys in the same order as the anatomy tree.
                keys = ("segment_id", "name", "id")
                add("segment", next(filter(None, (_text(node.get(k)) for k in keys)), None))
            for key, value in node.items():
                if include_args and key == "args" and isinstance(value, list):
                    for arg in value:
                        if isinstance(arg, str):
                            for prefix, scope in (
                                ("metrics/", "metric"),
                                ("variables/", "dimension"),
                                ("segments/", "segment"),
                                ("calculatedMetrics/", "metric"),
                            ):
                                if arg.startswith(prefix):
                                    add(scope, arg)
                        else:
                            walk(arg)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(definition)
    return list(ordered), refs


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def _segment_from_record(record: object, *, index: int | None = None) -> Segment:
    context = _record_context("segments", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected segment to be an object, got {type(record).__name__}"
        )
    segment_id = _present(record.get("id"))
    if not segment_id:
        raise InvalidSnapshotError(f"{context}: segment missing 'id' (required key)")
    name = _present(record.get("name")) or segment_id
    description = _normalize_description(record.get("description"))
    definition = record.get("definition") or {}
    if not isinstance(definition, dict):
        # Stored, walked, and reported shapes must agree; a non-object is empty.
        definition = {}
    validate_definition_structure(definition, label=f"segment definition {segment_id!r}")
    nesting_depth, container_types = _walk_segment_definition(definition)
    references, reference_types = _extract_aa_references(definition)

    return Segment(
        id=segment_id,
        name=name,
        description=description,
        definition=definition,
        nesting_depth=nesting_depth,
        container_types=container_types,
        references=references,
        reference_types=reference_types,
        tags=_parse_tag_list(record.get("tags")),
        created_at=_optional_timestamp(record.get("created")),
        modified_at=_optional_timestamp(record.get("modified")),
        owner=owner_text(record.get("owner_id")),
    )


def _walk_segment_definition(definition: object) -> tuple[int, list[str]]:
    """Compute container nesting depth and distinct container contexts.

    Depth counts only `func == "container"` nodes along the deepest
    container chain — not raw JSON nesting. A definition with no
    containers has depth 0.
    """
    contexts: list[str] = []
    seen: set[str] = set()

    def visit(node: object, depth: int) -> int:
        max_depth = depth
        if isinstance(node, dict):
            child_depth = depth
            if node.get("func") == "container":
                child_depth = depth + 1
                max_depth = child_depth
                ctx = _text(node.get("context"))
                if ctx and ctx not in seen:
                    seen.add(ctx)
                    contexts.append(ctx)
            for value in node.values():
                max_depth = max(max_depth, visit(value, child_depth))
        elif isinstance(node, list):
            for item in node:
                max_depth = max(max_depth, visit(item, depth))
        return max_depth

    return visit(definition, 0), contexts


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# The newest aa_auto_sdr version this release was validated against.
# Advance from recorded release validation with that exact generator version
# and the historical compatibility corpus; snapshot declarations alone do not
# establish this marker. Undeclared versions stay unknown and do not warn.
# The compatibility policy warns about newer declared versions, never refuses.
TESTED_THROUGH_GENERATOR_VERSION = "1.29.2"


def generator_version_warning(adapter_version: str) -> str | None:
    """Return warning text when the snapshot's generator is newer than the
    newest version this release was tested against, else None. Unparseable
    versions ("unknown", empty, suffixed builds) never warn. This helper has a
    behavior-identical sibling copy in sdr-grader; the per-platform constant
    value is the one deliberate difference."""
    tested = _version_tuple(TESTED_THROUGH_GENERATOR_VERSION)
    seen = _version_tuple(adapter_version)
    if tested is None or seen is None or seen <= tested:
        return None
    return (
        f"snapshot generator version {adapter_version} is newer than the "
        f"newest version this release was tested against "
        f"({TESTED_THROUGH_GENERATOR_VERSION}); newer snapshot fields may "
        "not be represented"
    )


def _version_tuple(value: str) -> tuple[int, ...] | None:
    parts = str(value).strip().split(".")
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None


def _optional_timestamp(value: object) -> str | None:
    """Keep created_at/modified_at only if they're already a non-empty string.

    aa_auto_sdr's created/modified fields are declared str|None in the
    internal model, but a raw export can carry a non-string value (e.g. an
    epoch int); a bare passthrough would leak that shape straight into the
    payload. A non-string timestamp is treated as *missing* rather than
    coerced to a numeric string: `_compact` then drops the key, and the
    client renders the em-dash it already shows for a genuinely absent
    timestamp — which beats both a stringified epoch and the 1970-date bug a
    raw int would cause downstream. Same helper as cja.py's copy (adapters
    stay standalone reference examples, so it's intentionally duplicated)."""
    return value if isinstance(value, str) and value else None


def _parse_tag_list(value: object) -> list[str]:
    """aa_auto_sdr can ship `tags` as a JSON-encoded list string, same as
    cja_auto_sdr (see cja.py's copy — adapters stay standalone reference
    examples, so this helper is intentionally duplicated). Handles native
    lists and stringified lists. Ordinary JSON syntax failures fall back to
    `[]`; decoder resource failures are invalid snapshot input. Kept
    behavior-identical to sdr-grader's copy."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return _tag_names(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return []
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError("tag list JSON contains duplicate object keys") from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError("tag list JSON exceeds decoder limits") from exc
        validate_decoded_structure(parsed, label="tag list")
        validate_unicode_scalars(parsed, label="tag list")
        if isinstance(parsed, list):
            return _tag_names(parsed)
    return []


def _tag_names(values: list[object]) -> list[str]:
    """Keep string tags and reduce API tag objects to their useful identity.

    Null, numbers, booleans and empty strings are not tags. Turning them into
    "None", "7" or "False" would count an untagged component as tagged.
    """
    tags = []
    for value in values:
        if isinstance(value, dict):
            value = value.get("name") or value.get("id")
        if isinstance(value, str) and value:
            tags.append(value)
    return tags


def _optional_list(snapshot: dict[str, object], key: str) -> list[object]:
    """Optional sections (segments, calculated_metrics) may be absent or null,
    but a present non-list value is a malformed export, not an empty one.
    Kept behavior-identical to the sibling copy in sdr-grader."""
    value = snapshot.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvalidSnapshotError(
            f"AA snapshot '{key}' must be a list, got {type(value).__name__}"
        )
    return value


def _as_float(value: object) -> float:
    """The visualizer's variant of sdr-grader's `_safe_float`.
    Two intentional deltas from the grader, both driven by visualizer-only
    behavior — do NOT reconcile them away to match the sibling:

    1. A present but unconvertible value RAISES InvalidSnapshotError (the
       grader returns a default). Trend mode relies on the raise to skip a
       malformed snapshot; a single snapshot exits 3.
    2. NaN/Infinity pass through unchanged (the grader coerces them to a
       default). The renderer's allow_nan=False guard then rejects the
       snapshot loudly (audit H2) — a report that cannot boot in a browser is
       worse than a rejected one.

    Falsy input keeps the old `value or 0.0` default."""
    if not value:
        return 0.0
    try:
        if not isinstance(value, (str, int, float)):
            raise TypeError
        return float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidSnapshotError(f"expected a number, got {type(value).__name__}") from exc


def _text(value: object) -> str | None:
    """Return a non-empty string, or None for anything else."""
    return value if isinstance(value, str) and value else None


def _present(value: object) -> str | None:
    """Return text or a number as text; every other value is a missing one.

    Pandas writes NaN for empty cells. A boolean, a list or an object names nothing,
    and its Python repr would only look like a name. Behavior-identical to
    sdr-grader's copy.
    """
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return str(value) if value else None


def _str_or_none(value: object) -> str | None:
    """Keep a string field; drop any other JSON value so the payload stays typed."""
    return value if isinstance(value, str) else None


def _record_context(collection: str, index: int | None) -> str:
    """Return bounded structural context without including record values."""
    suffix = f"[{index}]" if index is not None else " record"
    return f"AA {collection}{suffix}"


def _ensure_list(snapshot: dict[str, object], key: str) -> list[object]:
    """Absent or null is empty; any other non-list value (even a falsy one) is malformed."""
    value = snapshot.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvalidSnapshotError(
            f"AA snapshot '{key}' must be a list, got {type(value).__name__}"
        )
    return value


def _normalize_description(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or stripped == "-":
        return None
    return stripped


_POLARITIES: dict[object, Polarity] = {
    "positive": "positive",
    "negative": "negative",
    "neutral": "neutral",
}


def _normalize_polarity(value: object) -> Polarity | None:
    return _POLARITIES.get(value.strip().lower()) if isinstance(value, str) else None
