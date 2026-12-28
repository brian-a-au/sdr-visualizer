"""Tests for bounded formula-tree analysis."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from sdr_visualizer.adapters.aa import adapt as aa_adapt
from sdr_visualizer.adapters.cja import adapt as cja_adapt
from sdr_visualizer.analysis import formula_tree, segment_tree
from sdr_visualizer.analysis.formula_tree import (
    BINARY_OPS,
    NARY_OPS,
    collect_metric_refs,
    parse_formula_tree,
)
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.models import CalculatedMetric
from sdr_visualizer.core.structure_limits import MAX_STRUCTURE_DEPTH, validate_definition_structure

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def cja_messy():
    return cja_adapt(json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def aa_messy():
    return aa_adapt(json.loads((FIXTURES / "aa_snapshot_messy.json").read_text(encoding="utf-8")))


def _make_metric(formula: dict) -> CalculatedMetric:
    return CalculatedMetric(
        id="cm_test",
        name="Test",
        description=None,
        formula=formula,
        formula_text="",
        attribution_model=None,
        allocation=None,
        complexity_score=0.0,
    )


# ---------------------------------------------------------------------------
# CJA shape
# ---------------------------------------------------------------------------


def test_cja_divide_with_col1_col2():
    cm = _make_metric(
        {
            "func": "divide",
            "col1": {"func": "metric", "name": "metrics/revenue"},
            "col2": {"func": "metric", "name": "metrics/visits"},
        }
    )
    tree = parse_formula_tree(cm)
    assert tree["kind"] == "operation"
    assert tree["op"] == "divide"
    assert len(tree["args"]) == 2
    assert tree["args"][0] == {
        "kind": "metric_ref",
        "metric_id": "metrics/revenue",
        "label": "metrics/revenue",
    }
    assert collect_metric_refs(tree) == ["metrics/revenue", "metrics/visits"]


def test_cja_messy_revenue_per_visit_parses(cja_messy):
    cm = next(c for c in cja_messy.calculated_metrics if c.id.endswith("cm_revenue_per_visit"))
    tree = parse_formula_tree(cm)
    assert tree["op"] == "divide"
    refs = collect_metric_refs(tree)
    assert refs == ["metrics/revenue", "metrics/visits"]


# ---------------------------------------------------------------------------
# AA shape
# ---------------------------------------------------------------------------


def test_aa_divide_with_args_strings():
    cm = _make_metric({"func": "divide", "args": ["metrics/orders", "metrics/visits"]})
    tree = parse_formula_tree(cm)
    assert tree["kind"] == "operation"
    assert tree["op"] == "divide"
    assert collect_metric_refs(tree) == ["metrics/orders", "metrics/visits"]


def test_aa_messy_conversion_rate_parses(aa_messy):
    cm = next(c for c in aa_messy.calculated_metrics if c.id == "cm_conversion_rate")
    tree = parse_formula_tree(cm)
    assert tree["op"] == "divide"
    assert collect_metric_refs(tree) == ["metrics/orders", "metrics/visits"]


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_unknown_func_falls_back_gracefully():
    cm = _make_metric({"func": "exotic-op", "weight": 0.7})
    tree = parse_formula_tree(cm)
    assert tree["kind"] == "unknown"
    assert tree["func"] == "exotic-op"


def test_empty_formula_returns_unknown():
    cm = _make_metric({})
    tree = parse_formula_tree(cm)
    assert tree["kind"] == "unknown"


def test_constants_pass_through():
    cm = _make_metric({"func": "multiply", "args": [{"func": "metric", "name": "metrics/x"}, 100]})
    tree = parse_formula_tree(cm)
    assert tree["args"][1] == {"kind": "constant", "value": 100}


@pytest.mark.parametrize("value", [0, 1.5, "7"])
def test_a_number_node_is_a_constant(value):
    """Adobe writes a static number as a function of its own, with the number in `val`."""
    tree = parse_formula_tree(
        _make_metric({"func": "add", "col1": "metrics/a", "col2": {"func": "number", "val": value}})
    )
    assert tree["args"][1] == {"kind": "constant", "value": value}


def test_bare_references_and_string_literals_are_distinguished():
    ref = parse_formula_tree(_make_metric("variables/evar1"))
    literal = parse_formula_tree(_make_metric("not a reference"))

    assert ref == {
        "kind": "metric_ref",
        "metric_id": "variables/evar1",
        "label": "variables/evar1",
        "reference_type": "dimension",
    }
    assert literal == {"kind": "constant", "value": "not a reference"}


def test_non_mapping_formula_degrades_to_unknown():
    tree = parse_formula_tree(_make_metric(["unexpected", "shape"]))

    assert tree == {"kind": "unknown", "func": None, "raw_keys": []}


def test_segment_scope_and_nary_formula_collect_unique_nested_refs():
    tree = parse_formula_tree(
        _make_metric(
            {
                "func": "segment",
                "name": "segments/qualified",
                "formula": {
                    "func": "sum",
                    "args": ["metrics/orders", "metrics/orders", "metrics/revenue"],
                },
            }
        )
    )

    assert tree["kind"] == "segment_scope"
    assert tree["segment_id"] == "segments/qualified"
    assert tree["child"]["op"] == "sum"
    assert collect_metric_refs(tree) == ["metrics/orders", "metrics/revenue"]


def test_formula_wrapper_unwraps_real_tree():
    tree = parse_formula_tree(
        _make_metric({"formula": {"func": "metric", "name": "metrics/visits"}})
    )

    assert tree["kind"] == "metric_ref"
    assert tree["metric_id"] == "metrics/visits"


@pytest.mark.parametrize("value", [0, 0.0, False, ""])
def test_scoped_constant_does_not_fall_through_to_formula_reference(value):
    tree = parse_formula_tree(
        _make_metric(
            {
                "func": "segment",
                "name": "segments/saved",
                "col": value,
                "formula": {"func": "metric", "name": "metrics/other"},
            }
        )
    )
    assert tree["child"] == {"kind": "constant", "value": value}
    assert collect_metric_refs(tree) == []


@pytest.mark.parametrize("value", [None, {}, []])
def test_empty_scoped_operand_keeps_existing_fallback(value):
    formula = {"func": "segment", "name": "segments/saved", "col": value}
    assert parse_formula_tree(_make_metric(formula))["child"]["kind"] == "unknown"
    formula["formula"] = {"func": "metric", "name": "metrics/other"}
    assert collect_metric_refs(parse_formula_tree(_make_metric(formula))) == ["metrics/other"]


def test_reference_collection_ignores_empty_and_non_mapping_children():
    tree = {
        "kind": "operation",
        "args": [
            None,
            {"kind": "metric_ref", "metric_id": ""},
            {"kind": "metric_ref", "metric_id": "metrics/orders"},
        ],
    }

    assert collect_metric_refs(tree) == ["metrics/orders"]


def test_reference_collection_ignores_unknown_and_empty_segment_nodes():
    assert collect_metric_refs({"kind": "unknown"}) == []
    assert collect_metric_refs({"kind": "segment_scope", "child": None}) == []


def test_every_real_calc_metric_parses(cja_messy, aa_messy):
    for cm in [*cja_messy.calculated_metrics, *aa_messy.calculated_metrics]:
        tree = parse_formula_tree(cm)
        assert tree.get("kind") in {
            "operation",
            "metric_ref",
            "segment_scope",
            "constant",
            "unknown",
        }


# ---------------------------------------------------------------------------
# Fuzz-found regressions: malformed formula shapes must degrade gracefully,
# never raise a bare TypeError (see tests/test_adapter_fuzz.py).
# ---------------------------------------------------------------------------


def test_scalar_formula_args_degrade_to_empty_operation():
    # Fuzz-found (1.0.1): a formula node whose "args" is a scalar must not
    # crash tree building — degrade to an operation with no args, matching
    # _walk's never-raise design.
    tree = parse_formula_tree(_make_metric({"func": "add", "args": 7}))
    assert tree["kind"] == "operation"
    assert tree["args"] == []


def test_direct_formula_tree_rejects_excessive_depth_before_recursive_walk():
    formula = {"func": "metric", "name": "metrics/orders"}
    for _ in range(MAX_STRUCTURE_DEPTH + 1):
        formula = {"formula": formula}

    with pytest.raises(InvalidSnapshotError, match=r"calculated metric formula.*depth"):
        parse_formula_tree(_make_metric(formula))


def test_nested_formula_filters_validate_the_complete_definition_once(monkeypatch):
    validation = Mock(wraps=validate_definition_structure)
    monkeypatch.setattr(formula_tree, "validate_definition_structure", validation)
    monkeypatch.setattr(segment_tree, "validate_definition_structure", validation)
    formula = {
        "func": "add",
        "filters": [{"func": "segment-ref", "id": "segments/outer"}],
        "col1": {
            "func": "metric",
            "name": "metrics/orders",
            "filters": [
                {"context": "visits", "pred": {"func": "segment", "name": "segments/inner"}}
            ],
        },
        "col2": 0,
    }

    tree = parse_formula_tree(_make_metric(formula))

    validation.assert_called_once_with(formula, label="calculated metric formula 'cm_test'")
    assert tree == {
        "kind": "filtered_formula",
        "filters": [{"kind": "segment_ref", "segment_id": "segments/outer"}],
        "child": {
            "kind": "operation",
            "op": "add",
            "args": [
                {
                    "kind": "filtered_formula",
                    "filters": [
                        {
                            "kind": "container",
                            "context": "visits",
                            "child": {"kind": "segment_ref", "segment_id": "segments/inner"},
                        }
                    ],
                    "child": {
                        "kind": "metric_ref",
                        "metric_id": "metrics/orders",
                        "label": "metrics/orders",
                    },
                },
                {"kind": "constant", "value": 0},
            ],
        },
    }


@pytest.mark.parametrize("filters", [None, [], {}, "segments/ignored"])
def test_empty_or_non_list_filters_preserve_the_formula(filters):
    tree = parse_formula_tree(_make_metric({"func": "add", "args": [0], "filters": filters}))

    assert tree == {"kind": "operation", "op": "add", "args": [{"kind": "constant", "value": 0}]}


def test_unknown_and_non_mapping_filters_keep_fallback_nodes():
    tree = parse_formula_tree(
        _make_metric({"func": "add", "args": [], "filters": [None, {"func": "future", "x": 1}]})
    )

    assert tree == {
        "kind": "filtered_formula",
        "child": {"kind": "operation", "op": "add", "args": []},
        "filters": [
            {"kind": "unknown", "func": None, "raw_keys": []},
            {"kind": "unknown", "func": "future", "raw_keys": ["func", "x"]},
        ],
    }


@pytest.mark.parametrize("func", [[], {}, ["divide"], {"func": "divide"}, 7, True])
def test_non_string_func_degrades_to_unknown(func):
    tree = parse_formula_tree(_make_metric({"func": func, "col1": "metrics/a"}))
    assert tree == {"kind": "unknown", "func": None, "raw_keys": ["col1", "func"]}


@pytest.mark.parametrize("bad", [{"x": "metrics/a"}, ["metrics/a"], 12345, True])
def test_non_string_ids_and_labels_never_reach_tree(bad):
    formula = {
        "func": "add",
        "args": [
            {"func": "metric", "name": bad},
            {"func": "attr", "name": bad},
            {"func": "segment-ref", "id": bad},
            {"func": "segment", "name": bad, "col": "metrics/b"},
        ],
    }
    metric, dimension, ref, scope = parse_formula_tree(_make_metric(formula))["args"]
    assert metric == {"kind": "metric_ref", "metric_id": "", "label": ""}
    assert dimension == {
        "kind": "metric_ref",
        "metric_id": "",
        "label": "",
        "reference_type": "dimension",
    }
    assert ref == {"kind": "segment_ref", "segment_id": ""}
    assert scope["segment_id"] == ""
    assert scope["child"]["metric_id"] == "metrics/b"


_ORDERS = {"func": "metric", "name": "metrics/orders"}


@pytest.mark.parametrize("key", ["col", "metric"])
def test_single_operand_functions_keep_their_metric(key):
    tree = parse_formula_tree(_make_metric({"func": "median", key: _ORDERS}))
    assert tree["op"] == "median"
    assert [arg["metric_id"] for arg in tree["args"]] == ["metrics/orders"]


def test_function_without_an_operand_has_no_arguments():
    assert parse_formula_tree(_make_metric({"func": "median", "col": {}}))["args"] == []


@pytest.mark.parametrize(
    "formula",
    [
        {"func": "segment", "name": "s_1", "col": _ORDERS},
        {"func": "segment", "id": "s_1", "col": _ORDERS},
        {"func": "segment", "segment_id": "s_1", "metric": _ORDERS},
        {"func": "segment", "name": "s_1", "id": "other", "formula": _ORDERS},
    ],
)
def test_segment_scope_reads_every_known_shape(formula):
    tree = parse_formula_tree(_make_metric(formula))
    assert tree["segment_id"] == "s_1"
    assert tree["child"]["metric_id"] == "metrics/orders"


_VISITS = {"func": "metric", "name": "metrics/visits"}


def test_condition_keeps_every_branch_in_reading_order():
    tree = parse_formula_tree(
        _make_metric(
            {
                "else": 0,
                "func": "if",
                "then": _ORDERS,
                "cond": {"func": "le", "col2": 5, "col1": _VISITS, "description": "x"},
            }
        )
    )
    assert (tree["op"], tree["arg_names"]) == ("if", ["cond", "then", "else"])
    condition, then, other = tree["args"]
    assert condition["op"] == "le"
    assert condition["args"][0]["metric_id"] == "metrics/visits"
    assert condition["args"][1] == {"kind": "constant", "value": 5}
    assert "arg_names" not in condition
    assert then["metric_id"] == "metrics/orders"
    assert other == {"kind": "constant", "value": 0}


@pytest.mark.parametrize(
    ("node", "refs"),
    [
        ({"func": "sqrt", "col": _ORDERS}, ["metrics/orders"]),
        ({"func": "pow", "col1": _ORDERS, "col2": 2}, ["metrics/orders"]),
        ({"func": "row-sum", "cols": [_ORDERS, _VISITS]}, ["metrics/orders", "metrics/visits"]),
        ({"func": "dedup-sum", "metric": _ORDERS}, ["metrics/orders"]),
        (
            {"func": "count-distinct-metric", "field": {"func": "attr", "name": "variables/page"}},
            ["variables/page"],
        ),
    ],
)
def test_every_function_keeps_its_operands(node, refs):
    tree = parse_formula_tree(_make_metric(node))
    assert (tree["kind"], tree["op"]) == ("operation", node["func"])
    assert collect_metric_refs(tree) == refs
    assert "arg_names" not in tree


def test_function_settings_are_kept():
    tree = parse_formula_tree(
        _make_metric({"func": "cumul", "n": 7, "col": _ORDERS, "description": "note"})
    )
    assert tree["options"] == {"n": 7}
    tree = parse_formula_tree(
        _make_metric({"func": "lift", "control": "A", "success-metric": _ORDERS})
    )
    assert (tree["options"], tree["arg_names"]) == ({"control": "A"}, ["success metric"])
    tree = parse_formula_tree(_make_metric({"func": "mean", "col": _ORDERS, "include-zeros": True}))
    assert tree["options"] == {"include-zeros": True}


def test_function_without_operands_and_plain_formula():
    tree = parse_formula_tree(_make_metric({"func": "count-rows", "description": "x"}))
    assert tree == {"kind": "operation", "op": "count-rows", "args": []}
    tree = parse_formula_tree(_make_metric({"func": "calc-metric", "formula": 100}))
    assert tree == {"kind": "constant", "value": 100}


def test_metric_keeps_its_attribution_model():
    model = {"func": "allocation-lastTouch", "expiration": {"context": "sessions"}}
    tree = parse_formula_tree(
        _make_metric(
            {"func": "add", "col1": {**_ORDERS, "allocation-model": model}, "col2": _VISITS}
        )
    )
    assert [arg.get("attribution") for arg in tree["args"]] == ["lastTouch (sessions)", None]
    plain = {**_ORDERS, "allocation-model": {"func": "allocation-instance"}}
    assert parse_formula_tree(_make_metric(plain))["attribution"] == "instance"


@pytest.mark.parametrize("zero", [0, 0.0, "0"])
@pytest.mark.parametrize("key", ["col", "col1", "col2", "args"])
@pytest.mark.parametrize(
    "func", sorted({"segment", "visualization-group", "negate", *BINARY_OPS, *NARY_OPS})
)
def test_zero_is_an_operand_of_every_function(func, key, zero):
    """`value or default` reads 0 as missing, and the formula then loses an operand."""

    def tree(value):
        node = {"func": func, "name": "s_1", key: [value] if key == "args" else value}
        return parse_formula_tree(_make_metric(node))

    if tree(7) != tree(8):
        assert repr(zero) in repr(tree(zero)), "the constant is not shown"
