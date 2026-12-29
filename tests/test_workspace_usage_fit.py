"""A finished collection is shortened to its limits, not thrown away."""

import json

import pytest
from test_workspace_usage import example, large_catalog

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.workspace_usage import bind_workspace_usage
from sdr_visualizer.usage import collector, fit
from sdr_visualizer.usage.normalize import MatchResult

GENERATED = "2026-09-12T13:00:00Z"


def projects(count, name="Project"):
    return [{"id": f"p{index:05d}", "name": f"{name} {index:05d}"} for index in range(count)]


def shorten(impl, value):
    fitted, shortened = fit.shorten_project_lists(
        value, impl, generated_at=GENERATED, organization_context="org"
    )
    # The result always passes the real limits.
    bind_workspace_usage(fitted, impl, organization_context="org").project(GENERATED)
    return fitted, shortened


def test_every_component_matching_every_project_keeps_a_part_of_each_list():
    impl, value = large_catalog(2000, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(200)
    with pytest.raises(InvalidSnapshotError, match="limit exceeded"):
        bind_workspace_usage(value, impl, organization_context="org")

    fitted, shortened = shorten(impl, value)

    assert shortened == 2000
    assert {len(record["projects"]) for record in fitted["results"]} == {5}
    assert fitted["results"][0]["projects"] == projects(5)
    assert fitted["results"][0]["limitations"][-1] == (
        "Only 5 of 200 matching projects are listed, because the collection reached its size limit"
    )
    # The caller's evidence is not changed.
    assert len(value["results"][0]["projects"]) == 200


def test_only_the_longest_lists_are_shortened():
    impl, value = large_catalog(100, ["Some projects were unavailable"])
    counts = [200] * 60 + [30] * 40
    for record, count in zip(value["results"], counts, strict=True):
        record["projects"] = projects(count)
    fitted, shortened = shorten(impl, value)
    kept = [len(record["projects"]) for record in fitted["results"]]
    assert shortened == 60
    assert kept[60:] == [30] * 40
    assert len(set(kept[:60])) == 1
    assert 10_000 - 60 < sum(kept) <= 10_000
    assert len(fitted["results"][99]["limitations"]) == 1


@pytest.mark.parametrize("name", ["é" * 200, "x" * 250])
def test_long_names_are_held_to_the_file_size(name):
    impl, value = large_catalog(100, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(90, name)
    fitted, shortened = shorten(impl, value)
    assert shortened == 100
    size = len(json.dumps(fitted, ensure_ascii=False).encode())
    assert 1_900_000 < size <= 2_097_152


@pytest.mark.parametrize(("character", "excess", "length"), [("本", 0, 80), ("é", 100_000, 40)])
def test_names_are_cut_when_one_project_each_is_too_much(character, excess, length):
    impl, value = large_catalog(2000, ["Some projects were unavailable"])
    for index, record in enumerate(value["results"]):
        name = f"{index:05d} " + character * (100 if excess else 250)
        record["projects"] = [{"id": f"p{index:05d}", "name": name}]

    context = {"generated_at": GENERATED, "organization_context": "org"}
    fitted, shortened = fit.shorten_project_lists(value, impl, excess=excess, **context)
    bind_workspace_usage(fitted, impl, organization_context="org").project(GENERATED)

    assert shortened == 0
    names = [record["projects"][0]["name"] for record in fitted["results"]]
    assert names[7] == "00007 " + character * (length - 7) + "…"
    assert {len(name) for name in names} == {length}
    assert [r["projects"][0]["id"] for r in fitted["results"]] == [
        f"p{index:05d}" for index in range(2000)
    ]
    assert fitted["collection"]["limitations"][-1] == fit.NAMES_LIMITATION
    # The caller's evidence is not changed.
    assert len(value["results"][0]["projects"][0]["name"]) > 100
    assert fit.NAMES_LIMITATION not in value["collection"]["limitations"]
    # A later round can cut more, and says it once.
    again, _ = fit.shorten_project_lists(fitted, impl, excess=10_000, **context)
    assert len(again["results"][0]["projects"][0]["name"]) < length
    assert again["collection"]["limitations"].count(fit.NAMES_LIMITATION) == 1


def test_long_names_stay_whole_while_shorter_lists_are_enough():
    impl, value = large_catalog(1000, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(10, "é" * 200)
    fitted, shortened = shorten(impl, value)
    assert shortened == 1000
    assert fitted["results"][0]["projects"][0]["name"] == "é" * 200 + " 00000"
    assert fit.NAMES_LIMITATION not in fitted["collection"]["limitations"]


@pytest.mark.parametrize("full", ["results", "collection"])
def test_a_full_list_of_limitations_gets_no_other_one(full):
    """Supplied evidence can already have the most limitations that a list may hold."""
    impl, value = large_catalog(1000, ["Some projects were unavailable"])
    most = [f"Limitation {index}" for index in range(20)]
    for record in value["results"]:
        # Shorter lists would help the first, and shorter names the second.
        record["projects"] = projects(10) if full == "results" else projects(1, "n" * 200)
        if full == "results":
            record["limitations"] = most
    if full == "collection":
        value["collection"]["limitations"] = most
    assert fit.shorten_project_lists(
        value, impl, generated_at=GENERATED, excess=50_000, organization_context="org"
    ) == (value, 0)


def test_a_collection_within_its_limits_is_untouched():
    impl, value = example()
    value["results"][0]["projects"] = projects(200)
    fitted, shortened = shorten(impl, value)
    assert fitted is value and shortened == 0
    value["results"][0]["projects"] = []
    assert shorten(impl, value) == (value, 0)


def test_evidence_that_no_length_can_fix_still_reaches_the_real_check(monkeypatch):
    impl, value = example()
    value["results"][0]["projects"] = projects(3)
    monkeypatch.setattr(fit, "MAX_PAYLOAD_BYTES", 10)
    assert shorten(impl, value) == (value, 0)


def test_a_second_shortening_still_states_the_first_count():
    impl, value = large_catalog(100, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(200)
    first, _ = shorten(impl, value)
    second, shortened = fit.shorten_project_lists(
        first, impl, generated_at=GENERATED, excess=200_000, organization_context="org"
    )
    assert shortened == 100
    shown = len(second["results"][0]["projects"])
    assert 0 < shown < len(first["results"][0]["projects"]) == 100
    assert second["results"][0]["limitations"][1:] == [
        f"Only {shown} of 200 matching projects are listed, "
        "because the collection reached its size limit"
    ]
    saved = [
        len(
            json.dumps(
                bind_workspace_usage(v, impl, organization_context="org").project(GENERATED),
                ensure_ascii=False,
            )
        )
        for v in (first, second)
    ]
    assert saved[0] - saved[1] >= 200_000


def test_collector_keeps_the_result_and_warns(monkeypatch):
    impl, value = large_catalog(2000, ["unused"])
    found = projects(200)
    now = "2026-09-12T12:00:00Z"
    acquired = {
        "projects": found,
        "checked_at": now,
        "failure": None,
        "retrieval": {
            "status": "complete",
            "started_at": now,
            "finished_at": now,
            "include_type": "all",
            "request_attempts": 204,
            "pages_fetched": 4,
            "projects_discovered": 200,
            "projects_fetched": 200,
            "projects_failed": 0,
            "limitations": [],
        },
    }
    records = [
        collector.candidate_record(component, now, found)
        for component in value["requested_components"]
    ]
    for key in ("ORG_ID", "CLIENT_ID", "SECRET", "SCOPES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(collector, "_acquire", lambda *_: acquired)
    monkeypatch.setattr(collector, "match_projects", lambda *_: MatchResult(records, []))
    said = []
    bound = collector.collect_workspace_usage(
        impl, organization_context="org", report=lambda *pair: said.append(pair)
    )
    assert sum(len(record["projects"]) for record in bound.evidence["results"]) == 10_000
    assert [text for kind, text in said if kind == "warning"] == [
        "2,000 components have more matching projects than the report can hold; "
        "their lists are shortened, and each one states its full count"
    ]


@pytest.mark.parametrize(
    ("limit", "advice"),
    [("projects", "--workspace-usage-project"), ("cap", "--workspace-usage-project"), (None, None)],
)
def test_collector_warns_when_projects_are_left_out(monkeypatch, limit, advice):
    impl, value = large_catalog(5, ["unused"])
    found = projects(3)
    now = "2026-09-12T12:00:00Z"
    acquired = {
        "projects": found,
        "checked_at": now,
        "failure": None,
        "retrieval": {
            "status": "partial" if limit else "complete",
            "started_at": now,
            "finished_at": now,
            "include_type": "all",
            "request_attempts": 6,
            "pages_fetched": 1,
            "projects_discovered": 4 if limit else 3,
            "projects_fetched": 3,
            "projects_failed": 0,
            "limitations": [collector.LIMITATIONS[limit]] if limit else [],
        },
    }
    records = [
        collector.candidate_record(component, now, found)
        for component in value["requested_components"]
    ]
    for key in ("ORG_ID", "CLIENT_ID", "SECRET", "SCOPES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(collector, "_acquire", lambda *_: acquired)
    monkeypatch.setattr(collector, "match_projects", lambda *_: MatchResult(records, []))
    said = []
    collector.collect_workspace_usage(
        impl, organization_context="org", report=lambda *pair: said.append(pair)
    )
    warnings = [text for kind, text in said if kind == "warning"]
    if limit is None:
        assert warnings == []
    else:
        assert len(warnings) == 1
        assert warnings[0].startswith(collector.LIMITATIONS[limit])
        assert advice in warnings[0]
