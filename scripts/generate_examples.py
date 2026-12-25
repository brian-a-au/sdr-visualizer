"""Regenerate the tracked example reports.

Reads the bundled synthetic fixtures and writes the CJA and AA catalogs, the
CJA lineage report, and a Changes and a Trend report. The last two show an
invented history: ``example_history`` edits copies of the messy CJA fixture, and
no snapshot of it is stored. Run via:

    uv run python scripts/generate_examples.py
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from sdr_visualizer.adapters.cja_lineage import adapt
from sdr_visualizer.analysis.diff import diff_implementations
from sdr_visualizer.analysis.trend import build_trend
from sdr_visualizer.core.models import Implementation
from sdr_visualizer.core.visualizer import build_implementation
from sdr_visualizer.render.lineage_renderer import render as render_lineage
from sdr_visualizer.render.renderer import build_payload_with_options, render_payload

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures"
OUT = REPO / "examples"
EXAMPLE_GENERATED_AT = "2026-04-25T09:14:00Z"

Snapshot = dict[str, Any]

# The history has its own data view, so nobody takes it for a later state of
# the CJA catalog example.
HISTORY_DATES = ("2025-12-25", "2026-01-25", "2026-02-25", "2026-03-25", "2026-04-25")
DIMENSION_NAMES = (
    ("Page name", "Name of the page, set on every page view."),
    ("Site section", "First level of the site navigation."),
    ("Campaign ID", "Tracking code of the marketing campaign that started the session."),
    ("Marketing channel", "Channel that brought the person to the site."),
    ("Product category", "Main category of the product on the page."),
    ("Product name", "Name of the product on the page."),
    ("Login status", "Shows if the person was logged in."),
    ("Customer type", "New or returning customer, based on earlier orders."),
    ("Search term", "Text that the person typed in the site search."),
    ("Payment method", "Method that the person chose at checkout."),
    ("Form name", "Name of the form that the person opened."),
    ("Video title", "Title of the video that the person started."),
)


def _records(snapshot: Snapshot, kind: str) -> tuple[list[dict[str, Any]], str, str]:
    """Return the records of one kind, with the key of their ID and their name."""
    if kind == "segments":
        return snapshot["segments"]["segments"], "segment_id", "segment_name"
    if kind == "calculated_metrics":
        return snapshot["calculated_metrics"]["metrics"], "metric_id", "metric_name"
    return snapshot[kind], "id", "name"


def _find(snapshot: Snapshot, kind: str, component_id: str) -> dict[str, Any]:
    records, id_key, _ = _records(snapshot, kind)
    return next(record for record in records if record[id_key] == component_id)


def _edit(snapshot: Snapshot, kind: str, component_id: str, **fields: Any) -> None:
    record = _find(snapshot, kind, component_id)
    name = fields.pop("name", None)
    if name is not None:
        record[_records(snapshot, kind)[2]] = name
        if "title" in record:
            record["title"] = name
    record.update(fields, modified=snapshot["metadata"]["Generation Timestamp"][:10] + "T00:00:00Z")


def _add(
    snapshot: Snapshot, kind: str, component_id: str, *, like: str, name: str, **fields: Any
) -> None:
    records, id_key, _ = _records(snapshot, kind)
    record = copy.deepcopy(_find(snapshot, kind, like))
    record[id_key] = component_id
    record["created"] = snapshot["metadata"]["Generation Timestamp"][:10] + "T00:00:00Z"
    records.append(record)
    _edit(snapshot, kind, component_id, name=name, **fields)


def _remove(snapshot: Snapshot, kind: str, component_ids: set[str]) -> None:
    records, id_key, _ = _records(snapshot, kind)
    records[:] = [record for record in records if record[id_key] not in component_ids]


def _ratio(top: tuple[str, str], bottom: tuple[str, str]) -> dict[str, Any]:
    """Return the formula fields of a calculated metric that divides two metrics."""
    columns = [{"func": "metric", "name": component_id} for component_id, _ in (top, bottom)]
    return {
        "metric_references": [top[0], bottom[0]],
        "formula_summary": f"{top[1]} / {bottom[1]}",
        "definition_json": json.dumps({"func": "divide", "col1": columns[0], "col2": columns[1]}),
    }


def _equals(dimension_id: str, value: str) -> dict[str, Any]:
    """Return the logic fields of a segment with one condition."""
    condition = {"func": "streq", "val": {"func": "attr", "name": dimension_id}, "str": value}
    return {
        "dimension_references": [dimension_id],
        "definition_json": json.dumps({"func": "container", "context": "event", "pred": condition}),
    }


def _referenced(snapshot: Snapshot) -> set[str]:
    records = [
        *_records(snapshot, "segments")[0],
        *_records(snapshot, "calculated_metrics")[0],
        *snapshot["derived_fields"]["fields"],
    ]
    return {
        component_id
        for record in records
        for key, value in record.items()
        if key.endswith("_references")
        for component_id in value
    }


def _add_regions(snapshot: Snapshot) -> None:
    for region in ("AMER", "APAC", "EMEA"):
        metric_id = f"metrics/{region.lower()}_visits"
        _add(
            snapshot,
            "metrics",
            metric_id,
            like="metrics/visits",
            name=f"{region} visits",
            description=f"Visits from the {region} region.",
        )
        _add(
            snapshot,
            "calculated_metrics",
            f"calculatedMetrics/cm_{region.lower()}_share",
            like="calculatedMetrics/cm_organic_share",
            name=f"{region} share of visits",
            description=f"Part of all visits that came from the {region} region.",
            **_ratio((metric_id, f"{region} visits"), ("metrics/visits", "Visits")),
        )


def _describe_dimensions(snapshot: Snapshot) -> None:
    for number, (name, description) in enumerate(DIMENSION_NAMES, start=1):
        _edit(snapshot, "dimensions", f"variables/evar{number}", name=name, description=description)


def _remove_unused(snapshot: Snapshot) -> None:
    used = _referenced(snapshot)
    for kind in ("metrics", "dimensions"):
        _remove(
            snapshot,
            kind,
            {r["id"] for r in snapshot[kind] if r["description"] == "-" and r["id"] not in used},
        )
    _remove(
        snapshot,
        "calculated_metrics",
        {"calculatedMetrics/cm_revpv_lasttouch", "calculatedMetrics/cm_rev_visit_linear"},
    )


def _finish_cleanup(snapshot: Snapshot) -> None:
    """Make the last month touch every kind of change that the Changes view shows."""
    _remove(
        snapshot,
        "calculated_metrics",
        {
            "calculatedMetrics/cm_rev_per_visit_v2",
            "calculatedMetrics/cm_revenue_visit_corrected",
            "calculatedMetrics/cm_rpv_marketing",
            "calculatedMetrics/cm_rev_per_visit_final",
        },
    )
    _edit(
        snapshot,
        "calculated_metrics",
        "calculatedMetrics/cm_revenue_per_visit",
        name="Revenue per visit",
        description="Revenue divided by visits. The one approved version of this metric.",
        tags=["revenue", "core-kpi"],
    )
    _edit(
        snapshot,
        "metrics",
        "metrics/revenue",
        description="Revenue from completed orders, without refunds.",
    )
    _edit(
        snapshot,
        "calculated_metrics",
        "calculatedMetrics/cm_signup_conversion",
        name="Signup conversion",
        description="Signups per person, not per visit.",
        **_ratio(("metrics/signups", "Signups"), ("metrics/users", "Users")),
    )
    _edit(
        snapshot,
        "calculated_metrics",
        "calculatedMetrics/cm_help_resolution",
        owner="l.gomez@example.com",
        owner_id="l.gomez",
    )
    _edit(
        snapshot,
        "segments",
        "segments/seg_simple_002",
        name="Email campaign visitors",
        description="Sessions that a link in an email started.",
        **_equals("variables/evar4", "email"),
    )
    for metric_id, name, description in (
        ("metrics/app_installs", "App installs", "First start of the app on a device."),
        ("metrics/app_sessions", "App sessions", "Sessions in the app."),
    ):
        _add(
            snapshot,
            "metrics",
            metric_id,
            like="metrics/visits",
            name=name,
            description=description,
        )
    _add(
        snapshot,
        "dimensions",
        "variables/app_version",
        like="variables/evar1",
        name="App version",
        description="Version of the app that sent the event.",
    )
    _add(
        snapshot,
        "calculated_metrics",
        "calculatedMetrics/cm_sessions_per_install",
        like="calculatedMetrics/cm_organic_share",
        name="Sessions per install",
        description="App sessions divided by app installs.",
        **_ratio(
            ("metrics/app_sessions", "App sessions"), ("metrics/app_installs", "App installs")
        ),
    )
    _add(
        snapshot,
        "segments",
        "segments/seg_app_current_version",
        like="segments/seg_simple_001",
        name="Current app version",
        description="Events from the current version of the app.",
        **_equals("variables/app_version", "5.0"),
    )


def example_history() -> list[Implementation]:
    """Return five synthetic monthly snapshots of one data view, oldest first.

    The story is a cleanup: regional reporting arrives, dimensions get names and
    descriptions, unused components go, and seven copies of one calculated
    metric become one while app tracking starts.
    """
    text = (FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8")
    text = text.replace("dv_messy_prod_web", "dv_example_web_store")
    snapshot = json.loads(text.replace("Production Web Analytics", "Example Web Store"))
    regions = ("amer", "apac", "emea")
    _remove(snapshot, "metrics", {f"metrics/{r}_visits" for r in regions})
    _remove(snapshot, "calculated_metrics", {f"calculatedMetrics/cm_{r}_share" for r in regions})

    history = []
    steps = (None, _add_regions, _describe_dimensions, _remove_unused, _finish_cleanup)
    for date, step in zip(HISTORY_DATES, steps, strict=True):
        snapshot["metadata"]["Generation Timestamp"] = f"{date} 09:14:00"
        if step is not None:
            step(snapshot)
        snapshot["metadata"]["Total Metrics"] = len(snapshot["metrics"])
        snapshot["metadata"]["Total Dimensions"] = len(snapshot["dimensions"])
        for kind in ("segments", "calculated_metrics"):
            snapshot[kind]["summary"][f"total_{kind}"] = len(_records(snapshot, kind)[0])
        history.append(
            build_implementation(copy.deepcopy(snapshot), source=f"synthetic/snapshot_{date}.json")
        )
    return history


def _write(payload: dict[str, Any], output_name: str, output_dir: Path) -> Path:
    payload["meta"]["generated_at"] = EXAMPLE_GENERATED_AT
    html = render_payload(payload)
    output_dir.mkdir(exist_ok=True)
    target = output_dir / output_name
    target.write_text(html, encoding="utf-8")
    return target


def _generate(fixture: str, output_name: str, *, output_dir: Path = OUT) -> Path:
    snapshot = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    impl = build_implementation(snapshot, source=f"tests/fixtures/{fixture}")
    return _write(build_payload_with_options(impl), output_name, output_dir)


def generate_all(output_dir: Path = OUT) -> list[Path]:
    written = [
        _generate("cja_snapshot_messy.json", "cja-typical.html", output_dir=output_dir),
        _generate("aa_snapshot_messy.json", "aa-typical.html", output_dir=output_dir),
    ]

    history = example_history()
    payload = build_payload_with_options(history[-1])
    payload["changes"] = diff_implementations(history[-2], history[-1])
    payload["meta"]["compared_to"] = payload["changes"]["baseline"]
    written.append(_write(payload, "cja-changes.html", output_dir))
    payload = build_payload_with_options(history[-1])
    payload["trend"] = build_trend(history, capped=False)
    written.append(_write(payload, "cja-trend.html", output_dir))

    source = json.loads((FIXTURES / "cja_lineage_enriched.json").read_text(encoding="utf-8"))
    target = output_dir / "cja-lineage.html"
    target.write_text(
        render_lineage(adapt(source, scope_label="Synthetic CJA lineage example")), encoding="utf-8"
    )
    return [*written, target]


def main() -> None:
    for target in generate_all():
        print(f"wrote {target}")


if __name__ == "__main__":
    main()
