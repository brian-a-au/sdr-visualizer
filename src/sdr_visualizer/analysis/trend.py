"""Trend section builder (0.5.0 trend mode).

Turns an ordered list of normalized Implementations (oldest to newest) into
the payload `trend` section: one aggregate row per snapshot and one pairwise
change interval per adjacent pair, reusing the 0.4.0 diff engine. Pure over
the normalized model — no file IO, no platform logic (the CLI handles both).

Aggregates are descriptive facts the catalog already exposes as filters
(counts, orphans by in-degree, missing descriptions, reference edges); no
judgment is attached to any of them.
"""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from sdr_visualizer.analysis.diff import diff_implementations
from sdr_visualizer.analysis.references import build_reference_graph
from sdr_visualizer.core.models import CalculatedMetric, Component, Implementation, Segment


class TrendSnapshot(TypedDict):
    source: str
    taken_at: str | None
    aggregates: dict[str, int]


class Trend(TypedDict):
    snapshots: list[TrendSnapshot]
    intervals: list[dict[str, object]]
    capped: bool


def compute_aggregates(impl: Implementation) -> dict[str, int]:
    """One row of descriptive counts for a single snapshot."""
    graph = build_reference_graph(impl)
    in_degree = graph["in_degree"]
    entries: list[Component | Segment | CalculatedMetric] = [
        *impl.metrics,
        *impl.dimensions,
        *impl.derived_fields,
        *impl.segments,
        *impl.calculated_metrics,
    ]
    return {
        "total": len(entries),
        "metrics": len(impl.metrics),
        "dimensions": len(impl.dimensions),
        "derived_fields": len(impl.derived_fields),
        "segments": len(impl.segments),
        "calculated_metrics": len(impl.calculated_metrics),
        "orphans": sum(1 for e in entries if in_degree.get(e.id, 0) == 0),
        "no_description": sum(1 for e in entries if not e.description),
        "edges": len(graph["edges"]),
    }


def _interval(prev: Implementation, curr: Implementation) -> dict[str, object]:
    diff = diff_implementations(prev, curr)
    return {
        "from": prev.snapshot_taken_at or prev.snapshot_source,
        "to": curr.snapshot_taken_at or curr.snapshot_source,
        "from_source": Path(prev.snapshot_source).name,
        "to_source": Path(curr.snapshot_source).name,
        "added": [e["id"] for e in diff["added"]],
        "removed": [e["id"] for e in diff["removed"]],
        "modified": [e["id"] for e in diff["modified"]],
    }


class TrendBuilder:
    """Build the `trend` section from snapshots that arrive newest first.

    An interval needs two neighbors only, so the builder keeps one snapshot. The
    caller can drop the others, and a long series needs little memory.
    """

    def __init__(self) -> None:
        self._newer: Implementation | None = None
        self._snapshots: list[TrendSnapshot] = []
        self._intervals: list[dict[str, object]] = []

    def add_older(self, impl: Implementation) -> None:
        if self._newer is not None:
            self._intervals.append(_interval(impl, self._newer))
        self._snapshots.append(
            {
                "source": impl.snapshot_source,
                "taken_at": impl.snapshot_taken_at,
                "aggregates": compute_aggregates(impl),
            }
        )
        self._newer = impl

    def build(self, *, capped: bool, count: int | None = None) -> Trend:
        """Return the section, oldest first, for the ``count`` newest snapshots."""
        snapshots = self._snapshots[:count]
        intervals = self._intervals[: max(0, len(snapshots) - 1)]
        return {"snapshots": snapshots[::-1], "intervals": intervals[::-1], "capped": capped}


def build_trend(impls: list[Implementation], *, capped: bool) -> Trend:
    """Return the payload `trend` section for an ordered snapshot series."""
    builder = TrendBuilder()
    for impl in reversed(impls):
        builder.add_older(impl)
    return builder.build(capped=capped)
