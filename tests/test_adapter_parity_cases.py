"""Run the adapter cases that sdr-grader also runs (tests/parity_cases)."""

from __future__ import annotations

import pytest
from parity_cases.loader import TOOLS, expected, load_cases, named_fields
from parity_observer import FIELDS, TOOL, observe

from sdr_visualizer.adapters import aa

CASES = load_cases()


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_case(case):
    want = expected(case, TOOL)

    seen = observe(case["snapshot"], case["platform"])

    assert named_fields(seen, want) == want


def test_case_names_are_unique():
    names = [case["name"] for case in CASES]
    assert len(names) == len(set(names))


def test_each_difference_names_a_tool_has_a_reason_and_changes_the_answer():
    for case in CASES:
        for tool, own in case.get("differs", {}).items():
            assert tool in TOOLS, case["name"]
            assert own["reason"].endswith("."), case["name"]
            assert expected(case, tool) != expected(case, "neither"), case["name"]


def test_each_case_names_only_known_keys():
    known = {"name", "platform", "snapshot", "remove", "expect", "differs"}
    for case in CASES:
        assert set(case) <= known, case["name"]
        assert set(case["expect"]) <= {"accepted", "links", "fields"}, case["name"]
        for kind, records in expected(case, TOOL)["fields"].items():
            for values in records.values():
                assert kind == "snapshot" or set(values) <= set(FIELDS[kind]), case["name"]


def test_the_cases_find_an_adapter_that_ignores_segment_id(monkeypatch):
    """The gap that both tools once had: a segment node was read by `name` or `id` only."""
    read = aa._extract_aa_references

    def without_segment_id(definition, **options):
        def strip(node):
            if isinstance(node, dict):
                return {k: strip(v) for k, v in node.items() if k != "segment_id"}
            return [strip(item) for item in node] if isinstance(node, list) else node

        return read(strip(definition), **options)

    monkeypatch.setattr(aa, "_extract_aa_references", without_segment_id)
    failed = {
        case["name"]
        for case in CASES
        if observe(case["snapshot"], case["platform"])["links"] != expected(case, TOOL)["links"]
    }

    assert failed == {
        "aa-segment-node-segment-id",
        "aa-segment-node-segment-id-before-id-and-name",
        "aa-segment-node-with-a-blank-segment-id",
    }
