"""CJA adapter: cja_auto_sdr JSON output -> normalized Implementation.

Reads the JSON shape produced by `cja_auto_sdr ... --format json`. Maps
platform vocabulary into the model in core/models.py. Validates the input
shape and raises InvalidSnapshotError with an explicit message on failure.

See the tracked product contract for the normalized boundary and the upstream
cja_auto_sdr repository for its authoritative output shape.
"""

from __future__ import annotations

import json
import math

from sdr_visualizer.adapters.owners import cja_owner_text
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


def adapt(snapshot: dict[str, object], *, source: str = "<unknown>") -> Implementation:
    """Convert a parsed cja_auto_sdr JSON snapshot into an Implementation."""
    if not isinstance(snapshot, dict):
        raise InvalidSnapshotError(f"expected top-level JSON object, got {type(snapshot).__name__}")
    validate_snapshot_structure(snapshot, label="CJA snapshot")

    metadata = _require_dict(snapshot, "metadata")
    metrics_raw = _require_list(snapshot, "metrics")
    dimensions_raw = _require_list(snapshot, "dimensions")

    instance_id = (
        metadata.get("Data View ID") or metadata.get("data_view_id") or metadata.get("dataViewId")
    )
    if not instance_id:
        raise InvalidSnapshotError(
            "snapshot metadata is missing 'Data View ID'; not a CJA snapshot?"
        )

    instance_name = (
        _present(metadata.get("Data View Name"))
        or _present(metadata.get("data_view_name"))
        or _present(metadata.get("dataViewName"))
        or instance_id
    )
    snapshot_taken_at = (
        metadata.get("Generation Timestamp")
        or metadata.get("generation_timestamp")
        or metadata.get("generated_at")
        # The key real cja_auto_sdr exports actually carry (value like
        # "2026-05-20 10:56:29 PDT"; consumed as an opaque string, never
        # date-parsed). Found in real exports during release validation.
        or metadata.get("Generated Date & timestamp and timezone")
    )
    if isinstance(snapshot_taken_at, str):
        snapshot_taken_at = snapshot_taken_at.strip() or None
    else:
        snapshot_taken_at = None

    adapter_version = metadata.get("Tool Version") or metadata.get("tool_version") or "unknown"

    metrics = [
        _component_from_record(r, "metric", index=index) for index, r in enumerate(metrics_raw)
    ]
    dimensions = [
        _component_from_record(r, "dimension", index=index)
        for index, r in enumerate(dimensions_raw)
    ]
    derived_fields = _adapt_derived_fields(snapshot.get("derived_fields"))
    calculated_metrics = _adapt_calculated_metrics(snapshot.get("calculated_metrics"))
    segments = _adapt_segments(snapshot.get("segments"))

    return Implementation(
        platform="cja",
        instance_id=str(instance_id),
        instance_name=str(instance_name),
        snapshot_taken_at=snapshot_taken_at,
        snapshot_source=source,
        adapter_version=str(adapter_version),
        metrics=metrics,
        dimensions=dimensions,
        segments=segments,
        calculated_metrics=calculated_metrics,
        derived_fields=derived_fields,
        raw=snapshot,
        not_fetched=_not_fetched(snapshot),
    )


# ---------------------------------------------------------------------------
# Component mapping (metrics, dimensions)
# ---------------------------------------------------------------------------


def _component_from_record(
    record: object, component_type: str, *, index: int | None = None
) -> Component:
    context = _record_context(f"{component_type}s", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected {component_type} record to be an object, "
            f"got {type(record).__name__}"
        )

    component_id = record.get("id") or record.get("component_id") or record.get("metric_id")
    if not component_id:
        raise InvalidSnapshotError(
            f"{context}: {component_type} record is missing 'id' "
            "(required identifier key: 'id', 'component_id', or 'metric_id')"
        )

    name = _present(record.get("name")) or _present(record.get("title")) or component_id
    description = _normalize_description(record.get("description"))
    data_type = _present(record.get("dataType")) or _present(record.get("type"))
    polarity = _normalize_polarity(record.get("polarity"))

    handled = {
        "id",
        "name",
        "title",
        "description",
        "dataType",
        "type",
        "polarity",
        "tags",
        "owner",
        "created",
        "modified",
        "created_at",
        "modified_at",
    }
    platform_specific = {k: v for k, v in record.items() if k not in handled}

    return Component(
        id=str(component_id),
        name=str(name),
        description=description,
        component_type=component_type,  # type: ignore[arg-type]
        data_type=_optional_str(data_type),
        polarity=polarity,
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=cja_owner_text(record.get("owner")),
        tags=_parse_tag_list(record.get("tags")),
        platform_specific=platform_specific,
    )


# ---------------------------------------------------------------------------
# Derived fields
# ---------------------------------------------------------------------------


def _adapt_derived_fields(section: object) -> list[Component]:
    if section is None:
        return []
    fields = _section_records(section, "fields")
    return [_derived_field_from_record(r, index=index) for index, r in enumerate(fields)]


def _derived_field_from_record(record: dict[str, object], *, index: int | None = None) -> Component:
    context = _record_context("derived_fields", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected derived field record to be an object, got {type(record).__name__}"
        )
    component_id = record.get("component_id") or record.get("id")
    if not component_id:
        raise InvalidSnapshotError(
            f"{context}: derived field record is missing 'component_id' "
            "(required identifier key: 'component_id' or 'id')"
        )

    name = _present(record.get("component_name")) or _present(record.get("name")) or component_id
    description = _normalize_description(record.get("description"))
    handled = {
        "component_id",
        "component_name",
        "id",
        "name",
        "description",
        "tags",
        "owner",
        "created",
        "modified",
        "created_at",
        "modified_at",
    }
    platform_specific = {k: v for k, v in record.items() if k not in handled}
    if "component_references" in platform_specific:
        platform_specific["component_references"] = list(
            dict.fromkeys(_parse_ref_list(platform_specific["component_references"]))
        )

    return Component(
        id=str(component_id),
        name=str(name),
        description=description,
        component_type="derived_field",
        data_type=_optional_str(
            _present(record.get("output_type")) or _present(record.get("inferred_output_type"))
        ),
        polarity=None,
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=cja_owner_text(record.get("owner")),
        tags=_parse_tag_list(record.get("tags")),
        platform_specific=platform_specific,
    )


# ---------------------------------------------------------------------------
# Calculated metrics
# ---------------------------------------------------------------------------


def _adapt_calculated_metrics(section: object) -> list[CalculatedMetric]:
    if section is None:
        return []
    records = _section_records(section, "metrics")
    return [_calc_metric_from_record(r, index=index) for index, r in enumerate(records)]


def _calc_metric_from_record(
    record: dict[str, object], *, index: int | None = None
) -> CalculatedMetric:
    context = _record_context("calculated_metrics", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected calculated metric record to be an object, got {type(record).__name__}"
        )
    metric_id = record.get("metric_id") or record.get("id")
    if not metric_id:
        raise InvalidSnapshotError(
            f"{context}: calculated metric record is missing 'metric_id' "
            "(required identifier key: 'metric_id' or 'id')"
        )

    name = _present(record.get("metric_name")) or _present(record.get("name")) or metric_id
    description = _normalize_description(record.get("description"))
    formula = _parse_definition_json(
        record.get("definition_json"),
        label=f"calculated metric definition {metric_id!r}",
    )
    formula_text = (
        _text(record.get("formula_summary")) or _text(record.get("definition_summary")) or ""
    )
    reference_types = {
        "metric": _parse_ref_list(record.get("metric_references")),
        "segment": _parse_ref_list(record.get("segment_references")),
        # Only newer cja_auto_sdr versions list the dimensions of a formula.
        "dimension": _parse_ref_list(record.get("dimension_references")),
    }
    references = list(dict.fromkeys(ref for refs in reference_types.values() for ref in refs))
    complexity = _as_float(record.get("complexity_score"))

    attribution_model, allocation = _extract_attribution(formula)

    return CalculatedMetric(
        id=str(metric_id),
        name=str(name),
        description=description,
        formula=formula,
        formula_text=formula_text,
        attribution_model=attribution_model,
        allocation=allocation,
        complexity_score=complexity,
        references=references,
        reference_types=reference_types,
        tags=_parse_tag_list(record.get("tags")),
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=cja_owner_text(record.get("owner")),
    )


def _extract_attribution(formula: dict[str, object]) -> tuple[str | None, str | None]:
    """Extract attribution model and allocation from a parsed CJA formula.

    CJA stores the setting on each metric of the formula, as `allocation-model`.
    Two older shapes come first: a flat top level (`{attribution, allocation,
    func: 'divide', ...}`) and the same keys under a func dict.
    """
    if not isinstance(formula, dict):
        return None, None
    attribution_model = (
        _text(formula.get("attribution"))
        or _text(formula.get("attribution_model"))
        or _text(formula.get("model"))
    )
    allocation = _text(formula.get("allocation"))
    func = formula.get("func")
    if isinstance(func, dict):
        attribution_model = (
            attribution_model or _text(func.get("attribution")) or _text(func.get("model"))
        )
        allocation = allocation or _text(func.get("allocation"))
    if attribution_model or allocation:
        return attribution_model, allocation
    return allocation_models(formula)


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def _adapt_segments(section: object) -> list[Segment]:
    if section is None:
        return []
    records = _section_records(section, "segments")
    return [_segment_from_record(r, index=index) for index, r in enumerate(records)]


def _segment_from_record(record: dict[str, object], *, index: int | None = None) -> Segment:
    context = _record_context("segments", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected segment record to be an object, got {type(record).__name__}"
        )
    segment_id = record.get("segment_id") or record.get("id")
    if not segment_id:
        raise InvalidSnapshotError(
            f"{context}: segment record is missing 'segment_id' "
            "(required identifier key: 'segment_id' or 'id')"
        )

    name = _present(record.get("segment_name")) or _present(record.get("name")) or segment_id
    description = _normalize_description(record.get("description"))
    definition = _parse_definition_json(
        record.get("definition_json"),
        label=f"segment definition {segment_id!r}",
    )
    nesting_depth = _as_int(record.get("nesting_depth"))
    container_types = _extract_container_types(record.get("container_type"), definition)
    reference_types = {
        "dimension": _parse_ref_list(record.get("dimension_references")),
        "metric": _parse_ref_list(record.get("metric_references")),
        "segment": _parse_ref_list(record.get("other_segment_references")),
    }
    references = list(dict.fromkeys(ref for refs in reference_types.values() for ref in refs))

    return Segment(
        id=str(segment_id),
        name=str(name),
        description=description,
        definition=definition,
        nesting_depth=nesting_depth,
        container_types=container_types,
        references=references,
        reference_types=reference_types,
        tags=_parse_tag_list(record.get("tags")),
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=cja_owner_text(record.get("owner")),
    )


def _extract_container_types(
    declared_container: object, definition: dict[str, object]
) -> list[str]:
    """Collect distinct container 'context' values from a CJA segment definition.

    Falls back to the upstream-declared container_type if the definition shape
    doesn't expose nested containers (e.g. records-only output).
    """
    found: list[str] = []
    _walk_for_contexts(definition, found)
    declared = _text(declared_container)
    if not found and declared:
        found = [declared]
    seen: set[str] = set()
    ordered: list[str] = []
    for ctx in found:
        if ctx not in seen:
            seen.add(ctx)
            ordered.append(ctx)
    return ordered


def _walk_for_contexts(node: object, out: list[str]) -> None:
    if isinstance(node, dict):
        if node.get("func") == "container" and _text(node.get("context")):
            out.append(node["context"])
        for value in node.values():
            _walk_for_contexts(value, out)
    elif isinstance(node, list):
        for item in node:
            _walk_for_contexts(item, out)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# The newest cja_auto_sdr version this release was validated against.
# Advance from recorded release validation with that exact generator version
# and the historical compatibility corpus; snapshot declarations alone do not
# establish this marker. Undeclared versions stay unknown and do not warn.
# The compatibility policy warns about newer declared versions, never refuses.
TESTED_THROUGH_GENERATOR_VERSION = "3.18.0"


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


def _optional_str(value: object) -> str | None:
    """Coerce an optional scalar (data_type) to a string, or None.

    cja_auto_sdr's dataType/output_type fields are declared str|None in the
    internal model but the raw export can carry a truthy non-string scalar; a
    bare passthrough leaks that shape straight into the payload (fuzz-surfaced:
    $.components[*].data_type). Falsy input (including 0) stays None rather than
    becoming the string "0" — matching the pre-existing `str(x) if x else None`
    pattern this helper replaces."""
    return str(value) if value else None


def _optional_timestamp(value: object) -> str | None:
    """Keep created_at/modified_at only if they're already a non-empty string.

    A non-string timestamp (e.g. an epoch int) is treated as *missing*
    rather than coerced to a numeric string: `_compact` then drops the key,
    and the client renders the em-dash it already shows for a genuinely
    absent timestamp — which beats both a stringified epoch and the
    1970-date bug a raw int would cause downstream (fuzz-surfaced:
    $.components[*].modified_at)."""
    return value if isinstance(value, str) and value else None


def _parse_tag_list(value: object) -> list[str]:
    """cja_auto_sdr ships `tags` as a JSON-encoded list string (e.g. `'["a"]'`).

    The naive `list(record.get("tags") or [])` iterates that string as
    characters — producing fake tags like `'['`, `'"'`, `'c'` — so this
    helper handles both the stringified and native-list shapes. Ordinary JSON
    syntax failures fall back to `[]`; decoder resource failures are invalid
    snapshot input. Kept behavior-identical to sdr-grader's copy so the
    vendored adapters stay comparable."""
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


def _parse_ref_list(value: object) -> list[str]:
    """Reference lists arrive as native lists or (like tags) as JSON-encoded
    list strings; anything else contributes nothing. Behavior-identical to
    sdr-grader's copy."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return _reference_strings(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return []
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError(
                "reference list JSON contains duplicate object keys"
            ) from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError("reference list JSON exceeds decoder limits") from exc
        validate_decoded_structure(parsed, label="reference list")
        validate_unicode_scalars(parsed, label="reference list")
        if isinstance(parsed, list):
            return _reference_strings(parsed)
    return []


def _reference_strings(items: list[object]) -> list[str]:
    """Keep non-empty string IDs; null, objects, and numbers are not references."""
    return [item for item in items if isinstance(item, str) and item.strip()]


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


def _as_int(value: object) -> int:
    """The visualizer's variant of sdr-grader's `_safe_int`; see _as_float for
    the intentional raise-on-unconvertible delta. Falsy input keeps the old
    `value or 0` default."""
    if not value:
        return 0
    try:
        if not isinstance(value, (str, int, float)):
            raise TypeError
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidSnapshotError(f"expected an integer, got {type(value).__name__}") from exc


def _present(value: object) -> object:
    """Treat a non-finite float as missing; pandas writes NaN for empty cells."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _record_context(collection: str, index: int | None) -> str:
    """Return bounded structural context without including record values."""
    suffix = f"[{index}]" if index is not None else " record"
    return f"CJA {collection}{suffix}"


def _require_dict(snapshot: dict[str, object], key: str) -> dict[str, object]:
    value = snapshot.get(key)
    if not isinstance(value, dict):
        raise InvalidSnapshotError(
            f"snapshot is missing required object '{key}'"
            f"{' (got null)' if value is None else f' (got {type(value).__name__})'}"
        )
    return value


def _require_list(snapshot: dict[str, object], key: str) -> list[object]:
    value = snapshot.get(key)
    if not isinstance(value, list):
        raise InvalidSnapshotError(
            f"snapshot is missing required array '{key}'"
            f"{' (got null)' if value is None else f' (got {type(value).__name__})'}"
        )
    return value


def _section_records(section: object, records_key: str) -> list[dict[str, object]]:
    """Pull the records list out of a cja_auto_sdr section.

    cja_auto_sdr writes either { records_key: [...] } (records-only mode) or
    { "summary": {...}, records_key: [...] } (inventory mode). Bare arrays are
    also accepted for forward-compat.
    """
    if isinstance(section, list):
        return list(section)
    if isinstance(section, dict):
        records = section.get(records_key)
        if records is None:
            return []
        if not isinstance(records, list):
            raise InvalidSnapshotError(
                f"section '{records_key}' must be a list, got {type(records).__name__}"
            )
        return [] if _inventory_status(section, records_key) else records
    raise InvalidSnapshotError(f"section must be object or list, got {type(section).__name__}")


# Each optional inventory of an export, with the key of its records.
_INVENTORIES = {"derived_fields": "fields", "calculated_metrics": "metrics", "segments": "segments"}


def _inventory_status(section: object, records_key: str) -> str | None:
    """Return the status that cja_auto_sdr writes in place of records, or None.

    An inventory that failed, or that is empty in some exports, holds one row such
    as ``{"Status": "Segments inventory unavailable", "Data View ID": ..., "Note": ...}``.
    """
    records = section.get(records_key) if isinstance(section, dict) else None
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return None
    if set(records[0]) != {"Status", "Data View ID", "Note"}:
        return None
    return str(records[0]["Status"])


def _not_fetched(snapshot: dict[str, object]) -> tuple[str, ...]:
    """Name the kinds of component that cja_auto_sdr tried to fetch and could not.

    Their lists are empty, but that says nothing about the data view. The coverage
    section gives the state of each kind; an inventory also has its status row.
    """
    coverage = snapshot.get("coverage")
    rows = coverage.get("families") if isinstance(coverage, dict) else None
    failed = {
        str(row.get("family"))
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, dict) and row.get("state") == "failed"
    }
    for name, records_key in _INVENTORIES.items():
        if (_inventory_status(snapshot.get(name), records_key) or "").endswith("unavailable"):
            failed.add(name)
        elif name in failed and _section_records(snapshot.get(name) or {}, records_key):
            failed.remove(name)
    failed -= {name for name in ("metrics", "dimensions") if snapshot.get(name)}
    return tuple(name for name in ("metrics", "dimensions", *_INVENTORIES) if name in failed)


def _parse_definition_json(value: object, *, label: str = "definition") -> dict[str, object]:
    """cja_auto_sdr ships definitions as JSON-encoded strings; tolerate dicts too."""
    if value is None or value == "":
        return {}
    if isinstance(value, dict):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return {}
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError(f"{label} JSON contains duplicate object keys") from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError(f"{label} JSON exceeds decoder limits") from exc
    else:
        return {}
    # Limit every value before the shape fallback and before the unbounded
    # surrogate walk of decoded text, as tags and refs do.
    validate_definition_structure(parsed, label=label)
    if isinstance(value, str):
        validate_unicode_scalars(parsed, label=label)
    return parsed if isinstance(parsed, dict) else {}


def _text(value: object) -> str | None:
    """Return a non-empty string; other JSON values are absent, never a repr."""
    return value if isinstance(value, str) and value else None


def _normalize_description(value: object) -> str | None:
    """cja_auto_sdr writes '-' for missing descriptions; treat that as None."""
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
