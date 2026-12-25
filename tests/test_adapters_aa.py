"""AA adapter contract tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdr_visualizer.adapters.aa import adapt
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.structure_limits import MAX_DEFINITION_NODES, MAX_STRUCTURE_DEPTH
from sdr_visualizer.input.detect import detect_platform
from sdr_visualizer.render.renderer import render

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def messy_aa():
    return json.loads((FIXTURES / "aa_snapshot_messy.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def clean_aa():
    return json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))


def _minimal_aa(**updates):
    snapshot = {"report_suite": {"rsid": "test"}, "dimensions": [], "metrics": []}
    snapshot.update(updates)
    return snapshot


def test_detect_recognizes_aa_snapshot(messy_aa):
    assert detect_platform(messy_aa) == "aa"


def test_detect_recognizes_cja_snapshot():
    cja = json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8"))
    assert detect_platform(cja) == "cja"


def test_aa_adapter_basic_shape(messy_aa):
    impl = adapt(messy_aa)
    assert impl.platform == "aa"
    assert impl.instance_id == "messy.prod"
    assert impl.instance_name == "Messy Production"
    assert impl.adapter_version == "1.0.0"
    assert impl.derived_fields == []  # CJA-only concept


def test_aa_adapter_treats_non_string_snapshot_timestamp_as_missing():
    impl = adapt(_minimal_aa(captured_at=7))

    assert impl.snapshot_taken_at is None


def test_aa_adapter_combines_evars_and_props_into_dimensions(messy_aa):
    impl = adapt(messy_aa)
    evars = [d for d in impl.dimensions if d.id.startswith("variables/evar")]
    props = [d for d in impl.dimensions if d.id.startswith("variables/prop")]
    assert len(evars) == 40
    assert len(props) == 20
    # eVars carry their AA-specific allocation in platform_specific.extra.
    sample = next(d for d in evars if d.id == "variables/evar2")
    assert sample.platform_specific.get("extra", {}).get("allocation") == "most-recent"


def test_aa_adapter_lifts_classifications_to_tags(messy_aa):
    impl = adapt(messy_aa)
    evar1 = next(d for d in impl.dimensions if d.id == "variables/evar1")
    assert "Campaign Metadata" in evar1.tags


def test_aa_adapter_calc_metric_references(messy_aa):
    impl = adapt(messy_aa)
    cm = next(c for c in impl.calculated_metrics if c.id == "cm_conversion_rate")
    assert cm.references == ["metrics/orders", "metrics/visits"]
    assert cm.formula_text.startswith("divide(")


def test_aa_adapter_segment_nesting_depth_and_contexts(messy_aa):
    impl = adapt(messy_aa)
    nested = next(s for s in impl.segments if s.id == "s_returning")
    # Definition nests visitors > visits with a sibling hits container —
    # 3 distinct contexts, deepest container chain = 2.
    assert set(nested.container_types) == {"visitors", "visits", "hits"}
    assert nested.nesting_depth == 2


def test_aa_adapter_dash_descriptions_normalize_to_none():
    snapshot = {
        "report_suite": {"rsid": "test"},
        "dimensions": [{"id": "variables/evar1", "name": "X", "description": "-"}],
        "metrics": [],
    }
    impl = adapt(snapshot)
    assert impl.dimensions[0].description is None


def test_aa_adapter_rejects_snapshot_without_report_suite():
    with pytest.raises(InvalidSnapshotError, match="report_suite"):
        adapt({"dimensions": [], "metrics": []})


def test_aa_adapter_rejects_non_object_snapshot():
    with pytest.raises(InvalidSnapshotError, match="top-level JSON object"):
        adapt(["not", "an", "object"])


def test_aa_adapter_rejects_snapshot_without_rsid():
    with pytest.raises(InvalidSnapshotError, match="rsid"):
        adapt({"report_suite": {}, "dimensions": [], "metrics": []})


def test_aa_adapter_accepts_camel_case_report_suite():
    impl = adapt({"reportSuite": {"RSID": "camel.case"}, "dimensions": [], "metrics": []})

    assert impl.instance_id == "camel.case"
    assert impl.instance_name == "camel.case"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("report_suite", [], "must be an object"),
        ("dimensions", {"not": "a list"}, "dimensions.*must be a list"),
        ("metrics", {"not": "a list"}, "metrics.*must be a list"),
    ],
)
def test_aa_adapter_rejects_malformed_required_sections(field, value, message):
    snapshot = _minimal_aa()
    snapshot[field] = value

    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(snapshot)


def test_aa_clean_has_no_missing_descriptions(clean_aa):
    impl = adapt(clean_aa)
    components = [*impl.metrics, *impl.dimensions]
    assert all(c.description is not None for c in components)


def test_nesting_depth_counts_container_nesting_only():
    snapshot = {
        "report_suite": {"rsid": "test"},
        "segments": [
            {
                "id": "s_one",
                "name": "One container",
                "definition": {
                    "container": {
                        "func": "container",
                        "context": "hits",
                        "pred": {"func": "streq", "str": "x"},
                    }
                },
            },
            {
                "id": "s_zero",
                "name": "No containers",
                "definition": {"func": "streq", "str": "x"},
            },
            {
                "id": "s_two",
                "name": "Nested containers",
                "definition": {
                    "func": "container",
                    "context": "visits",
                    "pred": {
                        "func": "container",
                        "context": "hits",
                        "pred": {"func": "streq", "str": "x"},
                    },
                },
            },
        ],
    }
    impl = adapt(snapshot)
    depths = {s.id: s.nesting_depth for s in impl.segments}
    assert depths == {"s_one": 1, "s_zero": 0, "s_two": 2}


def test_aa_adapter_rejects_snapshot_beyond_structure_depth_budget():
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    snapshot = _minimal_aa()
    snapshot["hostile"] = nested

    with pytest.raises(InvalidSnapshotError, match=r"AA snapshot.*depth"):
        adapt(snapshot)


def test_formula_text_renders_nested_formulas_readably():
    snapshot = {
        "report_suite": {"rsid": "test"},
        "calculated_metrics": [
            {
                "id": "cm_nested",
                "name": "Nested",
                "definition": {
                    "formula": {
                        "func": "divide",
                        "args": [
                            {"func": "add", "args": ["metrics/orders", "metrics/units"]},
                            "metrics/visits",
                        ],
                    }
                },
            }
        ],
    }
    impl = adapt(snapshot)
    cm = impl.calculated_metrics[0]
    assert cm.formula_text == "divide(add(metrics/orders, metrics/units), metrics/visits)"
    assert "{" not in cm.formula_text  # no Python repr leaking to users


def test_classification_without_name_or_id_is_skipped():
    from sdr_visualizer.adapters.aa import _index_classifications

    idx = _index_classifications(
        [
            {"parent": "variables/evar1"},
            {"parent": "variables/evar1", "name": "Campaign"},
        ]
    )
    assert idx == {"variables/evar1": ["Campaign"]}


def test_malformed_and_orphan_classifications_are_ignored():
    impl = adapt(
        _minimal_aa(
            dimensions=[{"id": "variables/evar1"}],
            classifications=[
                "not an object",
                {"name": "No parent"},
                {"parent": "variables/evar1", "id": "classification/campaign"},
            ],
        )
    )

    assert impl.dimensions[0].tags == ["classification/campaign"]


def test_nested_formula_refs_are_unique_and_malformed_nodes_have_readable_text():
    impl = adapt(
        _minimal_aa(
            calculated_metrics=[
                {
                    "id": "cm_nested",
                    "definition": {
                        "formula": {
                            "func": "add",
                            "args": [
                                {},
                                {"func": "wrap", "args": ["variables/evar1"]},
                                "metrics/orders",
                                "metrics/orders",
                                [["ignored"]],
                            ],
                        }
                    },
                }
            ]
        )
    )

    metric = impl.calculated_metrics[0]
    assert metric.references == ["variables/evar1", "metrics/orders"]
    assert metric.formula_text.startswith("add(?, wrap(variables/evar1)")


def test_segment_context_walk_ignores_missing_and_duplicate_contexts():
    impl = adapt(
        _minimal_aa(
            segments=[
                {
                    "id": "segment/context-shapes",
                    "definition": {
                        "nodes": [
                            {"func": "container"},
                            {"func": "container", "context": "hits"},
                            {"func": "container", "context": "hits"},
                        ]
                    },
                }
            ]
        )
    )

    segment = impl.segments[0]
    assert segment.nesting_depth == 1
    assert segment.container_types == ["hits"]


@pytest.mark.parametrize(
    ("field", "records", "message"),
    [
        ("dimensions", [7], "dimension record"),
        ("dimensions", [{}], "dimension record is missing"),
        ("calculated_metrics", [7], "calculated metric"),
        ("calculated_metrics", [{}], "calc metric missing"),
        ("segments", [7], "segment to be an object"),
        ("segments", [{}], "segment missing"),
    ],
)
def test_aa_adapter_rejects_malformed_records(field, records, message):
    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(_minimal_aa(**{field: records}))


# ---------------------------------------------------------------------------
# Fuzz-found regressions: malformed optional fields must degrade gracefully,
# never raise a bare TypeError/ValueError (see tests/test_adapter_fuzz.py).
# ---------------------------------------------------------------------------


def test_truthy_non_list_tags_coerce_to_empty():
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["dimensions"][0]["tags"] = 7  # not a list
    impl = adapt(snap)  # must not raise "'int' object is not iterable"
    assert impl.dimensions[0].tags == []


def test_present_non_list_optional_section_rejected_not_bare_error():
    # _optional_list (vendored from sdr-grader): a null/absent section is [],
    # but a present non-list value is a malformed export -> InvalidSnapshotError,
    # never a bare "'int' object is not iterable". Matches the grader and the
    # CJA adapter's own _section_records.
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"] = 7  # present but not a list
    with pytest.raises(InvalidSnapshotError):
        adapt(snap)


def test_absent_optional_sections_are_empty():
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"] = None
    snap.pop("segments", None)
    impl = adapt(snap)
    assert impl.calculated_metrics == []
    assert impl.segments == []


def test_non_numeric_complexity_score_rejected_as_invalid_not_bare_error():
    # A present-but-unconvertible numeric scalar is a malformed snapshot: it
    # must surface as InvalidSnapshotError (the trend loader skips it; a single
    # snapshot exits 3), never a bare ValueError/TypeError.
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"][0]["complexity_score"] = "high"  # not float()-able
    with pytest.raises(InvalidSnapshotError):
        adapt(snap)


def test_scalar_formula_args_render_without_crashing():
    # Fuzz-found (1.0.1): a calc metric whose definition.formula.args is a
    # truthy scalar (e.g. 7) must not crash formula-tree building during
    # render — render-or-InvalidSnapshotError, never a bare TypeError.
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"][0]["definition"] = {"formula": {"func": "add", "args": 7}}
    html = render(adapt(snap))
    assert "<html" in html.lower()


@pytest.mark.parametrize("section", ["calculated_metrics", "segments"])
def test_aa_definition_budget_is_enforced_before_recursive_summary(section):
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    if section == "calculated_metrics":
        snap[section][0]["definition"] = {"formula": {"func": "add", "args": [0] * 10_000}}
    else:
        snap[section][0]["definition"] = {"children": [0] * 10_000}

    with pytest.raises(InvalidSnapshotError, match="maximum of 10,000 nodes"):
        adapt(snap)


# ---------------------------------------------------------------------------
# sdr-grader parity: stringified JSON tag lists parse.
# ---------------------------------------------------------------------------


def test_stringified_tags_are_parsed_not_dropped():
    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["dimensions"][0]["tags"] = '["x", "y"]'
    impl = adapt(snap)
    assert impl.dimensions[0].tags == ["x", "y"]


def test_tag_objects_render_as_names_with_id_fallback():
    snap = _minimal_aa(
        dimensions=[
            {
                "id": "variables/evar1",
                "tags": [{"id": "tag-1", "name": "Campaign"}, {"id": "tag-2"}, {}],
            }
        ]
    )
    assert adapt(snap).dimensions[0].tags == ["Campaign", "tag-2"]


@pytest.mark.parametrize("tags", ["not json", '{"not": "a list"}'])
def test_invalid_stringified_tags_are_dropped(tags):
    impl = adapt(
        _minimal_aa(dimensions=[{"id": "variables/evar1", "tags": tags, "polarity": "sideways"}])
    )

    assert impl.dimensions[0].tags == []
    assert impl.dimensions[0].polarity is None


@pytest.mark.parametrize(
    "error", [ValueError("integer limit"), RecursionError("decoder recursion")]
)
def test_aa_tag_decoder_resource_errors_are_invalid_snapshot(monkeypatch, error):
    snapshot = _minimal_aa(dimensions=[{"id": "variables/evar1", "tags": '["paid"]'}])

    def fail(_value, **_kwargs):
        raise error

    monkeypatch.setattr("sdr_visualizer.adapters.aa.json.loads", fail)

    with pytest.raises(InvalidSnapshotError, match=r"tag list.*JSON exceeds decoder limits"):
        adapt(snapshot)


def test_aa_encoded_tag_node_budget_accepts_10000_and_rejects_10001():
    def snapshot_with_nodes(node_count):
        encoded = json.dumps([0] * (node_count - 1))
        return _minimal_aa(dimensions=[{"id": "variables/evar1", "tags": encoded}])

    adapt(snapshot_with_nodes(MAX_DEFINITION_NODES))

    with pytest.raises(InvalidSnapshotError, match=r"tag list.*10,000 nodes"):
        adapt(snapshot_with_nodes(MAX_DEFINITION_NODES + 1))


def test_aa_oversized_wrong_shaped_embedded_tags_are_rejected():
    encoded = json.dumps({"values": [0] * (MAX_DEFINITION_NODES - 1)})
    snapshot = _minimal_aa(dimensions=[{"id": "variables/evar1", "tags": encoded}])

    with pytest.raises(InvalidSnapshotError, match=r"tag list.*10,000 nodes"):
        adapt(snapshot)


@pytest.mark.parametrize(
    "snapshot",
    [
        _minimal_aa(dimensions=[{"id": "variables/evar1", "description": "\ud800"}]),
        _minimal_aa(dimensions=[{"id": "variables/evar1", "\udfff": "value"}]),
    ],
)
def test_aa_snapshot_rejects_surrogate_values_and_mapping_keys(snapshot):
    with pytest.raises(InvalidSnapshotError, match=r"AA snapshot.*surrogate"):
        adapt(snapshot)


@pytest.mark.parametrize("tags", ['["\\ud800"]', '{"bad":"\\udfff"}'])
def test_aa_embedded_tags_reject_surrogates_materialized_after_decode(tags):
    snapshot = _minimal_aa(dimensions=[{"id": "variables/evar1", "tags": tags}])

    with pytest.raises(InvalidSnapshotError, match=r"tag list.*surrogate"):
        adapt(snapshot)


def test_valid_polarity_is_normalized_case_insensitively():
    impl = adapt(
        _minimal_aa(metrics=[{"id": "metrics/orders", "polarity": " Positive ", "description": 7}])
    )

    assert impl.metrics[0].polarity == "positive"
    assert impl.metrics[0].description is None


def test_nan_complexity_score_passes_through_adapter_for_renderer_to_reject():
    # Deliberate divergence from sdr-grader: the visualizer passes NaN through
    # so the renderer's allow_nan=False guard rejects the snapshot (audit H2)
    # rather than silently substituting 0.0.
    import math

    snap = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"][0]["complexity_score"] = float("nan")
    impl = adapt(snap)
    assert math.isnan(impl.calculated_metrics[0].complexity_score)


# ---------------------------------------------------------------------------
# Q5 (1.0.0): generator-version compatibility warning helper. Warn-only,
# never refuse. Mirrored to sdr-grader.
# ---------------------------------------------------------------------------


def test_newer_generator_version_warns():
    from sdr_visualizer.adapters.aa import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    msg = generator_version_warning("99.0.0")
    assert msg is not None
    assert TESTED_THROUGH_GENERATOR_VERSION in msg
    assert "99.0.0" in msg


def test_equal_older_or_unparseable_versions_do_not_warn():
    from sdr_visualizer.adapters.aa import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    assert generator_version_warning(TESTED_THROUGH_GENERATOR_VERSION) is None
    assert generator_version_warning("0.0.1") is None
    assert generator_version_warning("unknown") is None
    assert generator_version_warning("") is None
    assert generator_version_warning("3.5.x") is None


def test_tuple_length_mismatch_versions_compare_correctly():
    from sdr_visualizer.adapters.aa import generator_version_warning

    assert generator_version_warning("1.30") is not None
    assert generator_version_warning("1.29") is None
    assert generator_version_warning("1.28") is None
    assert generator_version_warning("1.27") is None
    assert generator_version_warning("1.26") is None
    assert generator_version_warning("1.24") is None


# Mirrors sdr-grader #207: platform_specific["aa_builtin"] marks Adobe's own components.
@pytest.mark.parametrize(
    ("component_id", "builtin"),
    [
        ("variables/evar1", False),
        ("variables/eVar75", False),
        ("variables/evar12.merchandising", False),
        ("variables/prop4", False),
        ("variables/listvariable2", False),
        ("variables/hier3", False),
        # Adobe makes these for every enabled prop and list variable.
        ("variables/entryprop4", False),
        ("variables/exitprop4", False),
        ("variables/entrylistvariable2", False),
        ("variables/exitlistvariable2", False),
        # Numbered IDs that are Adobe's own and not custom slots.
        ("variables/pageeventvar2", True),
        ("variables/ipaddress1", True),
        ("variables/latlon3", True),
        ("variables/entrypage", True),
        ("variables/evar12x", True),
        ("variables/page", True),
        ("variables/eventlist", True),
        ("variables/proposition", True),
        ("variables/daterangeday", True),
    ],
)
def test_aa_adapter_marks_built_in_dimensions(messy_aa, component_id, builtin):
    snapshot = json.loads(json.dumps(messy_aa))
    snapshot["dimensions"] = [{"id": component_id, "name": "A"}]
    assert adapt(snapshot).dimensions[0].platform_specific["aa_builtin"] is builtin


@pytest.mark.parametrize(
    ("component_id", "builtin"),
    [
        ("metrics/event3", False),
        ("metrics/event1000", False),
        # Adobe makes an instances metric for every enabled eVar.
        ("metrics/evar12instances", False),
        ("metrics/pageviews", True),
        ("metrics/latlon1instances", True),
        ("metrics/videoprogress25", True),
        ("metrics/firsttouchchannel.3", True),
    ],
)
def test_aa_adapter_marks_built_in_metrics(messy_aa, component_id, builtin):
    snapshot = json.loads(json.dumps(messy_aa))
    snapshot["metrics"] = [{"id": component_id, "name": "A"}]
    assert adapt(snapshot).metrics[0].platform_specific["aa_builtin"] is builtin


def test_aa_adapter_built_in_mark_ignores_a_key_of_that_name_in_the_snapshot(messy_aa):
    snapshot = json.loads(json.dumps(messy_aa))
    snapshot["dimensions"] = [{"id": "variables/evar1", "name": "A", "aa_builtin": True}]
    assert adapt(snapshot).dimensions[0].platform_specific["aa_builtin"] is False
