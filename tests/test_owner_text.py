"""Owner cells show a name, never the text of a Python object."""

import json
from pathlib import Path

import pytest

from sdr_visualizer.adapters import aa, cja
from sdr_visualizer.adapters.owners import owner_text

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("cell", "shown"),
    [
        ("A. Person", "A. Person"),
        (200012, "200012"),
        ({"id": 1, "name": "A. Person", "login": "ap"}, "A. Person"),
        ({"id": 1, "name": None, "fullName": "", "login": "ap"}, "ap"),
        ({"imsUserId": "ABC@AdobeID"}, "ABC@AdobeID"),
        ({"id": 200012}, "200012"),
        ({"id": {"nested": True}}, None),
        ({"name": float("nan")}, None),
        ({}, None),
        (["A. Person"], None),
        ("", None),
        (0, None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_owner_text(cell, shown):
    assert owner_text(cell) == shown


def test_every_cja_and_aa_component_reads_an_owner_object():
    owner = {"id": 7, "name": "A. Person"}
    snapshot = json.loads((FIXTURES / "cja_snapshot_derived_shared_ids.json").read_text())
    lists = [snapshot["metrics"], snapshot["dimensions"], snapshot["derived_fields"]["fields"]]
    lists += [snapshot["calculated_metrics"]["metrics"], snapshot["segments"]["segments"]]
    suite = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text())
    names = ("metrics", "dimensions", "segments", "calculated_metrics")
    for records, key in [(r, "owner") for r in lists] + [(suite[n], "owner_id") for n in names]:
        for record in records:
            record[key] = owner
    for implementation in (cja.adapt(snapshot), aa.adapt(suite)):
        found = [
            component.owner
            for group in (
                implementation.metrics,
                implementation.dimensions,
                implementation.derived_fields,
                implementation.segments,
                implementation.calculated_metrics,
            )
            for component in group
        ]
        assert found and set(found) == {"A. Person"}
