"""A finished collection is shortened to its limits, not thrown away."""

import json

import pytest
from test_workspace_usage import example, large_catalog

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.workspace_usage import bind_workspace_usage
from sdr_visualizer.render.renderer import build_payload, render_payload
from sdr_visualizer.render.workspace_usage import (
    ReportSizeError,
    check_artifact_size,
    usage_size,
)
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


def usage_data(impl, value):
    return bind_workspace_usage(value, impl, organization_context="org").project(GENERATED)


def shorten_for_report(impl, value, excess, kind="html"):
    """Shorten usage whose report file is ``excess`` bytes over its limit."""
    most = usage_size(usage_data(impl, value), kind) - excess
    fitted, shortened = fit.shorten_project_lists(
        value,
        impl,
        generated_at=GENERATED,
        room={kind: most},
        organization_context="org",
    )
    # Either the report fits now, or nothing was changed.
    assert fitted is value or usage_size(usage_data(impl, fitted), kind) <= most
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

    if excess:
        fitted, shortened = shorten_for_report(impl, value, excess)
    else:
        fitted, shortened = shorten(impl, value)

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
    again, _ = shorten_for_report(impl, fitted, 10_000)
    assert len(again["results"][0]["projects"][0]["name"]) < length
    assert again["collection"]["limitations"].count(fit.NAMES_LIMITATION) == 1


def test_a_project_without_a_name_stays_as_it_is_when_names_are_cut():
    impl, value = large_catalog(2000, ["Some projects were unavailable"])
    for index, record in enumerate(value["results"]):
        name = None if index % 2 else "本" * 250
        record["projects"] = [{"id": f"p{index:05d}", "name": name}]
    fitted, shortened = shorten_for_report(impl, value, 300_000)
    assert shortened == 0
    names = [record["projects"][0]["name"] for record in fitted["results"]]
    assert names[1::2] == [None] * 1000
    assert {len(name) for name in names[::2]} == {80}


def test_no_name_at_all_leaves_nothing_to_cut():
    impl, value = large_catalog(100, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = [{"id": "p", "name": None}]
    assert shorten_for_report(impl, value, 1_000) == (value, 0)


@pytest.mark.parametrize("name", ["P", "é" * 40, "<" * 40])
@pytest.mark.parametrize("kind", ["html", "json"])
def test_a_report_file_gets_exactly_as_much_smaller_as_measured(kind, name):
    """Each file writes the usage in its own way, so it has its own sizes."""
    impl, value = large_catalog(250, [])
    for record in value["results"]:
        record["projects"] = projects(40, name)

    def written(evidence):
        impl.supplementary_data["workspace_usage"] = bind_workspace_usage(
            evidence, impl, organization_context="org"
        )
        payload = build_payload(impl)
        payload["workspace_usage"] = usage_data(impl, evidence)
        if kind == "json":
            return len(json.dumps(payload, indent=2, allow_nan=False).encode())
        # The limit of the HTML counts an escaped "<" as one byte.
        return len(render_payload(payload).replace("\\u003c", "<").encode())

    fitted, shortened = shorten_for_report(impl, value, 150_000, kind)
    assert shortened == 250
    size = usage_size(usage_data(impl, value), kind)
    saved = size - usage_size(usage_data(impl, fitted), kind)
    assert saved >= 150_000
    assert written(value) - written(fitted) == saved
    # One project more in each list would be too much.
    longer = fit._shorten(value, len(fitted["results"][0]["projects"]) + 1)
    assert size - usage_size(usage_data(impl, longer), kind) < 150_000


@pytest.mark.parametrize(
    ("kind", "components", "limit", "strict"),
    [("json", 100, 16_000_000, 0), ("html", 3000, 16_000_000, 0), ("html", 100, 2_000_000, 1)],
)
def test_a_report_over_its_limit_says_which_file_and_by_how_much(kind, components, limit, strict):
    impl, value = example()
    payload = {
        "workspace_usage": usage_data(impl, value),
        "meta": {"component_count": components},
        "graph": {"edges": []},
    }
    check_artifact_size(payload, "x" * (limit - strict), kind=kind)
    with pytest.raises(ReportSizeError) as caught:
        check_artifact_size(payload, "x" * (limit + 5), kind=kind)
    assert (caught.value.kind, caught.value.excess) == (kind, 5 + strict)


@pytest.mark.parametrize("kind", ["html", "json"])
def test_a_list_keeps_its_length_until_the_last_byte(kind):
    impl, value = large_catalog(1000, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(6, "x" * 200)
    size = usage_size(usage_data(impl, value), kind)
    # The note of a cut list takes more room than one project here, so start at 4.
    four, three = (
        size - usage_size(usage_data(impl, fit._shorten(value, length)), kind) for length in (4, 3)
    )
    assert 0 < four < three
    for excess, length in ((four, 4), (four + 1, 3), (three, 3), (three + 1, 2)):
        fitted, _ = shorten_for_report(impl, value, excess, kind)
        assert {len(record["projects"]) for record in fitted["results"]} == {length}


def test_a_result_whose_only_limitation_is_an_earlier_shortening():
    """A partial result needs a limitation, so the old note only goes with a new one."""
    impl, value = large_catalog(100, [])
    for record in value["results"]:
        record.update(
            match_basis="exact_component_id",
            projects=projects(20, "x" * 200),
            limitations=[fit._limitation(20, 50)],
        )
    fitted, shortened = shorten_for_report(impl, value, 200_000)
    assert shortened == 100
    shown = len(fitted["results"][0]["projects"])
    assert 0 < shown < 20
    assert fitted["results"][0]["limitations"] == [fit._limitation(shown, 50)]


@pytest.mark.parametrize(
    "text",
    [
        "Only , of , matching projects are listed, because the collection reached its size limit",
        "Only 1 of 2 matching projects are listed, because the collection reached its size limit",
        "Only 20 of 90 matching projects are listed, filtered by team",
        "Only 1 of 90 matching projects are listed, because the collection reached its size limit",
        fit._limitation(20, 90).replace("90", "0,090"),
        fit._limitation(20, 90) + "; ask the owner",
        "Only 1 of " + "9" * 180 + " matching projects are listed, ",
    ],
)
def test_supplied_text_that_looks_like_a_shortening_stays(text):
    impl, value = large_catalog(100, ["Some projects were unavailable"])
    for record in value["results"]:
        record.update(projects=projects(20, "x" * 200), limitations=[text])
    fitted, shortened = shorten_for_report(impl, value, 200_000)
    assert shortened == 100
    shown = len(fitted["results"][0]["projects"])
    assert fitted["results"][0]["limitations"] == [text, fit._limitation(shown, 20)]


def measure(impl, candidate):
    data = usage_data(impl, candidate)
    return data, {
        "file": fit._size(candidate),
        "data": fit._size(data),
        "html": usage_size(data, "html"),
        "json": usage_size(data, "json"),
    }


def calculate(impl, value):
    """The calculated sizes, and the report data that they start from."""
    data, first = measure(
        impl,
        {**value, "results": [{**r, "projects": r["projects"][:1]} for r in value["results"]]},
    )
    rows = {row["result_index"]: row for row in data["display"]}
    return data, fit._sizes(value, rows, first)


@pytest.mark.parametrize("complete", [False, True])
def test_the_size_of_each_length_is_exact(complete):
    """The longest length that fits is found without trying the others."""
    impl, value = large_catalog(150, [] if complete else ["Some projects were unavailable"])
    names = ["P", None, 'a "quoted" \\ name', "é<&", "日本 😀", "x" * 256]
    for index, record in enumerate(value["results"]):
        count = (0, 1, 2, 9, 10, 11, 101, 130)[index % 8]
        record["projects"] = [
            {"id": f"p{number:04d}" * (1 + number % 3), "name": names[number % len(names)]}
            for number in range(count)
        ]
        earlier = [fit._limitation(count, 1_234)] if count else []
        record["limitations"] = ([], ["Some é"], earlier)[index % 3]
        if complete:
            record.update(status="complete", match_basis="exact_component_id")
    if complete:
        value["collection"]["status"] = "complete"

    data, sizes = calculate(impl, value)
    assert ("references_found" in {row["state"] for row in data["display"]}) is complete
    assert set(sizes) == set(range(1, 131))
    for length in (*range(1, 13), 99, 100, 101, 102, 129, 130):
        assert sizes[length] == measure(impl, fit._shorten(value, length))[1], length


def test_the_size_is_exact_around_a_thousand_projects():
    """The note writes 1,000 and the row writes 1000."""
    impl, value = large_catalog(3, ["Some projects were unavailable"])
    for record, count in zip(value["results"], (1_000, 1_002, 1_002), strict=True):
        record["projects"] = projects(count, "P")
    _, sizes = calculate(impl, value)
    for length in (999, 1_000, 1_001, 1_002):
        assert sizes[length] == measure(impl, fit._shorten(value, length))[1], length


@pytest.mark.parametrize(("listed", "found"), [(6, 2), (60, None)])
def test_a_wrong_calculated_size_is_not_trusted(monkeypatch, listed, found):
    """A new field in the report data can make it wrong. Some shorter lengths are tried."""
    impl, value = large_catalog(100, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(listed, "x" * 200)
    monkeypatch.setattr(
        fit, "_sizes", lambda _, rows, first: {n: first for n in range(1, listed + 1)}
    )
    excess = usage_size(usage_data(impl, value), "html") - usage_size(
        usage_data(impl, fit._shorten(value, 2)), "html"
    )
    fitted, _ = shorten_for_report(impl, value, excess)
    assert fitted is value if found is None else len(fitted["results"][0]["projects"]) == found


def test_a_length_at_a_change_of_digits_is_not_skipped():
    """A note about 9 projects is shorter than one about 10."""
    impl, value = large_catalog(500, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = [{"id": f"p{index}", "name": "n" * 253} for index in range(10)]
    size = usage_size(usage_data(impl, value), "html")
    nine = usage_size(usage_data(impl, fit._shorten(value, 9)), "html")
    assert 0 < size - nine < 3_000
    fitted, _ = shorten_for_report(impl, value, size - nine)
    assert {len(record["projects"]) for record in fitted["results"]} == {9}


def test_a_complete_collection_is_shortened_when_only_one_project_each_fits():
    impl, value = large_catalog(2000, [])
    value["collection"]["status"] = "complete"
    for index, record in enumerate(value["results"]):
        record.update(status="complete", match_basis="exact_component_id", limitations=[])
        record["projects"] = [
            {"id": f"p{number}" * 40, "name": "Q4 Web"}
            for number in range(10 if index < 500 else 3)
        ]
    size = usage_size(usage_data(impl, value), "html")
    one = usage_size(usage_data(impl, fit._shorten(value, 1)), "html")
    fitted, shortened = shorten_for_report(impl, value, size - one)
    assert shortened == 2000
    assert {len(record["projects"]) for record in fitted["results"]} == {1}


def test_a_longer_length_is_found_when_a_shorter_one_needs_more_room():
    """The note of a cut list can be longer than the projects that it replaces."""
    impl, value = large_catalog(2000, ["Some projects were unavailable"])
    small = [{"id": "p0", "name": None}, {"id": "p1", "name": None}]
    for index, record in enumerate(value["results"]):
        large = [{"id": letter * 500, "name": None} for letter in "abc"]
        record["projects"] = large if index < 200 else small
    fitted, shortened = shorten_for_report(impl, value, 10_000)
    assert shortened == 200
    assert {len(record["projects"]) for record in fitted["results"]} == {2}


def test_the_longest_length_is_found_between_the_lengths_that_occur():
    """Cutting the many short lists would need more notes than it saves."""
    impl, value = large_catalog(950, ["Some projects were unavailable"])
    for index, record in enumerate(value["results"]):
        record["projects"] = projects(90 if index < 20 else 8, "Marketing")
    size = usage_size(usage_data(impl, value), "html")
    longest = fit._shorten(value, 60)
    excess = size - usage_size(usage_data(impl, longest), "html")
    fitted, shortened = shorten_for_report(impl, value, excess)
    assert shortened == 20
    assert max(len(record["projects"]) for record in fitted["results"]) == 60


def test_short_lists_find_the_length_that_fits_the_json():
    """A project takes about three times as much room in the JSON file as in the HTML."""
    impl, value = large_catalog(1660, ["Some projects were unavailable"])
    counts = [2] * 600 + [4] * 300 + [n for n in range(5, 10) for _ in range(150)] + [200] * 10
    for record, count in zip(value["results"], counts, strict=True):
        record["projects"] = [{"id": f"p{index:03d}", "name": "Q4 Web"} for index in range(count)]
    sizes = {
        length: usage_size(usage_data(impl, fit._shorten(value, length)), "json")
        for length in range(1, 12)
    }
    assert min(sizes, key=sizes.__getitem__) == 2
    excess = usage_size(usage_data(impl, value), "json") - sizes[2]
    fitted, _ = shorten_for_report(impl, value, excess, "json")
    assert max(len(record["projects"]) for record in fitted["results"]) == 2


def test_components_without_a_result_do_not_stop_the_shortening():
    impl, value = large_catalog(2000, [])
    value["results"] = value["results"][:1]
    value["results"][0].update(projects=projects(20, "x" * 200))
    fitted, shortened = shorten_for_report(impl, value, 2_000)
    assert shortened == 1
    assert len(fitted["results"][0]["projects"]) > 1


def test_wrong_evidence_is_not_cut_until_it_looks_right():
    """Only the size is a reason to cut. The normal check then refuses the evidence."""
    impl, value = large_catalog(5, ["Some projects were unavailable"])
    for index, record in enumerate(value["results"]):
        record["projects"] = [{"id": "p1", "name": "A" * 100 + str(index)}]
    value["results"][0]["projects"].append({"id": "p2", "name": "x" * 300})
    assert fit.shorten_project_lists(
        value, impl, generated_at=GENERATED, organization_context="org"
    ) == (value, 0)


def test_usage_close_to_its_limit_can_still_be_replayed_a_day_later(monkeypatch):
    """The age of each result gets longer after a day, so the usage needs some spare room."""
    impl, value = large_catalog(2000, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(5, "x" * 80)
    size = len(json.dumps(usage_data(impl, value), ensure_ascii=False).encode())
    monkeypatch.setattr(fit, "MAX_PAYLOAD_BYTES", size)
    fitted, _ = shorten(impl, value)
    assert fitted is not value
    day_later = bind_workspace_usage(fitted, impl, organization_context="org").project(
        "2026-09-14T13:00:00Z"
    )
    assert len(json.dumps(day_later, ensure_ascii=False).encode()) <= size


def test_the_snapshot_is_checked_once(monkeypatch):
    """A check of a large snapshot takes longer than all the rest."""
    from sdr_visualizer.core import workspace_usage as core

    impl, value = large_catalog(500, ["Some projects were unavailable"])
    for record in value["results"]:
        record["projects"] = projects(5, "é" * 100)
    most = usage_size(usage_data(impl, value), "html") - 400_000
    checked = []
    digest = core.snapshot_digest
    monkeypatch.setattr(core, "snapshot_digest", lambda raw: checked.append(1) or digest(raw))
    fit.shorten_project_lists(
        value, impl, generated_at=GENERATED, room={"html": most}, organization_context="org"
    )
    assert len(checked) == 1


def test_cut_names_that_need_too_much_room_change_nothing(monkeypatch):
    """The note about cut names is in each row, so it can go over the limit for the data."""
    from sdr_visualizer.core import workspace_usage as core

    impl, value = large_catalog(2000, ["Some projects were unavailable"])
    for index, record in enumerate(value["results"]):
        record["projects"] = [{"id": f"p{index}", "name": "x" if index else "n" * 250}]
    size = len(json.dumps(usage_data(impl, value), ensure_ascii=False).encode())
    monkeypatch.setattr(core, "MAX_PAYLOAD_BYTES", size + 1_000)
    assert shorten_for_report(impl, value, 10_000) == (value, 0)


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
    assert shorten_for_report(impl, value, 50_000) == (value, 0)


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
    second, shortened = shorten_for_report(impl, first, 200_000)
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
