"""cjapy 0.3.2.post1 behavior, not claims of exact or complete matching."""

import copy

from test_workspace_usage_sdk import project

from sdr_visualizer.usage.sdk_worker import match_projects


def test_cja_substring_match_and_first_workspace():
    first = project("fooXbar-extra")
    second = project("hidden")["definition"]["workspaces"][0]
    first["definition"]["workspaces"].append(second)
    records = match_projects(
        "cja",
        [first],
        [
            {"type": "dimension", "id": value}
            for value in ["foo.bar", "fooX", "fooXbar-extra", "hidden"]
        ],
        None,
    ).results
    # IDs are literal text, and the SDK still accepts a part of an ID.
    assert [bool(r["projects"]) for r in records] == [False, True, True, False]
    assert all(r["match_basis"] == "unverified_lookup" for r in records)


def test_cja_multiple_panel_contexts_are_not_excluded():
    definition = project("elsewhere")
    panel = copy.deepcopy(definition["definition"]["workspaces"][0]["panels"][0])
    panel["id"] = "another-panel"
    panel["rsid"] = "another-data-view"
    panel["subPanels"][0]["reportlet"]["freeformTable"]["dimension"]["id"] = "target"
    definition["definition"]["workspaces"][0]["panels"].append(panel)
    result = match_projects("cja", [definition], [{"type": "dimension", "id": "target"}], None)
    assert result.results[0]["projects"]


def test_cja_mobile_guided_missing_type_and_parser_error_keep_other_positive():
    mobile = project(project_id="mobile")
    mobile["definition"]["device"] = "cell"
    guided = {
        "id": "guided",
        "name": "Guided",
        "type": "guidedAnalysis",
        "definition": {"events": [], "peopleSegments": []},
    }
    missing = project(project_id="missing")
    del missing["type"]
    malformed = project(project_id="malformed")
    malformed["definition"]["workspaces"] = []
    result = match_projects(
        "cja",
        [mobile, guided, missing, malformed, project()],
        [{"type": "dimension", "id": "variables/evar1"}],
        None,
    )
    assert result.results[0]["projects"] == [{"id": "p1", "name": "Synthetic project"}]
    assert result.limitations


def test_cja_pattern_characters_match_literally():
    result = match_projects(
        "cja",
        [project("metrics/net (total")],
        [
            {"type": "dimension", "id": value}
            for value in ["[", "metrics/net (total", "metrics/net", "zlater"]
        ],
        None,
    )
    found = {r["component"]["id"]: bool(r["projects"]) for r in result.results}
    assert found == {"[": False, "metrics/net (total": True, "metrics/net": True, "zlater": False}
    assert not any("failure" in r for r in result.results)


def test_cja_prepare_denies_segment_and_filter_lookups():
    """cjapy has getSegments beside the deprecated getFilters; both stay denied."""
    from sdr_visualizer.usage import cja_sdk

    def deny(*args, **kwargs):
        raise AssertionError("network access is denied in the SDK worker")

    client, parsed, excluded = cja_sdk.prepare([], deny)
    assert client.getSegments is deny
    assert client.getFilters is deny
    assert client.segments == []
    assert (parsed, excluded) == ([], False)
