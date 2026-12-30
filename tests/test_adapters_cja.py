"""CJA adapter tests.

Round-trip every field, segment depth and
calc metric complexity computed correctly, references extracted. The messy
fixture encodes specific known counts (487 components, 89 missing
descriptions, 4 deep segments, 7 near-duplicate revenue calc metrics) — those
numbers are part of the test contract.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdr_visualizer.adapters import cja
from sdr_visualizer.adapters.cja import adapt
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.models import CalculatedMetric, Component, Implementation, Segment
from sdr_visualizer.core.structure_limits import MAX_DEFINITION_NODES, MAX_STRUCTURE_DEPTH

FIXTURES = Path(__file__).parent / "fixtures"
MESSY_PATH = FIXTURES / "cja_snapshot_messy.json"
CLEAN_PATH = FIXTURES / "cja_snapshot_clean.json"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def messy_snapshot() -> dict:
    return json.loads(MESSY_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def clean_snapshot() -> dict:
    return json.loads(CLEAN_PATH.read_text(encoding="utf-8"))


def _minimal_cja(**updates):
    snapshot = {"metadata": {"Data View ID": "dv_test"}, "metrics": [], "dimensions": []}
    snapshot.update(updates)
    return snapshot


@pytest.fixture(scope="module")
def messy_impl(messy_snapshot) -> Implementation:
    return adapt(messy_snapshot, source=str(MESSY_PATH))


@pytest.fixture(scope="module")
def clean_impl(clean_snapshot) -> Implementation:
    return adapt(clean_snapshot, source=str(CLEAN_PATH))


# ---------------------------------------------------------------------------
# Top-level Implementation shape
# ---------------------------------------------------------------------------


def test_messy_implementation_metadata(messy_impl: Implementation) -> None:
    assert messy_impl.platform == "cja"
    assert messy_impl.instance_id == "dv_messy_prod_web"
    assert messy_impl.instance_name == "Production Web Analytics"
    assert messy_impl.adapter_version == "3.5.17"
    assert messy_impl.snapshot_source.endswith("cja_snapshot_messy.json")
    assert messy_impl.snapshot_taken_at == "2026-04-25 09:14:00"
    assert isinstance(messy_impl.raw, dict) and "metadata" in messy_impl.raw


def test_cja_adapter_treats_non_string_snapshot_timestamp_as_missing() -> None:
    snapshot = _minimal_cja(metadata={"Data View ID": "dv_test", "Generation Timestamp": 7})

    assert adapt(snapshot).snapshot_taken_at is None


def test_messy_total_components_is_520(messy_impl: Implementation) -> None:
    assert len(messy_impl.metrics) == 175
    assert len(messy_impl.dimensions) == 203
    assert len(messy_impl.derived_fields) == 142
    total = len(messy_impl.metrics) + len(messy_impl.dimensions) + len(messy_impl.derived_fields)
    assert total == 520


def test_messy_missing_descriptions_total_89(messy_impl: Implementation) -> None:
    """Adapter must surface missing descriptions; cja_auto_sdr writes '-' for them."""
    components = [*messy_impl.metrics, *messy_impl.dimensions, *messy_impl.derived_fields]
    missing = [c for c in components if c.description is None]
    assert len(missing) == 89
    metrics_missing = sum(1 for c in messy_impl.metrics if c.description is None)
    dims_missing = sum(1 for c in messy_impl.dimensions if c.description is None)
    derived_missing = sum(1 for c in messy_impl.derived_fields if c.description is None)
    assert metrics_missing == 38
    assert dims_missing == 51
    assert derived_missing == 0


# ---------------------------------------------------------------------------
# Component round-trip
# ---------------------------------------------------------------------------


def test_metric_record_round_trips(messy_impl: Implementation) -> None:
    """Spot-check both the integer and currency code paths.

    Builder rule: idx %% 3 == 0 -> currency/decimal, else int/integer.
    """
    int_metric = next(m for m in messy_impl.metrics if m.id == "metrics/cm_metric_001")
    assert isinstance(int_metric, Component)
    assert int_metric.component_type == "metric"
    assert int_metric.name == "Metric 001"
    assert int_metric.description is None
    assert int_metric.data_type == "integer"
    assert int_metric.created_at == "2025-09-01T00:00:00Z"
    assert int_metric.modified_at == "2025-09-01T00:00:00Z"
    assert int_metric.owner.endswith("@example.com")
    assert int_metric.platform_specific.get("precision") == 0

    currency_metric = next(m for m in messy_impl.metrics if m.id == "metrics/cm_metric_003")
    assert currency_metric.data_type == "decimal"
    assert currency_metric.platform_specific.get("precision") == 2


def test_dimension_record_round_trips(messy_impl: Implementation) -> None:
    dim = next(d for d in messy_impl.dimensions if d.id == "variables/evar1")
    assert dim.component_type == "dimension"
    assert dim.name == "Dimension 001"
    assert dim.description is None
    assert dim.data_type == "string"


def test_derived_field_round_trips(messy_impl: Implementation) -> None:
    derived = next(d for d in messy_impl.derived_fields if d.id == "derived/df_field_001")
    assert derived.component_type == "derived_field"
    assert derived.name == "Derived Field 001"
    assert derived.description == "Auto-generated derived field 001."
    assert derived.platform_specific.get("schema_field_count") == 2


def test_components_with_descriptions_keep_them(messy_impl: Implementation) -> None:
    documented = next(m for m in messy_impl.metrics if m.id == "metrics/cm_metric_039")
    assert documented.description == "Auto-generated metric 039."


def test_dash_descriptions_normalize_to_none(messy_impl: Implementation) -> None:
    """cja_auto_sdr emits '-' for missing descriptions; adapter must coerce to None."""
    no_desc_metric = next(m for m in messy_impl.metrics if m.description is None)
    raw = next(m for m in messy_impl.raw["metrics"] if m["id"] == no_desc_metric.id)
    assert raw["description"] == "-"


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def test_messy_has_25_segments_with_4_deep(messy_impl: Implementation) -> None:
    assert len(messy_impl.segments) == 25
    deep = [s for s in messy_impl.segments if s.nesting_depth >= 5]
    depths = sorted([s.nesting_depth for s in deep], reverse=True)
    assert depths == [8, 6, 6, 5]


def test_segment_container_types_extracted_from_definition(messy_impl: Implementation) -> None:
    """Adapter walks definition_json for distinct container contexts."""
    seg = next(s for s in messy_impl.segments if s.id == "segments/seg_qualified_lead_v3")
    assert isinstance(seg, Segment)
    # Three distinct contexts present in the nested definition.
    assert set(seg.container_types) == {"event", "session", "person"}
    assert seg.nesting_depth == 8


def test_segment_references_combined_from_three_lists(messy_impl: Implementation) -> None:
    seg = next(s for s in messy_impl.segments if s.id == "segments/seg_qualified_lead_v3")
    # Adapter merges dimension_references + metric_references + other_segment_references.
    assert "variables/evar1" in seg.references
    assert "metrics/cm_metric_001" in seg.references


def test_shallow_segment_falls_back_to_declared_container_when_no_nested(
    messy_impl: Implementation,
) -> None:
    # The shallow segments do contain a container in their definition; this also
    # exercises that the walk finds it correctly.
    seg = next(s for s in messy_impl.segments if s.id == "segments/seg_simple_001")
    assert seg.container_types == ["event"]
    assert seg.nesting_depth == 2


# ---------------------------------------------------------------------------
# Calculated metrics
# ---------------------------------------------------------------------------


def test_messy_has_30_calc_metrics(messy_impl: Implementation) -> None:
    assert len(messy_impl.calculated_metrics) == 30


def test_seven_near_duplicate_revenue_calc_metrics(messy_impl: Implementation) -> None:
    near_dups = [
        cm for cm in messy_impl.calculated_metrics if cm.formula_text == "Revenue / Visits"
    ]
    assert len(near_dups) == 7
    assert all(set(cm.references) == {"metrics/revenue", "metrics/visits"} for cm in near_dups)


def test_calc_metric_round_trip(messy_impl: Implementation) -> None:
    cm = next(
        c for c in messy_impl.calculated_metrics if c.id == "calculatedMetrics/cm_revenue_per_visit"
    )
    assert isinstance(cm, CalculatedMetric)
    assert cm.complexity_score == 42.0
    assert cm.formula_text == "Revenue / Visits"
    assert cm.references == ["metrics/revenue", "metrics/visits"]
    assert cm.formula["func"] == "divide"  # parsed from definition_json string
    assert cm.owner == "r.kim@example.com"


def test_calc_metric_distinct_complexity_preserved(messy_impl: Implementation) -> None:
    distinct = next(
        c for c in messy_impl.calculated_metrics if c.id == "calculatedMetrics/cm_orders_per_visit"
    )
    assert distinct.complexity_score == 25.0
    assert distinct.formula_text == "Orders / Visits"


# ---------------------------------------------------------------------------
# Clean snapshot
# ---------------------------------------------------------------------------


def test_clean_implementation_basic_shape(clean_impl: Implementation) -> None:
    assert clean_impl.platform == "cja"
    assert clean_impl.instance_id == "dv_clean_prod_web"
    assert len(clean_impl.metrics) == 12
    assert len(clean_impl.dimensions) == 18
    assert len(clean_impl.derived_fields) == 10
    assert len(clean_impl.segments) == 8
    assert len(clean_impl.calculated_metrics) == 5


def test_clean_snapshot_has_no_missing_descriptions(clean_impl: Implementation) -> None:
    components = [*clean_impl.metrics, *clean_impl.dimensions, *clean_impl.derived_fields]
    assert all(c.description is not None for c in components)
    assert all(s.description is not None for s in clean_impl.segments)
    assert all(cm.description is not None for cm in clean_impl.calculated_metrics)


def test_clean_segments_are_shallow(clean_impl: Implementation) -> None:
    assert all(s.nesting_depth <= 2 for s in clean_impl.segments)


def test_clean_calc_metrics_are_distinct(clean_impl: Implementation) -> None:
    formula_summaries = [cm.formula_text for cm in clean_impl.calculated_metrics]
    assert len(set(formula_summaries)) == len(formula_summaries)


# ---------------------------------------------------------------------------
# Validation failures
# ---------------------------------------------------------------------------


def test_adapt_rejects_non_dict() -> None:
    with pytest.raises(InvalidSnapshotError, match="top-level JSON object"):
        adapt(["not a dict"])  # type: ignore[arg-type]


def test_adapt_rejects_snapshot_missing_metadata() -> None:
    with pytest.raises(InvalidSnapshotError, match="metadata"):
        adapt({"metrics": [], "dimensions": []})


def test_adapt_rejects_snapshot_without_data_view_id() -> None:
    with pytest.raises(InvalidSnapshotError, match="Data View ID"):
        adapt({"metadata": {"Tool Version": "1"}, "metrics": [], "dimensions": []})


def test_adapt_rejects_non_list_metrics() -> None:
    with pytest.raises(InvalidSnapshotError, match="metrics"):
        adapt(
            {
                "metadata": {"Data View ID": "dv_x"},
                "metrics": {"not": "a list"},
                "dimensions": [],
            }
        )


def _status_row(status: str) -> list[dict]:
    """The one row that cja_auto_sdr writes for an inventory without records."""
    return [{"Status": status, "Data View ID": "dv1", "Note": "see logs"}]


@pytest.mark.parametrize(
    ("section", "key"),
    [("segments", "segments"), ("calculated_metrics", "metrics"), ("derived_fields", "fields")],
)
def test_an_inventory_that_could_not_be_fetched_is_named_and_not_read_as_a_record(section, key):
    impl = adapt(_minimal_cja(**{section: {key: _status_row("X inventory unavailable")}}))
    assert getattr(impl, section) == []
    assert impl.not_fetched == (section,)


def test_a_status_row_of_an_empty_inventory_is_no_failure():
    impl = adapt(_minimal_cja(segments={"segments": _status_row("No segments found")}))
    assert (impl.segments, impl.not_fetched) == ([], ())


def test_not_fetched_come_in_one_order_and_are_empty_by_default():
    row = _status_row("X inventory unavailable")
    impl = adapt(_minimal_cja(segments={"segments": row}, derived_fields={"fields": row}))
    assert impl.not_fetched == ("derived_fields", "segments")
    assert adapt(_minimal_cja()).not_fetched == ()


def _coverage(**states) -> dict:
    return {"families": [{"family": name, "state": state} for name, state in states.items()]}


def test_coverage_names_metrics_and_dimensions_that_could_not_be_fetched():
    """cja_auto_sdr writes such an export with --allow-partial."""
    coverage = _coverage(metrics="failed", dimensions="failed", segments="not_requested")
    assert adapt(_minimal_cja(coverage=coverage)).not_fetched == ("metrics", "dimensions")


@pytest.mark.parametrize("state", ["excluded", "collected_empty", "x", None, ["failed"]])
def test_no_other_state_is_a_failed_fetch(state):
    assert adapt(_minimal_cja(coverage=_coverage(metrics=state))).not_fetched == ()


@pytest.mark.parametrize(
    "junk", [None, 1, "x", [], {"families": None}, {"families": [None, 1, {}, {"family": []}]}]
)
def test_unreadable_coverage_says_nothing(junk):
    assert adapt(_minimal_cja(coverage=junk)).not_fetched == ()


def test_components_that_are_there_were_fetched():
    metrics = [{"id": "metrics/a"}]
    impl = adapt(_minimal_cja(metrics=metrics, coverage=_coverage(metrics="failed")))
    assert impl.not_fetched == ()


def test_a_record_without_an_id_is_still_rejected():
    for record in (
        {"Status": "x"},
        {"Status": "x", "Data View ID": "dv1", "Note": "n", "name": "S"},
    ):
        with pytest.raises(InvalidSnapshotError, match="missing 'segment_id'"):
            adapt(_minimal_cja(segments={"segments": [record]}))


def test_absent_optional_sections_are_empty():
    impl = adapt(_minimal_cja(derived_fields=None, calculated_metrics=None, segments=None))

    assert impl.derived_fields == []
    assert impl.calculated_metrics == []
    assert impl.segments == []


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("derived_fields", {"fields": {}}, "section 'fields' must be a list"),
        ("segments", 7, "section must be object or list"),
    ],
)
def test_optional_sections_reject_malformed_shapes(field, value, message):
    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(_minimal_cja(**{field: value}))


def test_optional_section_without_records_is_empty():
    impl = adapt(_minimal_cja(calculated_metrics={"summary": {"count": 0}}))

    assert impl.calculated_metrics == []


@pytest.mark.parametrize(
    ("field", "section", "message"),
    [
        ("metrics", [7], "metric record"),
        ("metrics", [{}], "metric record is missing"),
        ("derived_fields", {"fields": [7]}, "derived field record"),
        ("derived_fields", {"fields": [{}]}, "derived field record is missing"),
        ("calculated_metrics", {"metrics": [7]}, "calculated metric record"),
        ("calculated_metrics", {"metrics": [{}]}, "calculated metric record is missing"),
        ("segments", {"segments": [7]}, "segment record"),
        ("segments", {"segments": [{}]}, "segment record is missing"),
    ],
)
def test_cja_adapter_rejects_malformed_records(field, section, message):
    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(_minimal_cja(**{field: section}))


def test_bare_calc_section_and_nested_attribution_are_normalized():
    impl = adapt(
        _minimal_cja(
            calculated_metrics=[
                {
                    "metric_id": "cm_nested",
                    "definition_json": {"func": {"model": "last_touch", "allocation": "recent"}},
                    "metric_references": "not json",
                    "segment_references": '{"not": "a list"}',
                }
            ]
        )
    )

    metric = impl.calculated_metrics[0]
    assert metric.attribution_model == "last_touch"
    assert metric.allocation == "recent"
    assert metric.references == []


def test_segment_definition_walks_list_contexts_and_deduplicates():
    impl = adapt(
        _minimal_cja(
            segments={
                "segments": [
                    {
                        "segment_id": "segments/list-contexts",
                        "definition_json": {
                            "nodes": [
                                {"func": "container", "context": "event"},
                                {"func": "container", "context": "event"},
                            ]
                        },
                        "container_type": "fallback",
                    }
                ]
            }
        )
    )

    assert impl.segments[0].container_types == ["event"]


def test_invalid_definition_json_degrades_to_empty_definition():
    impl = adapt(
        _minimal_cja(
            calculated_metrics={
                "metrics": [{"metric_id": "cm_invalid", "definition_json": "not json"}]
            }
        )
    )

    assert impl.calculated_metrics[0].formula == {}


def test_missing_definition_json_defaults_to_empty_definition():
    impl = adapt(_minimal_cja(calculated_metrics={"metrics": [{"metric_id": "cm_missing"}]}))

    assert impl.calculated_metrics[0].formula == {}


def test_scalar_definition_uses_declared_segment_container_fallback():
    impl = adapt(
        _minimal_cja(
            segments={
                "segments": [
                    {
                        "segment_id": "segments/fallback",
                        "definition_json": 7,
                        "container_type": "session",
                    }
                ]
            }
        )
    )

    assert impl.segments[0].definition == {}
    assert impl.segments[0].container_types == ["session"]


def test_null_reference_keys_parse_as_empty():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"]["metrics"][0]["metric_references"] = None
    snap["calculated_metrics"]["metrics"][0]["segment_references"] = None
    snap["segments"]["segments"][0]["dimension_references"] = None
    snap["segments"]["segments"][0]["metric_references"] = None
    snap["segments"]["segments"][0]["other_segment_references"] = None
    impl = adapt(snap)  # must not raise TypeError
    assert impl.calculated_metrics[0].references == []
    assert impl.segments[0].references == []


# ---------------------------------------------------------------------------
# Fuzz-found regressions: malformed optional fields must degrade gracefully,
# never raise a bare TypeError/ValueError (see tests/test_adapter_fuzz.py).
# ---------------------------------------------------------------------------


def test_truthy_non_list_tags_coerce_to_empty():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["metrics"][0]["tags"] = 7  # not a list
    impl = adapt(snap)  # must not raise "'int' object is not iterable"
    assert impl.metrics[0].tags == []


def test_truthy_non_list_reference_fields_coerce_to_empty():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    # Every reference sub-field on the record made a truthy non-list: each is
    # dropped rather than crashing the *-unpack, so the merged list is empty.
    snap["calculated_metrics"]["metrics"][0]["metric_references"] = 7
    snap["calculated_metrics"]["metrics"][0]["segment_references"] = 7
    snap["segments"]["segments"][0]["dimension_references"] = 7
    snap["segments"]["segments"][0]["metric_references"] = 7
    snap["segments"]["segments"][0]["other_segment_references"] = 7
    impl = adapt(snap)  # must not raise "Value after * must be an iterable"
    assert impl.calculated_metrics[0].references == []
    assert impl.segments[0].references == []


def test_non_numeric_nesting_depth_rejected_as_invalid_not_bare_error():
    # A present-but-unconvertible numeric scalar is a malformed snapshot: it
    # must surface as InvalidSnapshotError (the trend loader skips it; a single
    # snapshot exits 3), never a bare ValueError/TypeError.
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["segments"]["segments"][0]["nesting_depth"] = "deep"  # not int()-able
    with pytest.raises(InvalidSnapshotError):
        adapt(snap)


def test_non_numeric_complexity_score_rejected_as_invalid_not_bare_error():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"]["metrics"][0]["complexity_score"] = "high"  # not float()-able
    with pytest.raises(InvalidSnapshotError):
        adapt(snap)


def test_falsy_numeric_scalars_still_default():
    # Falsy values keep the old `value or 0` default — only truthy garbage raises.
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["segments"]["segments"][0]["nesting_depth"] = ""
    snap["calculated_metrics"]["metrics"][0]["complexity_score"] = None
    impl = adapt(snap)
    assert impl.segments[0].nesting_depth == 0
    assert impl.calculated_metrics[0].complexity_score == 0.0


def test_cja_adapter_rejects_snapshot_beyond_structure_depth_budget():
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    snapshot = _minimal_cja(hostile=nested)

    with pytest.raises(InvalidSnapshotError, match=r"CJA snapshot.*depth"):
        adapt(snapshot)


def test_cja_decoded_definition_node_budget_boundary():
    def snapshot_with_args(count):
        return _minimal_cja(
            calculated_metrics={
                "metrics": [
                    {
                        "metric_id": "cm/budget",
                        "definition_json": json.dumps({"func": "sum", "args": [0] * count}),
                    }
                ]
            }
        )

    # dict + func scalar + args list + scalar items = MAX_DEFINITION_NODES
    adapt(snapshot_with_args(MAX_DEFINITION_NODES - 3))

    with pytest.raises(InvalidSnapshotError, match=r"calculated metric definition.*10,000 nodes"):
        adapt(snapshot_with_args(MAX_DEFINITION_NODES - 2))


def test_cja_definition_json_recursion_error_is_invalid_snapshot(monkeypatch):
    snapshot = _minimal_cja(
        calculated_metrics={
            "metrics": [{"metric_id": "cm/deep", "definition_json": '{"func":"sum"}'}]
        }
    )

    def recurse(_value, **_kwargs):
        raise RecursionError("decoder recursion")

    monkeypatch.setattr("sdr_visualizer.adapters.cja.json.loads", recurse)

    with pytest.raises(InvalidSnapshotError, match=r"definition.*JSON exceeds decoder limits"):
        adapt(snapshot)


@pytest.mark.parametrize(
    "error", [ValueError("integer limit"), RecursionError("decoder recursion")]
)
def test_cja_definition_json_decoder_resource_errors_are_invalid_snapshot(monkeypatch, error):
    snapshot = _minimal_cja(
        calculated_metrics={
            "metrics": [{"metric_id": "cm/deep", "definition_json": '{"func":"sum"}'}]
        }
    )

    def fail(_value, **_kwargs):
        raise error

    monkeypatch.setattr("sdr_visualizer.adapters.cja.json.loads", fail)

    with pytest.raises(InvalidSnapshotError, match=r"definition.*JSON exceeds decoder limits"):
        adapt(snapshot)


@pytest.mark.parametrize(
    "snapshot",
    [
        _minimal_cja(metrics=[{"id": "metrics/orders", "description": "\ud800"}]),
        _minimal_cja(metrics=[{"id": "metrics/orders", "\udfff": "value"}]),
    ],
)
def test_cja_snapshot_rejects_surrogate_values_and_mapping_keys(snapshot):
    with pytest.raises(InvalidSnapshotError, match=r"CJA snapshot.*surrogate"):
        adapt(snapshot)


@pytest.mark.parametrize(
    "snapshot",
    [
        _minimal_cja(metrics=[{"id": "metrics/orders", "tags": '["\\ud800"]'}]),
        _minimal_cja(
            calculated_metrics={
                "metrics": [
                    {
                        "metric_id": "cm/orders",
                        "definition_json": {},
                        "metric_references": '["\\udfff"]',
                    }
                ]
            }
        ),
        _minimal_cja(
            calculated_metrics={
                "metrics": [
                    {
                        "metric_id": "cm/orders",
                        "definition_json": '{"\\ud800":"value"}',
                    }
                ]
            }
        ),
        _minimal_cja(metrics=[{"id": "metrics/orders", "tags": '{"bad":"\\ud800"}'}]),
        _minimal_cja(
            calculated_metrics={
                "metrics": [
                    {
                        "metric_id": "cm/orders",
                        "definition_json": {},
                        "metric_references": '{"bad":"\\udfff"}',
                    }
                ]
            }
        ),
        _minimal_cja(
            calculated_metrics={
                "metrics": [
                    {
                        "metric_id": "cm/orders",
                        "definition_json": '"\\ud800"',
                    }
                ]
            }
        ),
    ],
)
def test_cja_embedded_json_rejects_surrogates_materialized_after_decode(snapshot):
    with pytest.raises(InvalidSnapshotError, match=r"surrogate"):
        adapt(snapshot)


@pytest.mark.parametrize(
    ("field", "snapshot"),
    [
        ("tag list", _minimal_cja(metrics=[{"id": "metrics/orders", "tags": '["paid"]'}])),
        (
            "reference list",
            _minimal_cja(
                calculated_metrics={
                    "metrics": [
                        {
                            "metric_id": "cm/orders",
                            "definition_json": {},
                            "metric_references": '["metrics/orders"]',
                        }
                    ]
                }
            ),
        ),
    ],
)
@pytest.mark.parametrize(
    "error", [ValueError("integer limit"), RecursionError("decoder recursion")]
)
def test_cja_embedded_list_decoder_resource_errors_are_invalid_snapshot(
    monkeypatch, field, snapshot, error
):
    def fail(_value, **_kwargs):
        raise error

    monkeypatch.setattr("sdr_visualizer.adapters.cja.json.loads", fail)

    with pytest.raises(InvalidSnapshotError, match=rf"{field}.*JSON exceeds decoder limits"):
        adapt(snapshot)


def _cja_snapshot_with_encoded_nodes(field: str, node_count: int):
    encoded = json.dumps([0] * (node_count - 1))
    if field == "tag list":
        return _minimal_cja(metrics=[{"id": "metrics/orders", "tags": encoded}])
    return _minimal_cja(
        calculated_metrics={
            "metrics": [
                {
                    "metric_id": "cm/orders",
                    "definition_json": {},
                    "metric_references": encoded,
                }
            ]
        }
    )


@pytest.mark.parametrize("field", ["tag list", "reference list"])
def test_cja_encoded_list_node_budget_accepts_10000_and_rejects_10001(field):
    adapt(_cja_snapshot_with_encoded_nodes(field, MAX_DEFINITION_NODES))

    with pytest.raises(InvalidSnapshotError, match=rf"{field}.*10,000 nodes"):
        adapt(_cja_snapshot_with_encoded_nodes(field, MAX_DEFINITION_NODES + 1))


@pytest.mark.parametrize(
    ("field", "snapshot"),
    [
        (
            "tag list",
            _minimal_cja(
                metrics=[
                    {
                        "id": "metrics/orders",
                        "tags": json.dumps({"values": [0] * (MAX_DEFINITION_NODES - 1)}),
                    }
                ]
            ),
        ),
        (
            "reference list",
            _minimal_cja(
                calculated_metrics={
                    "metrics": [
                        {
                            "metric_id": "cm/orders",
                            "definition_json": {},
                            "metric_references": json.dumps(
                                {"values": [0] * (MAX_DEFINITION_NODES - 1)}
                            ),
                        }
                    ]
                }
            ),
        ),
    ],
)
def test_cja_oversized_wrong_shaped_embedded_lists_are_rejected(field, snapshot):
    with pytest.raises(InvalidSnapshotError, match=rf"{field}.*10,000 nodes"):
        adapt(snapshot)


# ---------------------------------------------------------------------------
# sdr-grader parity: cja_auto_sdr ships tags/refs as JSON-encoded list strings.
# Match the grader's _parse_tag_list / _parse_ref_list behavior.
# ---------------------------------------------------------------------------


def test_stringified_tags_are_parsed_not_dropped():
    # A JSON-encoded list string must parse to real tags, not iterate as chars
    # (the old `list(... or [])` bug) and not silently drop to [].
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["metrics"][0]["tags"] = '["campaign", "paid"]'
    impl = adapt(snap)
    assert impl.metrics[0].tags == ["campaign", "paid"]


@pytest.mark.parametrize(
    "tags",
    [
        [{"id": "tag-1", "name": "Geography", "createdBy": "user"}],
        '[{"id":"tag-1","name":"Geography","createdBy":"user"}]',
    ],
)
def test_tag_objects_render_as_names(tags):
    impl = adapt(_minimal_cja(metrics=[{"id": "metrics/orders", "tags": tags}]))
    assert impl.metrics[0].tags == ["Geography"]


def test_invalid_stringified_tags_and_polarity_are_dropped():
    impl = adapt(
        _minimal_cja(
            metrics=[
                {"id": "metrics/invalid-json", "tags": "not json", "polarity": "sideways"},
                {"id": "metrics/not-list", "tags": '{"tag": "value"}'},
            ]
        )
    )

    assert [metric.tags for metric in impl.metrics] == [[], []]
    assert impl.metrics[0].polarity is None


def test_valid_polarity_is_normalized_case_insensitively():
    impl = adapt(
        _minimal_cja(metrics=[{"id": "metrics/orders", "polarity": " Positive ", "description": 7}])
    )

    assert impl.metrics[0].polarity == "positive"
    assert impl.metrics[0].description is None


def test_stringified_reference_lists_are_parsed():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"]["metrics"][0]["metric_references"] = '["metrics/x"]'
    snap["calculated_metrics"]["metrics"][0]["segment_references"] = []
    impl = adapt(snap)
    assert impl.calculated_metrics[0].references == ["metrics/x"]


@pytest.mark.parametrize("references", ["not json", '{"not": "a list"}'])
def test_invalid_stringified_reference_lists_are_dropped(references):
    snapshot = _minimal_cja(
        calculated_metrics={
            "metrics": [
                {
                    "metric_id": "cm/orders",
                    "definition_json": {},
                    "metric_references": references,
                }
            ]
        }
    )

    assert adapt(snapshot).calculated_metrics[0].references == []


@pytest.mark.parametrize(
    "raw_references",
    [
        ["metrics/orders", "variables/channel", "metrics/orders"],
        '["metrics/orders", "variables/channel", "metrics/orders"]',
    ],
)
def test_derived_field_component_references_are_normalized_and_deduplicated(
    raw_references,
):
    impl = adapt(
        _minimal_cja(
            derived_fields={
                "fields": [
                    {
                        "component_id": "variables/derived-channel",
                        "component_name": "Derived Channel",
                        "component_references": raw_references,
                    }
                ]
            }
        )
    )

    assert impl.derived_fields[0].platform_specific["component_references"] == [
        "metrics/orders",
        "variables/channel",
    ]


def test_nan_complexity_score_passes_through_adapter_for_renderer_to_reject():
    # Deliberate divergence from sdr-grader (which coerces NaN to a default):
    # the visualizer passes NaN through so the renderer's allow_nan=False guard
    # rejects the snapshot loudly rather than emit a report that can't boot in
    # a browser (audit H2). See test_renderer's
    # test_nan_in_snapshot_raises_invalid_snapshot_error and test_cli's
    # test_nan_snapshot_exits_3.
    import math

    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"]["metrics"][0]["complexity_score"] = float("nan")
    impl = adapt(snap)
    assert math.isnan(impl.calculated_metrics[0].complexity_score)


# ---------------------------------------------------------------------------
# Q5 (1.0.0): generator-version compatibility warning helper. Warn-only,
# never refuse. Mirrored to sdr-grader.
# ---------------------------------------------------------------------------


def test_newer_generator_version_warns():
    from sdr_visualizer.adapters.cja import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    msg = generator_version_warning("99.0.0")
    assert msg is not None
    assert TESTED_THROUGH_GENERATOR_VERSION in msg
    assert "99.0.0" in msg


def test_equal_older_or_unparseable_versions_do_not_warn():
    from sdr_visualizer.adapters.cja import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    assert generator_version_warning(TESTED_THROUGH_GENERATOR_VERSION) is None
    assert generator_version_warning("0.0.1") is None
    assert generator_version_warning("unknown") is None
    assert generator_version_warning("") is None
    assert generator_version_warning("3.5.x") is None


def test_tuple_length_mismatch_versions_compare_correctly():
    # (3, 20) > (3, 19, 1), while the shorter (3, 19) sorts below the
    # longer tested tuple. This pins Python tuple ordering as the contract.
    from sdr_visualizer.adapters.cja import generator_version_warning

    assert generator_version_warning("3.20") is not None
    assert generator_version_warning("3.19") is None
    assert generator_version_warning("3.18") is None
    assert generator_version_warning("3.17") is None
    assert generator_version_warning("3.16") is None
    assert generator_version_warning("3.15") is None
    assert generator_version_warning("3.14") is None


# ---------------------------------------------------------------------------
# Real cja_auto_sdr snapshots carry the generation timestamp only under
# "Generated Date & timestamp and timezone" (corpus, 2026-07-17). Mirrored
# to sdr-grader.
# ---------------------------------------------------------------------------


def test_real_generator_timestamp_key_is_read():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    md = snap["metadata"]
    for key in ("Generation Timestamp", "generation_timestamp", "generated_at"):
        md.pop(key, None)
    md["Generated Date & timestamp and timezone"] = "2026-05-20 10:56:29 PDT"
    impl = adapt(snap)
    assert impl.snapshot_taken_at == "2026-05-20 10:56:29 PDT"


def test_synthetic_timestamp_keys_keep_precedence():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    md = snap["metadata"]
    md["Generation Timestamp"] = "2026-01-01 00:00:00"
    md["Generated Date & timestamp and timezone"] = "2026-05-20 10:56:29 PDT"
    impl = adapt(snap)
    assert impl.snapshot_taken_at == "2026-01-01 00:00:00"


# sdr-grader parity (sdr-grader #161): scalar tag values are not tags.
@pytest.mark.parametrize("module_name", ["cja", "aa"])
@pytest.mark.parametrize(
    "value",
    [
        ["first", 7, None, False, "", {"name": "Named"}, {"id": "last"}, {"name": ""}],
        '["first", 7, null, false, "", {"name": "Named"}, {"id": "last"}, {"name": ""}]',
    ],
    ids=["native", "json-encoded"],
)
def test_tag_lists_keep_only_non_empty_string_tags(module_name, value):
    from sdr_visualizer.adapters import aa, cja

    parse_tag_list = {"aa": aa, "cja": cja}[module_name]._parse_tag_list

    assert parse_tag_list(value) == ["first", "Named", "last"]


# sdr-grader parity: embedded JSON rejects duplicate keys like the outer document.
@pytest.mark.parametrize(
    ("parser", "value", "message"),
    [
        ("cja._parse_definition_json", '{"context": "hits", "context": "visitors"}', "definition"),
        ("cja._parse_tag_list", '[{"name": "a", "name": "b"}]', "tag list"),
        ("cja._parse_ref_list", '[{"id": "a", "id": "b"}]', "reference list"),
        ("aa._parse_tag_list", '[{"name": "a", "name": "b"}]', "tag list"),
    ],
)
def test_embedded_json_rejects_duplicate_keys_like_the_outer_document(parser, value, message):
    from sdr_visualizer.adapters import aa, cja

    module_name, function_name = parser.split(".")
    function = getattr({"aa": aa, "cja": cja}[module_name], function_name)

    with pytest.raises(
        InvalidSnapshotError, match=f"^{message} JSON contains duplicate object keys$"
    ):
        function(value)


def _with_model(name, model):
    return {"func": "metric", "name": name, "allocation-model": model}


_LAST_TOUCH = {
    "func": "allocation-lastTouch",
    "expiration": {"func": "allocation-container", "context": "visitors"},
    "lookbackExpiration": {
        "func": "allocation-lookbackPeriod",
        "granularity": "day",
        "numPeriods": 30,
    },
}


@pytest.mark.parametrize(
    ("models", "expected"),
    [
        ([_LAST_TOUCH], ("lastTouch", "visitors, 30 day lookback")),
        ([{"func": "allocation-instance"}], ("instance", None)),
        (
            [{"func": "allocation-participation", "context": "sessions"}],
            ("participation", "sessions"),
        ),
        (
            [_LAST_TOUCH, {"func": "allocation-instance"}, _LAST_TOUCH],
            ("lastTouch; instance", "visitors, 30 day lookback"),
        ),
        ([{"func": ["x"]}, "lastTouch", None, {}], (None, None)),
        (
            [{"func": "linear", "expiration": 7, "lookbackExpiration": {"numPeriods": True}}],
            ("linear", None),
        ),
    ],
)
def test_attribution_is_read_from_each_metric_of_the_formula(models, expected):
    metrics = [_with_model(f"metrics/m{i}", model) for i, model in enumerate(models)]
    formula = {"func": "calc-metric", "formula": {"func": "row-sum", "cols": metrics}}
    assert cja._extract_attribution(formula) == expected


def test_attribution_keys_of_the_formula_come_first():
    formula = {"attribution": "linear", "col1": _with_model("metrics/a", _LAST_TOUCH)}
    assert cja._extract_attribution(formula) == ("linear", None)


def test_calculated_metric_dimensions_are_references_when_reported():
    from sdr_visualizer.render.data_payload import build_payload

    def implementation(extra):
        metric = {"metric_id": "cm", "metric_name": "Pages", "metric_references": ["visits"]}
        return adapt(
            {
                "metadata": {"Data View ID": "dv"},
                "metrics": [{"id": "metrics/visits", "name": "Visits"}],
                "dimensions": [{"id": "variables/pages", "name": "Pages"}],
                "calculated_metrics": {"metrics": [{**metric, **extra}]},
            }
        )

    reported = implementation({"dimension_references": ["pages"]})
    assert reported.calculated_metrics[0].references == ["visits", "pages"]
    edges = {(e["source"], e["target"]) for e in build_payload(reported)["graph"]["edges"]}
    assert edges == {("cm", "metrics/visits"), ("cm", "variables/pages")}
    # An older export does not have the list.
    assert implementation({}).calculated_metrics[0].references == ["visits"]
