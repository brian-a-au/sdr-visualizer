"""Tests for bounded segment-tree analysis."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdr_visualizer.adapters.aa import adapt as aa_adapt
from sdr_visualizer.adapters.cja import adapt as cja_adapt
from sdr_visualizer.analysis.segment_tree import parse_segment_tree
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.models import Segment
from sdr_visualizer.core.structure_limits import MAX_STRUCTURE_DEPTH

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def cja_messy():
    return cja_adapt(json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def aa_messy():
    return aa_adapt(json.loads((FIXTURES / "aa_snapshot_messy.json").read_text(encoding="utf-8")))


def _make_segment(definition: dict) -> Segment:
    return Segment(
        id="seg_test",
        name="Test",
        description=None,
        definition=definition,
        nesting_depth=0,
        container_types=[],
    )


# ---------------------------------------------------------------------------
# Hand-built shapes
# ---------------------------------------------------------------------------


def test_simple_container_with_streq_leaf():
    seg = _make_segment(
        {
            "func": "container",
            "context": "event",
            "pred": {
                "func": "streq",
                "val": {"func": "attr", "name": "variables/evar1"},
                "str": "match",
            },
        }
    )
    tree = parse_segment_tree(seg)
    assert tree["kind"] == "container"
    assert tree["context"] == "event"
    leaf = tree["child"]
    assert leaf["kind"] == "criterion"
    assert leaf["op"] == "streq"
    assert leaf["target_id"] == "variables/evar1"
    assert leaf["value"] == "match"
    assert "variables/evar1" in leaf["refs"]


def test_logical_and_with_args():
    seg = _make_segment(
        {
            "func": "and",
            "args": [
                {"func": "eq", "val": "v1"},
                {"func": "eq", "val": "v2"},
            ],
        }
    )
    tree = parse_segment_tree(seg)
    assert tree["kind"] == "logical"
    assert tree["op"] == "and"
    assert len(tree["children"]) == 2
    assert all(c["kind"] == "criterion" for c in tree["children"])


def test_unknown_func_falls_back_gracefully():
    seg = _make_segment({"func": "weird-experimental-op", "extra": True})
    tree = parse_segment_tree(seg)
    assert tree["kind"] == "unknown"
    assert tree["func"] == "weird-experimental-op"


def test_empty_definition_returns_unknown():
    seg = _make_segment({})
    tree = parse_segment_tree(seg)
    assert tree["kind"] == "unknown"


def test_non_mapping_definition_returns_unknown():
    tree = parse_segment_tree(_make_segment(["unexpected", "shape"]))

    assert tree == {"kind": "unknown", "func": None, "raw_keys": []}


def test_container_without_predicate_preserves_unspecified_scope():
    tree = parse_segment_tree(_make_segment({"func": "container"}))

    assert tree["kind"] == "container"
    assert tree["context"] == "unspecified"
    assert tree["child"] == {"kind": "unknown", "func": None, "raw_keys": []}


def test_context_wrapper_preserves_scope_around_criterion():
    tree = parse_segment_tree(
        _make_segment(
            {
                "context": "visits",
                "pred": {"func": "eq", "val": "returning"},
            }
        )
    )

    assert tree["kind"] == "container"
    assert tree["context"] == "visits"
    assert tree["child"]["summary"] == "value equals 'returning'"


def test_logical_scalar_and_predicate_shapes_become_children():
    scalar = parse_segment_tree(_make_segment({"func": "and", "args": "unexpected"}))
    negated = parse_segment_tree(
        _make_segment({"func": "not", "pred": {"func": "exists", "val": "value"}})
    )

    assert scalar["children"] == [{"kind": "unknown", "func": None, "raw_keys": []}]
    assert negated["op"] == "not"
    assert negated["children"][0]["summary"] == "value exists 'value'"


def test_metric_criterion_with_numeric_value_reports_reference():
    tree = parse_segment_tree(
        _make_segment(
            {
                "func": "gt",
                "val": {"func": "metric", "name": "metrics/orders"},
                "num": 5,
            }
        )
    )

    assert tree["target_id"] == "metrics/orders"
    assert tree["target_label"] == "metrics/orders"
    assert tree["value"] == 5
    assert tree["refs"] == ["metrics/orders"]
    assert tree["summary"] == "metrics/orders > 5"


def test_criterion_without_literal_has_value_free_summary():
    tree = parse_segment_tree(
        _make_segment({"func": "exists", "val": {"func": "attr", "name": "variables/evar1"}})
    )

    assert tree["value"] is None
    assert tree["summary"] == "variables/evar1 exists"


def test_unknown_criterion_target_degrades_to_value_label():
    tree = parse_segment_tree(
        _make_segment({"func": "exists", "val": {"func": "literal", "value": "x"}})
    )

    assert tree["target_id"] is None
    assert tree["target_label"] == "value"
    assert tree["refs"] == []
    assert tree["summary"] == "value exists"


# ---------------------------------------------------------------------------
# Real fixtures
# ---------------------------------------------------------------------------


def test_cja_deep_segment_unwinds_eight_containers(cja_messy):
    seg = next(s for s in cja_messy.segments if s.id == "segments/seg_qualified_lead_v3")
    tree = parse_segment_tree(seg)
    # Walk down the container chain and count how many layers we pass.
    depth = 0
    node = tree
    while node.get("kind") == "container":
        depth += 1
        node = node["child"]
    assert depth == 8
    assert node["kind"] == "criterion"
    assert node["op"] == "streq"


def test_aa_segment_with_nested_container_and_combinator(aa_messy):
    seg = next(s for s in aa_messy.segments if s.id == "s_returning")
    tree = parse_segment_tree(seg)
    # Outer wrapper has version + container; the parser unwraps to the
    # container.
    assert tree["kind"] == "container"
    assert tree["context"] == "visitors"
    inner = tree["child"]
    assert inner["kind"] == "logical"
    assert inner["op"] == "and"
    assert len(inner["children"]) == 2
    assert all(c["kind"] == "container" for c in inner["children"])


def test_every_real_segment_parses_without_error(cja_messy, aa_messy):
    for seg in [*cja_messy.segments, *aa_messy.segments]:
        tree = parse_segment_tree(seg)
        assert tree.get("kind") in {"container", "logical", "criterion", "segment_ref", "unknown"}


def test_canonical_segment_root_unwraps_to_container():
    # The Adobe Analytics 2.0 / CJA segments API returns this exact root
    # shape; it must unwrap to the container, not collapse to an empty ref.
    seg = _make_segment(
        {
            "func": "segment",
            "version": [1, 0, 0],
            "container": {
                "func": "container",
                "context": "visits",
                "pred": {
                    "func": "streq",
                    "val": {"func": "attr", "name": "variables/evar1"},
                    "str": "match",
                },
            },
        }
    )
    tree = parse_segment_tree(seg)
    assert tree["kind"] == "container"
    assert tree["context"] == "visits"
    assert tree["child"]["kind"] == "criterion"


def test_plain_segment_ref_still_parses():
    seg = _make_segment({"func": "segment", "name": "segments/other"})
    tree = parse_segment_tree(seg)
    assert tree["kind"] == "segment_ref"
    assert tree["segment_id"] == "segments/other"


def test_direct_segment_tree_rejects_excessive_depth_before_recursive_walk():
    definition = {"func": "eq", "val": "x"}
    for _ in range(MAX_STRUCTURE_DEPTH + 1):
        definition = {"definition": definition}

    with pytest.raises(InvalidSnapshotError, match=r"segment definition.*depth"):
        parse_segment_tree(_make_segment(definition))


@pytest.mark.parametrize("func", [[], {}, ["and"], {"func": "and"}, 7, True])
def test_non_string_func_degrades_to_unknown(func):
    tree = parse_segment_tree(_make_segment({"func": func, "args": []}))
    assert tree == {"kind": "unknown", "func": None, "raw_keys": ["args", "func"]}


@pytest.mark.parametrize("bad", [{"x": "segments/s"}, ["segments/s"], 12345, True])
def test_non_string_ids_and_labels_never_reach_tree(bad):
    definition = {
        "func": "container",
        "context": bad,
        "pred": {
            "func": "and",
            "args": [
                {"func": "segment-ref", "id": bad},
                {"func": "segment", "name": bad, "id": bad},
                {"func": "streq", "val": {"func": "attr", "name": bad}, "str": "x"},
                {"func": "event-exists", "evt": {"func": "event", "name": bad}},
            ],
        },
    }
    tree = parse_segment_tree(_make_segment(definition))
    assert tree["context"] == "unspecified"
    ref, scoped, criterion, event = tree["child"]["children"]
    assert ref == {"kind": "segment_ref", "segment_id": ""}
    assert scoped == {"kind": "segment_ref", "segment_id": ""}
    assert criterion["target_id"] is None
    assert criterion["target_label"] == "attribute"
    assert criterion["refs"] == []
    assert criterion["summary"] == "attribute equals 'x'"
    assert event["target_id"] is None
    assert event["target_label"] == "metric"


def test_non_string_wrapper_context_keeps_inner_tree():
    inner = {"func": "segment-ref", "id": "segments/s"}
    tree = parse_segment_tree(_make_segment({"context": ["hits"], "definition": inner}))
    assert tree == {"kind": "segment_ref", "segment_id": "segments/s"}


_PAGE_IS_HOME = {
    "func": "container",
    "context": "visits",
    "pred": {"func": "streq", "str": "home", "val": {"func": "attr", "name": "variables/page"}},
}


def test_exclude_is_shown_as_an_exclusion():
    tree = parse_segment_tree(_make_segment({"func": "exclude", "container": _PAGE_IS_HOME}))
    without = parse_segment_tree(_make_segment({"func": "without", "pred": _PAGE_IS_HOME}))
    assert tree == without
    assert tree["op"] == "without"
    assert tree["children"][0]["child"]["value"] == "home"


def test_not_reads_a_container_operand():
    tree = parse_segment_tree(_make_segment({"func": "not", "container": _PAGE_IS_HOME}))
    assert [child["kind"] for child in tree["children"]] == ["container"]


def test_segment_reference_reads_segment_id():
    tree = parse_segment_tree(_make_segment({"func": "segment", "segment_id": "s_1"}))
    assert tree == {"kind": "segment_ref", "segment_id": "s_1"}


_PAGE = {"func": "attr", "name": "variables/page"}


def _hit(value):
    return {
        "func": "container",
        "context": "hits",
        "pred": {"func": "streq", "val": _PAGE, "str": value},
    }


def test_sequence_keeps_its_steps_in_order():
    tree = parse_segment_tree(
        _make_segment(
            {
                "func": "sequence",
                "stream": [
                    _hit("cart"),
                    {"func": "time-restriction", "limit": "within", "count": 2, "unit": "day"},
                    {"func": "exclude-next-checkpoint"},
                    _hit("checkout"),
                ],
            }
        )
    )
    assert (tree["kind"], tree["op"]) == ("logical", "sequence")
    first, time, excluded, last = tree["children"]
    assert (first["child"]["value"], last["child"]["value"]) == ("cart", "checkout")
    assert (time["target_label"], time["op"], time["value"]) == ("days between steps", "within", 2)
    assert (excluded["target_label"], excluded["op"]) == ("next step", "excluded")


def test_sequence_suffix_keeps_its_scope():
    tree = parse_segment_tree(
        _make_segment({"func": "sequence-suffix", "context": "visitors", "stream": [_hit("a")]})
    )
    assert (tree["kind"], tree["context"]) == ("container", "visitors")
    assert tree["child"]["op"] == "sequence-suffix"


@pytest.mark.parametrize(
    ("node", "label", "target"),
    [
        ({"func": "container-restriction", "container": "visits"}, "visits between steps", None),
        ({"func": "container-restriction"}, "containers between steps", None),
        ({"func": "time-restriction"}, "time units between steps", None),
        (
            {"func": "dimension-restriction", "attribute": _PAGE},
            "values of variables/page between steps",
            "variables/page",
        ),
    ],
)
def test_restrictions_between_steps(node, label, target):
    tree = parse_segment_tree(_make_segment({**node, "limit": "after", "count": 3}))
    assert (tree["target_label"], tree["target_id"]) == (label, target)
    assert (tree["op"], tree["value"]) == ("after", 3)


def test_distinct_count_names_its_dimension():
    tree = parse_segment_tree(
        _make_segment(
            {"func": "gt", "num": 2, "val": {"func": "total-distinct", "field": _PAGE}},
        )
    )
    assert tree["target_id"] == "variables/page"
    assert tree["target_label"] == "distinct count of variables/page"
    assert tree["reference_type"] == "dimension"


@pytest.mark.parametrize(
    ("extra", "value"),
    [
        ({"func": "contains-any-of", "list": ["a", "b"]}, ["a", "b"]),
        ({"func": "not-streq", "str": "a"}, "a"),
        (
            {
                "func": "datetime-within",
                "interval-value": {"func": "datetime-interval-ref", "id": "lastWeek"},
            },
            "lastWeek",
        ),
        (
            {
                "func": "datetime-within",
                "interval-value": {"func": "datetime-interval", "interval-expr": "2026/2027"},
            },
            "2026/2027",
        ),
    ],
)
def test_any_comparison_keeps_its_dimension_and_value(extra, value):
    tree = parse_segment_tree(_make_segment({"val": _PAGE, **extra}))
    assert (tree["kind"], tree["op"]) == ("criterion", extra["func"])
    assert (tree["target_id"], tree["value"]) == ("variables/page", value)


@pytest.mark.parametrize("operand", [{"pred": _hit("a")}, {"preds": [_hit("a")]}])
def test_unfamiliar_combinator_keeps_its_name_and_content(operand):
    tree = parse_segment_tree(_make_segment({"func": "at-most-once", **operand}))
    assert (tree["kind"], tree["op"]) == ("logical", "at-most-once")
    assert tree["children"][0]["child"]["value"] == "a"
