"""Snapshot-local reference graph with exact-first, type-scoped resolution."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import NamedTuple, TypedDict

from sdr_visualizer.core.models import CalculatedMetric, Implementation, Segment


def _short_id(component_id: str) -> str:
    """Match cja_auto_sdr's extract_short_name: slash takes priority over dot."""
    return (
        component_id.rsplit("/", 1)[-1] if "/" in component_id else component_id.rsplit(".", 1)[-1]
    )


ResolveReference = Callable[[str, str | None], tuple[str | None, str | None]]


class ReferenceIndex(NamedTuple):
    nodes: list[dict[str, str]]
    resolve: ResolveReference


class ReferenceGraph(TypedDict):
    nodes: list[dict[str, str]]
    edges: list[dict[str, str]]
    in_degree: dict[str, int]
    out_degree: dict[str, int]
    unresolved: list[dict[str, str | None]]


def reference_index(impl: Implementation) -> ReferenceIndex:
    """Build one snapshot-local resolver shared by graph and anatomy links."""
    nodes: list[dict[str, str]] = []
    seen: set[str] = set()
    typed: dict[str, set[str]] = {
        "metric": set(),
        "dimension": set(),
        "derived_field": set(),
        "segment": set(),
    }
    legacy_derived: set[str] = set()

    def add_node(component_id: str, type_: str, label: str, reference_type: str) -> None:
        typed[reference_type].add(component_id)
        if component_id not in seen:
            seen.add(component_id)
            nodes.append({"id": component_id, "type": type_, "label": label})

    for m in impl.metrics:
        add_node(m.id, "metric", m.name, "metric")
    for d in impl.dimensions:
        add_node(d.id, "dimension", d.name, "dimension")
    for df in impl.derived_fields:
        declared = str(df.platform_specific.get("component_type") or "").strip().lower()
        scope = declared if declared in ("metric", "dimension") else "derived_field"
        add_node(df.id, "derived_field", df.name, scope)
        if scope == "derived_field":
            legacy_derived.add(df.id)
    for s in impl.segments:
        add_node(s.id, "segment", s.name, "segment")
    for cm in impl.calculated_metrics:
        add_node(cm.id, "calculated_metric", cm.name, "metric")

    # The browser addresses nodes by ID alone. A new alias must not point at
    # an ID shared by incompatible kinds; derived echoes may share one kind.
    metrics, dimensions, segments = typed["metric"], typed["dimension"], typed["segment"]
    ambiguous_ids = (metrics & dimensions) | (metrics & segments) | (dimensions & segments)
    # Legacy inventories omit functional kind. Preserve exact links,
    # but do not make their shortened IDs eligible for typed matching.
    exact: dict[str | None, set[str]] = {
        "derived_field": typed["derived_field"],
        "segment": segments,
        None: seen,
        "metric": metrics | legacy_derived,
        "dimension": dimensions | legacy_derived,
    }
    aliases: dict[str, list[tuple[str, str]]] | None = None

    def resolve(ref: str, scope: str | None = None) -> tuple[str | None, str | None]:
        nonlocal aliases
        if ref in exact.get(scope, ()):
            return ref, None
        if aliases is None:
            aliases = _aliases(impl, typed)
        targets = {id_ for kind, id_ in aliases.get(ref, ()) if scope is None or kind == scope}
        if len(targets) != 1 or targets & ambiguous_ids:
            return None, "ambiguous" if targets else "missing"
        return next(iter(targets)), None

    return ReferenceIndex(nodes, resolve)


def _aliases(impl: Implementation, typed: dict[str, set[str]]) -> dict[str, list[tuple[str, str]]]:
    """Map every other spelling of an inventory ID to its ``(kind, id)`` pairs."""
    aliases: dict[str, list[tuple[str, str]]] = defaultdict(list)
    if impl.platform != "cja":
        for metric in impl.calculated_metrics:
            # A formula of AA names a nested calculated metric with or without
            # `metrics/`, and aa_auto_sdr keeps the ID as the formula has it.
            bare = metric.id.removeprefix("metrics/")
            other = bare if bare != metric.id else f"metrics/{metric.id}"
            aliases[other].append(("metric", metric.id))
        return aliases
    for kind, ids in typed.items():
        for id_ in ids:
            aliases[_short_id(id_)].append((kind, id_))
            if kind == "dimension" or (
                kind == "derived_field" and id_.startswith(("variables/", "dimensions/"))
            ):
                prefix, separator, suffix = id_.partition("/")
                if separator and prefix in ("variables", "dimensions"):
                    alternate = "dimensions" if prefix == "variables" else "variables"
                    aliases[f"{alternate}/{suffix}"].append((kind, id_))
    return aliases


def build_reference_graph(
    impl: Implementation, *, index: ReferenceIndex | None = None
) -> ReferenceGraph:
    """Exact-first typed edges; only established, unambiguous inventory aliases."""
    nodes, resolve = index if index is not None else reference_index(impl)
    edges: list[dict[str, str]] = []
    unresolved: list[dict[str, str | None]] = []
    edge_keys: set[tuple[str, str]] = set()
    ref_keys: set[tuple[str, str, str | None]] = set()
    in_degree = dict.fromkeys((node["id"] for node in nodes), 0)
    out_degree = in_degree.copy()

    def add_reference(source: str, ref: str, scope: str | None = None) -> None:
        key = (source, ref, scope)
        if key in ref_keys:
            return
        ref_keys.add(key)
        target, reason = resolve(ref, scope)
        if target is None:
            diagnostic: dict[str, str | None] = {
                "source": source,
                "reference": ref,
                "reason": reason,
            }
            if scope:
                diagnostic["reference_type"] = scope
            unresolved.append(diagnostic)
            return
        if (source, target) not in edge_keys:
            edge_keys.add((source, target))
            edges.append({"source": source, "target": target, "kind": "references"})
            out_degree[source] += 1
            in_degree[target] += 1

    components: list[Segment | CalculatedMetric] = [*impl.segments, *impl.calculated_metrics]
    for component in components:
        typed_refs: set[str] = set()
        for scope, refs in component.reference_types.items():
            for ref in refs:
                add_reference(component.id, ref, scope)
                typed_refs.add(ref)
        for ref in component.references:
            if ref not in typed_refs:
                add_reference(component.id, ref)
    for df in impl.derived_fields:
        references = df.platform_specific.get("component_references", [])
        if isinstance(references, list):
            for ref in references:
                if isinstance(ref, str):
                    add_reference(df.id, ref)

    return {
        "nodes": nodes,
        "edges": edges,
        "in_degree": in_degree,
        "out_degree": out_degree,
        "unresolved": unresolved,
    }
