"""Exact boundary tests for hostile JSON structure budgets."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from sdr_visualizer.adapters.aa import adapt
from sdr_visualizer.core import structure_limits
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.structure_limits import (
    MAX_DEFINITION_NODES,
    MAX_SNAPSHOT_NODES,
    MAX_STRUCTURE_DEPTH,
    MAX_STRUCTURE_NODES,
    measure_structure,
    validate_decoded_structure,
    validate_definition_structure,
    validate_snapshot_structure,
    validate_structure,
)
from sdr_visualizer.core.workspace_usage import snapshot_digest
from sdr_visualizer.render.renderer import build_payload_with_options, render_payload

CONTRACTS = Path(__file__).parent / "contracts"


def _nested(depth: int):
    node = 0
    for _ in range(depth):
        node = {"child": node}
    return node


def test_snapshot_depth_boundary_accepts_100_and_rejects_101():
    validate_snapshot_structure(_nested(MAX_STRUCTURE_DEPTH), label="test snapshot")

    with pytest.raises(InvalidSnapshotError, match=r"test snapshot.*depth.*100"):
        validate_snapshot_structure(_nested(MAX_STRUCTURE_DEPTH + 1), label="test snapshot")


def test_snapshot_node_boundary_accepts_1000000_and_rejects_next():
    validate_snapshot_structure([0] * (MAX_SNAPSHOT_NODES - 1), label="test snapshot")

    with pytest.raises(InvalidSnapshotError, match=r"test snapshot.*1,000,000 nodes"):
        validate_snapshot_structure([0] * MAX_SNAPSHOT_NODES, label="test snapshot")


def test_the_largest_tier_accepts_and_renders_components_as_the_exporter_writes_them():
    # The synthetic fixtures have about 10 values per component, so they do not show this
    # limit. Copies of the exporter sample, mostly segments and formulas, have about 45.
    sample = json.loads((CONTRACTS / "aa_export.json").read_text(encoding="utf-8"))
    families = ("dimensions", "metrics", "segments", "calculated_metrics")
    copies = 20_000 // sum(len(sample[family]) for family in families)

    # Rename every ID in the whole copy, so that each copy refers to its own components.
    ids = {json.dumps(record["id"]) for family in families for record in sample[family]}
    any_id = re.compile("|".join(map(re.escape, sorted(ids, key=len, reverse=True))))

    def repeat(records):
        text = json.dumps(records)
        return [
            record
            for copy in range(copies)
            for record in json.loads(any_id.sub(lambda old: f'{old[0][:-1]}_{copy}"', text))  # noqa: B023
        ]

    snapshot = {**sample, **{family: repeat(sample[family]) for family in families}}
    snapshot["references"] = {
        key: repeat(value) if key in families else value
        for key, value in sample["references"].items()
    }
    payload = build_payload_with_options(adapt(snapshot))
    assert payload["meta"]["component_count"] == 20_000
    # More references than the 8,000 that the published targets cover.
    assert len(payload["graph"]["edges"]) >= 20_000
    assert len(render_payload(payload).encode("utf-8")) < 16_000_000


def test_other_structures_keep_the_250000_node_boundary():
    validate_structure([0] * (MAX_STRUCTURE_NODES - 1), label="test response")

    with pytest.raises(InvalidSnapshotError, match=r"test response.*250,000 nodes"):
        validate_structure([0] * MAX_STRUCTURE_NODES, label="test response")


def test_a_snapshot_at_the_node_boundary_has_a_usage_fingerprint():
    # The report and its usage file must accept the same snapshots.
    snapshot_digest({"rows": [0] * (MAX_SNAPSHOT_NODES - 2)})
    with pytest.raises(InvalidSnapshotError):
        snapshot_digest({"rows": [0] * (MAX_SNAPSHOT_NODES - 1)})


def test_definition_node_boundary_accepts_10000_and_rejects_next():
    validate_definition_structure([0] * (MAX_DEFINITION_NODES - 1), label="test definition")

    with pytest.raises(InvalidSnapshotError, match=r"test definition.*10,000 nodes"):
        validate_definition_structure([0] * MAX_DEFINITION_NODES, label="test definition")


def test_decoded_structure_node_boundary_accepts_10000_and_rejects_next():
    validate_decoded_structure([0] * (MAX_DEFINITION_NODES - 1), label="test decoded JSON")

    with pytest.raises(InvalidSnapshotError, match=r"test decoded JSON.*10,000 nodes"):
        validate_decoded_structure([0] * MAX_DEFINITION_NODES, label="test decoded JSON")


def test_decoded_structure_depth_boundary_accepts_100_and_rejects_101():
    validate_decoded_structure(_nested(MAX_STRUCTURE_DEPTH), label="test decoded JSON")

    with pytest.raises(InvalidSnapshotError, match=r"test decoded JSON.*depth.*100"):
        validate_decoded_structure(
            _nested(MAX_STRUCTURE_DEPTH + 1),
            label="test decoded JSON",
        )


def test_measure_structure_reports_nodes_and_depth_iteratively():
    assert measure_structure({"a": [1, {"b": 2}]}) == (5, 3)


@pytest.mark.parametrize(
    "value",
    [
        {"value": "\ud800"},
        {"\udfff": "value"},
        ["safe", {"nested": "\udabc"}],
    ],
)
def test_snapshot_structure_rejects_surrogate_code_points_without_echoing_them(value):
    with pytest.raises(InvalidSnapshotError, match=r"test snapshot.*surrogate") as exc_info:
        validate_snapshot_structure(value, label="test snapshot")

    assert not any(0xD800 <= ord(character) <= 0xDFFF for character in str(exc_info.value))


def test_snapshot_structure_accepts_valid_non_bmp_unicode_without_changing_counts():
    value = {"emoji-😀": ["café", "東京", "😀"]}

    validate_snapshot_structure(value, label="test snapshot")

    assert measure_structure(value) == (5, 2)


def test_surrogate_checks_reject_exactly_the_surrogate_range():
    """Both string checks reject U+D800-U+DFFF and accept every other code point."""
    from sdr_visualizer.core import workspace_usage

    for codepoint in range(0x110000):
        surrogate = 0xD800 <= codepoint <= 0xDFFF
        value = f"a{chr(codepoint)}b"
        assert bool(structure_limits._SURROGATE_RE.search(value)) is surrogate, hex(codepoint)
        assert bool(workspace_usage._SURROGATE_RE.search(value)) is surrogate, hex(codepoint)
    for codepoint in (0xD7FF, 0xD800, 0xDFFF, 0xE000):
        surrogate = 0xD800 <= codepoint <= 0xDFFF
        try:
            workspace_usage.validate_json_value({"k": [chr(codepoint)]})
        except InvalidSnapshotError:
            assert surrogate, hex(codepoint)
        else:
            assert not surrogate, hex(codepoint)
