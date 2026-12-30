"""Diff engine tests (0.4.0 comparative view)."""

from __future__ import annotations

import pytest

from sdr_visualizer.analysis.diff import diff_implementations
from sdr_visualizer.core.models import (
    CalculatedMetric,
    Component,
    Implementation,
    Segment,
)


def _component(cid, name="Metric", **overrides):
    base = dict(
        id=cid,
        name=name,
        description="d",
        component_type="metric",
        data_type="integer",
        polarity=None,
        created_at="2026-01-01T00:00:00Z",
        modified_at="2026-01-01T00:00:00Z",
        owner="o@example.com",
        tags=[],
        platform_specific={},
    )
    base.update(overrides)
    return Component(**base)


def _segment(cid, name="Segment", **overrides):
    base = dict(
        id=cid,
        name=name,
        description="d",
        definition={},
        nesting_depth=1,
        container_types=["visits"],
        references=[],
    )
    base.update(overrides)
    return Segment(**base)


def _calc(cid, name="Calc", **overrides):
    base = dict(
        id=cid,
        name=name,
        description="d",
        formula={},
        formula_text="divide(a, b)",
        attribution_model=None,
        allocation=None,
        complexity_score=1.0,
        references=[],
    )
    base.update(overrides)
    return CalculatedMetric(**base)


def _impl(metrics=(), dimensions=(), segments=(), calcs=(), derived=(), **meta):
    base = dict(
        platform="cja",
        instance_id="dv_test",
        instance_name="Test",
        snapshot_taken_at="2026-06-01 00:00:00",
        snapshot_source="old.json",
        adapter_version="1.0.0",
    )
    base.update(meta)
    return Implementation(
        metrics=list(metrics),
        dimensions=list(dimensions),
        segments=list(segments),
        calculated_metrics=list(calcs),
        derived_fields=list(derived),
        raw={},
        **base,
    )


def test_added_and_removed_by_id():
    old = _impl(metrics=[_component("metrics/m1")])
    new = _impl(metrics=[_component("metrics/m1"), _component("metrics/m2", name="New Metric")])
    changes = diff_implementations(old, new)
    assert changes["added"] == [{"id": "metrics/m2", "type": "metric", "name": "New Metric"}]
    assert changes["removed"] == []

    changes_back = diff_implementations(new, old)
    assert changes_back["removed"] == [{"id": "metrics/m2", "type": "metric", "name": "New Metric"}]
    assert changes_back["added"] == []


def test_baseline_block_carries_old_snapshot_identity():
    old = _impl(
        snapshot_source="old.json", snapshot_taken_at="2026-05-01 09:00:00", instance_id="dv_a"
    )
    new = _impl(snapshot_source="new.json", instance_id="dv_b")
    changes = diff_implementations(old, new)
    assert changes["baseline"] == {
        "source": "old.json",
        "taken_at": "2026-05-01 09:00:00",
        "instance_id": "dv_a",
    }


def test_scalar_field_change_reports_old_and_new():
    old = _impl(metrics=[_component("metrics/m1", name="Before", description="old desc")])
    new = _impl(metrics=[_component("metrics/m1", name="After", description="old desc")])
    changes = diff_implementations(old, new)
    assert len(changes["modified"]) == 1
    entry = changes["modified"][0]
    assert entry["id"] == "metrics/m1"
    assert entry["fields"] == [{"field": "name", "old": "Before", "new": "After"}]


def test_unchanged_component_not_reported():
    old = _impl(metrics=[_component("metrics/m1")], segments=[_segment("segments/s1")])
    new = _impl(metrics=[_component("metrics/m1")], segments=[_segment("segments/s1")])
    changes = diff_implementations(old, new)
    assert changes["added"] == [] and changes["removed"] == [] and changes["modified"] == []


def test_segment_and_calc_scalar_fields_compared():
    old = _impl(
        segments=[_segment("segments/s1", nesting_depth=1)],
        calcs=[_calc("cm/c1", formula_text="divide(a, b)")],
    )
    new = _impl(
        segments=[_segment("segments/s1", nesting_depth=3)],
        calcs=[_calc("cm/c1", formula_text="divide(a, c)")],
    )
    changes = diff_implementations(old, new)
    by_id = {e["id"]: e for e in changes["modified"]}
    assert by_id["segments/s1"]["fields"] == [{"field": "nesting_depth", "old": 1, "new": 3}]
    assert by_id["cm/c1"]["fields"] == [
        {"field": "formula_text", "old": "divide(a, b)", "new": "divide(a, c)"}
    ]


def _formula(factor):
    orders = {"func": "metric", "name": "metrics/orders"}
    return {
        "func": "calc-metric",
        "formula": {"func": "multiply", "col1": orders, "col2": factor},
    }


def _formula_text_change(old_formula, new_formula, platform="cja"):
    """Return the changed fields when the formula text differs too."""
    old = _calc("cm/c1", formula=old_formula, formula_text="Multiplication of metrics")
    new = _calc("cm/c1", formula=new_formula, formula_text="orders x 100")
    changes = diff_implementations(
        _impl(calcs=[old], platform=platform), _impl(calcs=[new], platform=platform)
    )
    return [field["field"] for entry in changes["modified"] for field in entry["fields"]]


def test_new_wording_of_the_same_cja_formula_is_no_change():
    """cja_auto_sdr 3.19.1 words some formulas differently from 3.18.0."""
    reordered = dict(reversed(_formula(100).items()))
    assert _formula_text_change(_formula(100), reordered) == []
    assert _formula_text_change(_formula(float("inf")), _formula(float("inf"))) == []


@pytest.mark.parametrize(
    ("old_formula", "new_formula"),
    [
        (_formula(100), _formula(1000)),
        (_formula(1), _formula(True)),
        (_formula(100), {}),
        ({}, _formula(100)),
        ({}, {}),
    ],
    ids=["edited", "other JSON type", "definition lost", "definition gained", "no definitions"],
)
def test_formula_text_is_compared_without_the_same_definition(old_formula, new_formula):
    assert _formula_text_change(old_formula, new_formula) == ["formula_text"]


@pytest.mark.parametrize(
    ("platform", "new_interval", "changed"),
    [
        ("cja", "today", []),
        ("cja", "yesterday", ["nesting_depth"]),
        ("aa", "today", ["nesting_depth"]),
    ],
)
def test_new_depth_of_the_same_cja_segment_is_no_change(platform, new_interval, changed):
    """cja_auto_sdr 3.19.0 counts one level more in a segment with a date."""

    def definition(interval):
        dates = {"func": "datetime-interval-ref", "id": interval}
        return {"func": "segment", "pred": {"func": "datetime-within", "interval-value": dates}}

    old = _segment("s1", definition=definition("today"), nesting_depth=3)
    new = _segment("s1", definition=definition(new_interval), nesting_depth=4)
    changes = diff_implementations(
        _impl(segments=[old], platform=platform), _impl(segments=[new], platform=platform)
    )
    fields = [field["field"] for entry in changes["modified"] for field in entry["fields"]]
    assert fields == changed


def test_aa_formula_text_is_always_compared():
    """The AA model keeps the outer filters only in the text, not in the formula."""
    assert _formula_text_change(_formula(100), _formula(100), platform="aa") == ["formula_text"]


def test_volatile_fields_are_ignored():
    old = _impl(
        metrics=[
            _component(
                "metrics/m1",
                created_at="2026-01-01T00:00:00Z",
                modified_at="2026-01-01T00:00:00Z",
                platform_specific={"extra": {"allocation": "last"}},
            )
        ],
        calcs=[_calc("cm/c1", complexity_score=1.0)],
    )
    new = _impl(
        metrics=[
            _component(
                "metrics/m1",
                created_at="2026-02-02T00:00:00Z",
                modified_at="2026-06-30T00:00:00Z",
                platform_specific={"extra": {"allocation": "first"}},
            )
        ],
        calcs=[_calc("cm/c1", complexity_score=9.0)],
    )
    changes = diff_implementations(old, new)
    assert changes["modified"] == []


def test_list_fields_diff_as_sets():
    old = _impl(
        metrics=[_component("metrics/m1", tags=["a", "b"])],
        segments=[_segment("segments/s1", references=["metrics/m1", "metrics/m2"])],
    )
    new = _impl(
        metrics=[_component("metrics/m1", tags=["b", "a"])],  # reorder only
        segments=[_segment("segments/s1", references=["metrics/m2", "metrics/m3"])],
    )
    changes = diff_implementations(old, new)
    by_id = {e["id"]: e for e in changes["modified"]}
    assert "metrics/m1" not in by_id  # reordering is not a change
    assert by_id["segments/s1"]["fields"] == [
        {"field": "references", "added": ["metrics/m3"], "removed": ["metrics/m1"]}
    ]


def test_type_change_reports_removed_plus_added():
    old = _impl(metrics=[_component("x/1", name="Was Metric")])
    new = _impl(dimensions=[_component("x/1", name="Now Dimension", component_type="dimension")])
    changes = diff_implementations(old, new)
    assert changes["modified"] == []
    assert changes["removed"] == [{"id": "x/1", "type": "metric", "name": "Was Metric"}]
    assert changes["added"] == [{"id": "x/1", "type": "dimension", "name": "Now Dimension"}]


def test_duplicate_ids_are_last_writer_wins():
    old = _impl(
        metrics=[_component("metrics/m1", name="First"), _component("metrics/m1", name="Second")]
    )
    new = _impl(metrics=[_component("metrics/m1", name="Second")])
    changes = diff_implementations(old, new)
    assert changes["added"] == [] and changes["removed"] == [] and changes["modified"] == []


def _derived(cid, **overrides):
    return _component(cid, component_type="derived_field", **overrides)


def _derived_pair(cid="metrics/d1", **overrides):
    return _impl(metrics=[_component(cid, **overrides)], derived=[_derived(cid, **overrides)])


def test_derived_inventory_in_one_snapshot_is_not_a_change():
    plain = _impl(metrics=[_component("metrics/d1")])
    for old, new in [(plain, _derived_pair()), (_derived_pair(), plain)]:
        changes = diff_implementations(old, new)
        assert changes["added"] == changes["removed"] == changes["modified"] == []


def test_derived_pair_is_added_and_removed_once():
    expected = [{"id": "metrics/d1", "type": "derived_field", "name": "Metric"}]
    assert diff_implementations(_impl(), _derived_pair())["added"] == expected
    assert diff_implementations(_derived_pair(), _impl())["removed"] == expected


def test_same_edit_to_a_derived_pair_is_reported_once():
    changes = diff_implementations(_derived_pair(), _derived_pair(name="Renamed"))
    assert [(e["type"], e["fields"]) for e in changes["modified"]] == [
        ("derived_field", [{"field": "name", "old": "Metric", "new": "Renamed"}])
    ]


def test_edit_to_the_row_of_a_derived_pair_is_reported():
    new = _impl(
        metrics=[_component("metrics/d1", polarity="negative")],
        derived=[_derived("metrics/d1")],
    )
    changes = diff_implementations(_derived_pair(), new)
    assert [(e["type"], [f["field"] for f in e["fields"]]) for e in changes["modified"]] == [
        ("metric", ["polarity"])
    ]


def test_row_type_change_of_a_derived_pair_is_reported():
    new = _impl(
        dimensions=[_component("metrics/d1", component_type="dimension")],
        derived=[_derived("metrics/d1")],
    )
    changes = diff_implementations(_derived_pair(), new)
    assert [e["type"] for e in changes["removed"]] == ["metric"]
    assert [e["type"] for e in changes["added"]] == ["dimension"]


def test_metric_replaced_by_a_derived_field_is_removed_plus_added():
    old = _impl(metrics=[_component("metrics/d1")])
    changes = diff_implementations(old, _impl(derived=[_derived("metrics/d1")]))
    assert [e["type"] for e in changes["removed"]] == ["metric"]
    assert [e["type"] for e in changes["added"]] == ["derived_field"]


def test_output_sorted_by_type_then_id():
    old = _impl()
    new = _impl(
        metrics=[_component("metrics/z"), _component("metrics/a")],
        segments=[_segment("segments/s1")],
        calcs=[_calc("cm/c1")],
        dimensions=[_component("dims/d1", component_type="dimension")],
    )
    changes = diff_implementations(old, new)
    assert [e["id"] for e in changes["added"]] == [
        "cm/c1",  # calculated_metric
        "dims/d1",  # dimension
        "metrics/a",  # metric
        "metrics/z",
        "segments/s1",  # segment
    ]


def test_none_valued_scalar_changes_are_reported():
    old = _impl(metrics=[_component("metrics/m1", description=None)])
    new = _impl(metrics=[_component("metrics/m1", description="now documented")])
    changes = diff_implementations(old, new)
    assert changes["modified"][0]["fields"] == [
        {"field": "description", "old": None, "new": "now documented"}
    ]


@pytest.mark.parametrize("kind", ["segment", "calculated_metric"])
@pytest.mark.parametrize(
    "old_refs,new_refs,old_types,new_types,expected",
    [
        (
            ["url"],
            ["url"],
            {"metric": [], "dimension": ["url"]},
            {"metric": ["url"]},
            [
                {"field": "reference_types.dimension", "added": [], "removed": ["url"]},
                {"field": "reference_types.metric", "added": ["url"], "removed": []},
            ],
        ),
        (
            ["b", "a", "a"],
            ["a", "b"],
            {"metric": ["b", "a", "a"]},
            {"segment": [], "metric": ["a", "b"]},
            [],
        ),
        (["url"], ["url"], {"dimension": ["url"]}, {"dimension": ["url"]}, []),
        (
            ["url"],
            [],
            {"dimension": ["url"]},
            {"dimension": []},
            [
                {"field": "references", "added": [], "removed": ["url"]},
                {"field": "reference_types.dimension", "added": [], "removed": ["url"]},
            ],
        ),
        (["url"], ["url"], {}, {}, []),
        (["url"], ["url"], {}, {"metric": ["url"]}, []),
        (["url"], ["url"], {"dimension": ["url"]}, {}, []),
        (
            ["old"],
            ["new"],
            {},
            {"metric": ["new"]},
            [
                {"field": "references", "added": ["new"], "removed": ["old"]},
            ],
        ),
        (
            ["old"],
            ["new"],
            {"metric": ["old"]},
            {},
            [
                {"field": "references", "added": ["new"], "removed": ["old"]},
            ],
        ),
        (
            ["old"],
            ["new"],
            {"metric": ["old"]},
            {"metric": ["new"]},
            [
                {"field": "references", "added": ["new"], "removed": ["old"]},
                {"field": "reference_types.metric", "added": ["new"], "removed": ["old"]},
            ],
        ),
        (
            ["url"],
            ["url"],
            {"dimension": ["url"], "metric": ["url"]},
            {"metric": ["url"]},
            [
                {"field": "reference_types.dimension", "added": [], "removed": ["url"]},
            ],
        ),
    ],
)
def test_typed_reference_set_comparison(kind, old_refs, new_refs, old_types, new_types, expected):
    factory, collection = (_segment, "segments") if kind == "segment" else (_calc, "calcs")
    old = _impl(
        **{collection: [factory("consumer", references=old_refs, reference_types=old_types)]}
    )
    new = _impl(
        **{collection: [factory("consumer", references=new_refs, reference_types=new_types)]}
    )
    changes = diff_implementations(old, new)
    assert changes["added"] == changes["removed"] == []
    assert changes["modified"] == (
        [
            {
                "id": "consumer",
                "type": kind,
                "name": "Segment" if kind == "segment" else "Calc",
                "fields": expected,
            }
        ]
        if expected
        else []
    )


def test_typed_metadata_availability_is_per_matched_entity():
    old = _impl(
        segments=[
            _segment("typed", references=["url"], reference_types={"dimension": ["url"]}),
            _segment("legacy", references=["url"]),
            _segment("loses-metadata", references=["url"], reference_types={"dimension": ["url"]}),
        ]
    )
    new = _impl(
        segments=[
            _segment("typed", references=["url"], reference_types={"metric": ["url"]}),
            _segment("legacy", references=["url"], reference_types={"metric": ["url"]}),
            _segment("loses-metadata", references=["url"]),
        ]
    )
    assert [entry["id"] for entry in diff_implementations(old, new)["modified"]] == ["typed"]
