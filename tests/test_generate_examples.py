"""Determinism tests for tracked example generation."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "generate_examples.py"

spec = importlib.util.spec_from_file_location("generate_examples", SCRIPT)
generate_examples = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generate_examples)


def _payload(html: str) -> dict:
    match = re.search(
        r'<script id="sdr-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))


def test_generate_example_is_byte_deterministic_and_path_independent(tmp_path):
    first = generate_examples._generate(
        "cja_snapshot_messy.json",
        "first.html",
        output_dir=tmp_path,
    )
    second = generate_examples._generate(
        "cja_snapshot_messy.json",
        "second.html",
        output_dir=tmp_path,
    )

    assert first.read_bytes() == second.read_bytes()
    meta = _payload(first.read_text(encoding="utf-8"))["meta"]
    assert meta["snapshot_source"] == "tests/fixtures/cja_snapshot_messy.json"
    assert meta["generated_at"] == generate_examples.EXAMPLE_GENERATED_AT
    assert str(REPO) not in first.read_text(encoding="utf-8")


def test_tracked_examples_are_fresh(tmp_path):
    generated = {path.name: path.read_bytes() for path in generate_examples.generate_all(tmp_path)}
    tracked = {path.name: path.read_bytes() for path in (REPO / "examples").glob("*.html")}

    assert generated.keys() == tracked.keys()
    for name, content in generated.items():
        assert content == tracked[name], name


def test_history_examples_show_every_kind_of_change():
    changes = _payload((REPO / "examples" / "cja-changes.html").read_text(encoding="utf-8"))
    trend = _payload((REPO / "examples" / "cja-trend.html").read_text(encoding="utf-8"))
    diff = changes["changes"]

    assert diff["added"] and diff["removed"]
    fields = {field["field"] for entry in diff["modified"] for field in entry["fields"]}
    assert fields >= {"name", "description", "formula_text", "references", "owner", "tags"}
    assert diff["baseline"]["instance_id"] == changes["meta"]["instance_id"]
    assert len(trend["trend"]["snapshots"]) == len(generate_examples.HISTORY_DATES)
    for interval in trend["trend"]["intervals"]:
        assert interval["added"] or interval["removed"] or interval["modified"]
    # The Changes report is the last interval of the Trend report.
    last = trend["trend"]["intervals"][-1]
    for kind in ("added", "removed", "modified"):
        assert last[kind] == [entry["id"] for entry in diff[kind]]


def test_history_examples_hold_no_dangling_reference():
    for impl in generate_examples.example_history():
        ids = {
            entry.id
            for entries in (
                impl.metrics,
                impl.dimensions,
                impl.derived_fields,
                impl.segments,
                impl.calculated_metrics,
            )
            for entry in entries
        }
        for entry in (*impl.segments, *impl.calculated_metrics):
            assert set(entry.references) <= ids, entry.id
