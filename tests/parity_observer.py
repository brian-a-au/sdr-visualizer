"""What sdr-visualizer sees in a snapshot, in the shape that sdr-grader also reports.

`scripts/check_adapter_parity.py` loads this file from one commit and its
sibling from a commit of sdr-grader, so keep the two results comparable.
"""

from __future__ import annotations

import copy
from typing import Any

from sdr_visualizer.adapters import aa, cja
from sdr_visualizer.analysis.references import build_reference_graph
from sdr_visualizer.core.exceptions import InvalidSnapshotError

TOOL = "sdr-visualizer"
_ADAPTERS = {"aa": aa, "cja": cja}
_SHARED = ("name", "description", "owner", "created_at", "modified_at")
_COMPONENT = (*_SHARED, "component_type", "data_type", "polarity", "tags")
FIELDS = {
    "metrics": _COMPONENT,
    "dimensions": _COMPONENT,
    "derived_fields": _COMPONENT,
    "segments": (*_SHARED, "container_types", "nesting_depth"),
    "calculated_metrics": (*_SHARED, "attribution_model", "allocation", "complexity_score"),
}


def observe(snapshot: dict[str, Any], platform: str) -> dict[str, Any]:
    """Return whether the snapshot is accepted, its links and its main fields.

    A link goes from a segment or calculated metric to a component that is in
    the snapshot. Any error other than InvalidSnapshotError is a defect and is
    left to fail.
    """
    try:
        impl = _ADAPTERS[platform].adapt(copy.deepcopy(snapshot), source="parity")
    except InvalidSnapshotError:
        return {"accepted": False, "links": {}, "fields": {}}
    fields: dict[str, Any] = {
        kind: {
            record.id: {name: getattr(record, name) for name in names}
            for record in getattr(impl, kind)
        }
        for kind, names in FIELDS.items()
    }
    # Only this tool keeps the second row of a derived field (docs/ADAPTER_GUIDE.md).
    for kind in ("metrics", "dimensions"):
        for record_id in fields["derived_fields"]:
            fields[kind].pop(record_id, None)
    fields["snapshot"] = {
        "snapshot": {
            "id": impl.instance_id,
            "name": impl.instance_name,
            "taken_at": impl.snapshot_taken_at,
            "exporter_version": impl.adapter_version,
            "records": {
                kind: len(getattr(impl, kind))
                for kind in ("derived_fields", "segments", "calculated_metrics")
            },
        }
    }
    return {"accepted": True, "links": _links(impl), "fields": fields}


def _links(impl: Any) -> dict[str, list[str]]:
    sources = {record.id for record in (*impl.segments, *impl.calculated_metrics)}
    links: dict[str, set[str]] = {}
    for edge in build_reference_graph(impl)["edges"]:
        if edge["source"] in sources:
            links.setdefault(edge["source"], set()).add(edge["target"])
    return {source: sorted(targets) for source, targets in sorted(links.items())}
