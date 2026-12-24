"""Owner cells show a name, never the text of a Python object."""

import json
from pathlib import Path

import pytest

from sdr_visualizer.adapters import aa, cja
from sdr_visualizer.adapters.owners import cja_owner_text, owner_text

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
        # Text that cja_auto_sdr takes as an empty field, so the next field counts.
        ({"name": "N/A", "email": "owner@example.com"}, "owner@example.com"),
        ({"name": " null ", "login": "NaN", "id": 7}, "7"),
        ({"name": "None", "fullName": "<NA>"}, None),
        ({"name": "  ", "login": " ap "}, "ap"),
        ({"name": "Unknown User", "id": 7}, "Unknown User"),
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


@pytest.mark.parametrize(
    ("cell", "shown"),
    [
        # An export without --json-typed holds an owner object in this form.
        (json.dumps({"id": 7, "name": "A. Person"}, indent=2), "A. Person"),
        (json.dumps({"name": "Zoë 🙂"}), "Zoë 🙂"),
        ('{"name": null, "id": 200012}', "200012"),
        ('{"name": null, "id": NaN}', None),
        ("{}", None),
        ({"id": 7, "name": "A. Person"}, "A. Person"),
        ("A. Person", "A. Person"),
        (None, None),
        # Text that is not one readable object stays as the export has it.
        ("{A. Person}", "{A. Person}"),
        ('["A. Person"]', '["A. Person"]'),
        ('{"name": "A", "name": "B"}', '{"name": "A", "name": "B"}'),
        ('{"name": "\\udfff"}', '{"name": "\\udfff"}'),
        ('{"id": ' + "1" * 5000 + "}", '{"id": ' + "1" * 5000 + "}"),
        ('{"id": ' * 200 + "1" + "}" * 200, '{"id": ' * 200 + "1" + "}" * 200),
        ('{"id": ' * 200_000, '{"id": ' * 200_000),
    ],
)
def test_cja_owner_text_reads_an_object_that_is_json_text(cell, shown):
    assert cja_owner_text(cell) == shown


def test_every_cja_component_reads_an_owner_object_that_is_json_text():
    snapshot = json.loads((FIXTURES / "cja_snapshot_derived_shared_ids.json").read_text())
    snapshot["segments"] = {"segments": [{"segment_id": "s1"}]}
    snapshot["calculated_metrics"] = {"metrics": [{"metric_id": "c1"}]}
    lists = [snapshot["metrics"], snapshot["dimensions"], snapshot["derived_fields"]["fields"]]
    lists += [snapshot["calculated_metrics"]["metrics"], snapshot["segments"]["segments"]]
    for record in (record for records in lists for record in records):
        record["owner"] = json.dumps({"id": 7, "name": "A. Person"}, indent=2)
    implementation = cja.adapt(snapshot)
    for kind in ("metrics", "dimensions", "derived_fields", "segments", "calculated_metrics"):
        components = getattr(implementation, kind)
        assert components and {one.owner for one in components} == {"A. Person"}, kind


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
