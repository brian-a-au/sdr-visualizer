"""Build the stable JSON payload embedded in the HTML output.

The principle: do work in Python (where seconds are fine), not in JS (where
we have a millisecond budget). The payload is denormalized — pre-computed
reference counts, pre-flattened segment / formula trees. The client builds
its own search index at load from the embedded catalog entries.

The shape is documented as the consumer-facing contract; external tooling
that reads the embedded payload (or the `--json PATH` output) can rely on
it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import chain
from typing import NotRequired, TypedDict

from sdr_visualizer import __version__ as VISUALIZER_VERSION
from sdr_visualizer.analysis.diff import Changes
from sdr_visualizer.analysis.formula_tree import parse_formula_tree
from sdr_visualizer.analysis.references import (
    ResolveReference,
    build_reference_graph,
    reference_index,
)
from sdr_visualizer.analysis.segment_tree import parse_segment_tree
from sdr_visualizer.analysis.trend import Trend
from sdr_visualizer.core.models import (
    CalculatedMetric,
    Component,
    Implementation,
    Segment,
)
from sdr_visualizer.core.terminal import say
from sdr_visualizer.core.workspace_usage import component_inventory, shared_component_ids


class Payload(TypedDict):
    """The top level of docs/payload-schema.json."""

    meta: dict[str, object]
    components: list[dict[str, object]]
    segments: list[dict[str, object]]
    calculated_metrics: list[dict[str, object]]
    graph: dict[str, object]
    segment_trees: dict[str, dict[str, object]]
    formula_trees: dict[str, dict[str, object]]
    workspace_usage: NotRequired[dict[str, object]]
    changes: NotRequired[Changes]
    trend: NotRequired[Trend]


def build_payload(impl: Implementation) -> Payload:
    """Return the full embedded payload dict."""
    index = reference_index(impl)
    graph = build_reference_graph(impl, index=index)
    in_degree = graph["in_degree"]
    out_degree = graph["out_degree"]

    components: list[dict[str, object]] = []
    for c in impl.metrics:
        components.append(_component_node(c, "metric", in_degree, out_degree))
    for c in impl.dimensions:
        components.append(_component_node(c, "dimension", in_degree, out_degree))
    for c in impl.derived_fields:
        node = _component_node(c, "derived_field", in_degree, out_degree)
        kind = _derived_kind(c.platform_specific)
        if kind:
            node["derived_kind"] = kind
        components.append(node)

    segments = [_segment_node(s, in_degree, out_degree) for s in impl.segments]
    calc_metrics = [_calc_metric_node(c, in_degree, out_degree) for c in impl.calculated_metrics]

    segment_trees = {s.id: parse_segment_tree(s) for s in impl.segments}
    formula_trees = {c.id: parse_formula_tree(c) for c in impl.calculated_metrics}

    for tree in chain(segment_trees.values(), formula_trees.values()):
        _resolve_tree_links(tree, index.resolve)

    # A derived field shares its ID with its metric or dimension row by design.
    _, conflicts = shared_component_ids((c["type"], c["id"]) for c in component_inventory(impl))
    duplicates = sorted(identity for identity, _ in conflicts)
    if duplicates:
        shown = ", ".join(duplicates[:5])
        more = f" (+{len(duplicates) - 5} more)" if len(duplicates) > 5 else ""
        say(
            f"sdr-visualizer: warning: duplicate component ids in snapshot: {shown}{more}; "
            "anatomy trees for duplicated ids are last-writer-wins",
        )

    payload: Payload = {
        "meta": {
            "instance_id": impl.instance_id,
            "instance_name": impl.instance_name,
            "platform": impl.platform,
            "snapshot_taken_at": impl.snapshot_taken_at,
            "snapshot_source": impl.snapshot_source,
            "adapter_version": impl.adapter_version,
            "visualizer_version": VISUALIZER_VERSION,
            "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "component_count": len(components) + len(segments) + len(calc_metrics),
            **({"not_fetched": list(impl.not_fetched)} if impl.not_fetched else {}),
        },
        "components": components,
        "segments": segments,
        "calculated_metrics": calc_metrics,
        # Edges and unresolved diagnostics ship; nodes and degrees derive from the
        # catalog entries (which carry id/type/name/in_degree/out_degree).
        "graph": {
            "edges": graph["edges"],
            **({"unresolved": graph["unresolved"]} if graph["unresolved"] else {}),
        },
        "segment_trees": segment_trees,
        "formula_trees": formula_trees,
    }
    if "workspace_usage" in impl.supplementary_data:
        from sdr_visualizer.render.workspace_usage import project_usage

        payload["workspace_usage"] = project_usage(impl, payload["meta"]["generated_at"])
    return payload


def _epoch_ms(value: object) -> int | None:
    """Parse ISO 8601 (incl. trailing Z) or 'YYYY-MM-DD HH:MM:SS' to epoch ms.

    Precomputed server-side so the client never constructs Date objects in
    sort comparators or filter passes. Naive timestamps are assumed UTC.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def _compact(node: dict[str, object]) -> dict[str, object]:
    """Drop null / empty-collection / empty-string fields before embedding.

    The client JS guards every optional read (`entry.tags || []` etc.), so
    omitting the keys is safe and saves ~15 bytes per omitted field. Numeric
    zeros (in_degree, complexity_score) are deliberately kept.
    """
    # ``v == 0`` keeps False too, as the payload always has.
    return {k: v for k, v in node.items() if v or v == 0}


def _component_node(
    c: Component,
    type_: str,
    in_degree: dict[str, int],
    out_degree: dict[str, int],
) -> dict[str, object]:
    return _compact(
        {
            "id": c.id,
            "type": type_,
            "name": c.name,
            "description": c.description,
            "data_type": c.data_type,
            "polarity": c.polarity,
            "tags": c.tags,
            "owner": c.owner,
            "created_at": c.created_at,
            "modified_at": c.modified_at,
            "modified_ts": _epoch_ms(c.modified_at),
            "in_degree": in_degree.get(c.id, 0),
            "out_degree": out_degree.get(c.id, 0),
        }
    )


def _derived_kind(platform_specific: dict[str, object] | None) -> str | None:
    """A CJA derived field surfaces in the data view as a dimension or a
    metric, and real cja_auto_sdr records declare which via component_type
    ("Dimension" | "Metric"). Normalize the declared value; anything else
    (legacy "derived_field", absent) yields no kind — declared only,
    never inferred."""
    declared = str((platform_specific or {}).get("component_type") or "").strip().lower()
    return declared if declared in ("dimension", "metric") else None


def _segment_node(
    s: Segment, in_degree: dict[str, int], out_degree: dict[str, int]
) -> dict[str, object]:
    return _compact(
        {
            "id": s.id,
            "type": "segment",
            "name": s.name,
            "description": s.description,
            "nesting_depth": s.nesting_depth,
            "container_types": s.container_types,
            "references": s.references,
            "tags": s.tags,
            "owner": s.owner,
            "created_at": s.created_at,
            "modified_at": s.modified_at,
            "modified_ts": _epoch_ms(s.modified_at),
            "in_degree": in_degree.get(s.id, 0),
            "out_degree": out_degree.get(s.id, 0),
        }
    )


def _calc_metric_node(
    c: CalculatedMetric, in_degree: dict[str, int], out_degree: dict[str, int]
) -> dict[str, object]:
    return _compact(
        {
            "id": c.id,
            "type": "calculated_metric",
            "name": c.name,
            "description": c.description,
            "formula_text": c.formula_text,
            "attribution_model": c.attribution_model,
            "allocation": c.allocation,
            "complexity_score": c.complexity_score,
            "references": c.references,
            "tags": c.tags,
            "owner": c.owner,
            "created_at": c.created_at,
            "modified_at": c.modified_at,
            "modified_ts": _epoch_ms(c.modified_at),
            "in_degree": in_degree.get(c.id, 0),
            "out_degree": out_degree.get(c.id, 0),
        }
    )


def _resolve_tree_links(node: dict[str, object], resolve: ResolveReference) -> None:
    """Keep original anatomy IDs; add the same inventory destination as the graph."""
    kind = node.get("kind")
    ref: object = None
    scope = node.get("reference_type")
    if kind == "metric_ref":
        ref = node.get("metric_id")
        scope = scope or "metric"
    elif kind in ("segment_ref", "segment_scope"):
        ref, scope = node.get("segment_id"), "segment"
    elif kind == "criterion":
        ref = node.get("target_id")
    if isinstance(ref, str) and ref:
        target, reason = resolve(ref, scope if isinstance(scope, str) else None)
        node["resolved_id"] = target
        if reason:
            node["resolution_reason"] = reason
    for key in ("child",):
        child = node.get(key)
        if isinstance(child, dict):
            _resolve_tree_links(child, resolve)
    for key in ("args", "children", "filters"):
        children = node.get(key)
        for child in children if isinstance(children, list) else ():
            _resolve_tree_links(child, resolve)
