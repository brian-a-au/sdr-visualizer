"""Snapshot-to-snapshot diff (0.4.0 comparative view).

Compares two normalized Implementations and returns the payload-shaped
`changes` section that lands under `payload["changes"]`. Works only on the
normalized model and touches no vendored file. One rule is for CJA only.

Rules (see .superpowers/specs/2026-07-11-0.4.0-comparative-view.md):
  - identity is the component id: added / removed / modified by id
  - a type change on the same id reports as removed + added
  - cja_auto_sdr writes a derived field twice with one id: as a metric or
    dimension row, and in the optional derived-field inventory. The two entries
    are one component. An inventory present in only one snapshot is not a
    change, and an edit made to both entries is reported once
  - scalar fields diff as {field, old, new}
  - list fields diff as set membership: {field, added, removed}
  - volatile / derived fields are never compared: modified_at, created_at,
    in/out degree, platform_specific, complexity_score, raw definitions
  - cja_auto_sdr makes the formula text of a metric and the nesting depth of a
    segment from the definition, and its versions do that differently. So these
    two are not compared for CJA when both snapshots have the same definition.
    For AA we make them here, and the AA text also has the outer filters, which
    the formula of the AA model leaves out
  - duplicate ids within one snapshot are last-writer-wins, matching the
    payload builder's rule
  - output lists sort by (type, id) so reports are deterministic
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TypedDict

from sdr_visualizer.core.models import CalculatedMetric, Component, Implementation, Segment

Entity = Component | Segment | CalculatedMetric


class Entry(TypedDict):
    id: str
    type: str
    name: str


class ModifiedEntry(Entry):
    fields: list[dict[str, object]]


class Changes(TypedDict):
    baseline: dict[str, str | None]
    added: list[Entry]
    removed: list[Entry]
    modified: list[ModifiedEntry]


_SCALAR_FIELDS = {
    "component": ("name", "description", "data_type", "polarity", "owner"),
    "segment": ("name", "description", "nesting_depth", "owner"),
    "calculated_metric": (
        "name",
        "description",
        "formula_text",
        "attribution_model",
        "allocation",
        "owner",
    ),
}
_LIST_FIELDS = {
    "component": ("tags",),
    "segment": ("references", "container_types", "tags"),
    "calculated_metric": ("references", "tags"),
}
_MADE_FROM_DEFINITION = {"formula_text", "nesting_depth"}
_KIND_BY_TYPE = {
    "metric": "component",
    "dimension": "component",
    "derived_field": "component",
    "segment": "segment",
    "calculated_metric": "calculated_metric",
}


def diff_implementations(old: Implementation, new: Implementation) -> Changes:
    """Return the payload `changes` section for old -> new."""
    old_index = _index(old)
    new_index = _index(new)

    added: list[Entry] = []
    removed: list[Entry] = []
    modified: list[ModifiedEntry] = []
    both_cja = old.platform == new.platform == "cja"

    for cid, entry in new_index.items():
        if cid not in old_index:
            added.append(_summary(cid, *_primary(entry)))
    for cid, entry in old_index.items():
        if cid not in new_index:
            removed.append(_summary(cid, *_primary(entry)))
    for cid in old_index.keys() & new_index.keys():
        old_entry, new_entry = old_index[cid], new_index[cid]
        slots = [slot for slot in ("derived", "row") if slot in old_entry and slot in new_entry]
        if not slots:
            removed.append(_summary(cid, *_primary(old_entry)))
            added.append(_summary(cid, *_primary(new_entry)))
            continue
        reported: list[list[dict[str, object]]] = []
        for slot in slots:
            old_type, old_entity = old_entry[slot]
            new_type, new_entity = new_entry[slot]
            if old_type != new_type:
                removed.append(_summary(cid, old_type, old_entity))
                added.append(_summary(cid, new_type, new_entity))
                continue
            fields = _diff_fields(old_entity, new_entity, _KIND_BY_TYPE[new_type])
            if both_cja:
                fields = [
                    field
                    for field in fields
                    if field["field"] not in _MADE_FROM_DEFINITION
                    or not _same_definition(old_entity, new_entity)
                ]
            # A rename changes both entries of a derived field. Report it once.
            if fields and fields not in reported:
                reported.append(fields)
                modified.append({**_summary(cid, new_type, new_entity), "fields": fields})

    return {
        "baseline": {
            "source": old.snapshot_source,
            "taken_at": old.snapshot_taken_at,
            "instance_id": old.instance_id,
        },
        "added": sorted(added, key=_order),
        "removed": sorted(removed, key=_order),
        "modified": sorted(modified, key=_order),
    }


def _order(entry: Entry) -> tuple[str, str]:
    return (entry["type"], entry["id"])


def _index(impl: Implementation) -> dict[str, dict[str, tuple[str, Entity]]]:
    """id -> its entries: ``row``, ``derived``, or both. Later entries win."""
    index: dict[str, dict[str, tuple[str, Entity]]] = {}
    rows: tuple[tuple[str, Sequence[Entity]], ...] = (
        ("metric", impl.metrics),
        ("dimension", impl.dimensions),
    )
    for kind, entities in rows:
        for entity in entities:
            index[entity.id] = {"row": (kind, entity)}
    for field in impl.derived_fields:
        index.setdefault(field.id, {})["derived"] = ("derived_field", field)
    for segment in impl.segments:
        index[segment.id] = {"row": ("segment", segment)}
    for metric in impl.calculated_metrics:
        index[metric.id] = {"row": ("calculated_metric", metric)}
    return index


def _primary(entry: dict[str, tuple[str, Entity]]) -> tuple[str, Entity]:
    """The one entry that stands for the component when it is added or removed."""
    return entry.get("derived") or entry["row"]


def _summary(cid: str, ctype: str, entity: Entity) -> Entry:
    return {"id": cid, "type": ctype, "name": entity.name}


def _definition(entity: Entity) -> dict[str, object]:
    if isinstance(entity, CalculatedMetric):
        return entity.formula
    return entity.definition if isinstance(entity, Segment) else {}


def _same_definition(old: Entity, new: Entity) -> bool:
    """Whether both entries have a definition, and it is the same one."""
    definitions = _definition(old), _definition(new)
    if not definitions[0] or definitions[0] != definitions[1]:
        return False
    # Python takes 1 and true for the same value, and JSON does not. The text is only
    # compared, so an infinite number in it does no harm.
    before, after = (json.dumps(d, sort_keys=True, allow_nan=True) for d in definitions)
    return before == after


def _diff_fields(old: Entity, new: Entity, kind: str) -> list[dict[str, object]]:
    fields: list[dict[str, object]] = []
    for name in _SCALAR_FIELDS[kind]:
        old_value = getattr(old, name)
        new_value = getattr(new, name)
        if old_value != new_value:
            fields.append({"field": name, "old": old_value, "new": new_value})
    for name in _LIST_FIELDS[kind]:
        old_set = set(getattr(old, name) or [])
        new_set = set(getattr(new, name) or [])
        if old_set != new_set:
            fields.append(
                {
                    "field": name,
                    "added": sorted(new_set - old_set),
                    "removed": sorted(old_set - new_set),
                }
            )
    # An empty mapping is legacy/unavailable metadata; an all-empty scope
    # mapping is available and can record removal of the last reference.
    if isinstance(old, Component) or isinstance(new, Component):
        return fields
    if old.reference_types and new.reference_types:
        for scope in sorted(old.reference_types.keys() | new.reference_types.keys()):
            old_set = set(old.reference_types.get(scope, []))
            new_set = set(new.reference_types.get(scope, []))
            if old_set != new_set:
                fields.append(
                    {
                        "field": f"reference_types.{scope}",
                        "added": sorted(new_set - old_set),
                        "removed": sorted(old_set - new_set),
                    }
                )
    return fields
