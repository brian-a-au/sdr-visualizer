"""A derived field and its metric or dimension row are one Workspace component.

cja_auto_sdr writes every derived field twice: as a metric or dimension row and
again in ``derived_fields.fields[]`` with the same ID. The fixture used here
follows that shape with made-up names and IDs.
"""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import extract_payload
from test_workspace_usage_collection import Scripted, page, synthetic_project

from sdr_visualizer.cli.main import main
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.visualizer import build_implementation
from sdr_visualizer.core.workspace_usage import bind_workspace_usage
from sdr_visualizer.input.workspace_usage import load_workspace_usage
from sdr_visualizer.render.data_payload import build_payload
from sdr_visualizer.usage import collector, sdk_worker
from sdr_visualizer.usage.transport import BoundedTransport

FIXTURE = Path(__file__).parent / "fixtures" / "cja_snapshot_derived_shared_ids.json"
DIMENSION = "variables/example_derived_channel"
METRIC = "metrics/example_derived_flag"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    for key in ("ORG_ID", "CLIENT_ID", "SECRET", "SCOPES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("sdr_visualizer.usage.collector._now", lambda: "2026-09-12T12:00:00Z")


def raw():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def implementation(snapshot=None):
    return build_implementation(snapshot or raw(), source="synthetic")


def fake_http(monkeypatch, impl, projects):
    """Serve synthetic projects through guarded HTTP, then run the real SDK helper."""
    transport = Scripted([page(projects)], {p["id"]: p for p in projects})

    def response(session, method, url, **kwargs):
        from urllib.parse import unquote

        path = unquote(url)
        if "/dataviews/" in path:
            value = {"id": impl.instance_id}
        else:
            kind = "project" if "/projects/" in path else "projects"
            value = transport.get_json(
                (kind, path.rsplit("/", 1)[-1]), params=kwargs.get("params")
            ).data
        body = json.dumps(value).encode()
        return SimpleNamespace(
            status_code=200, headers={}, iter_content=lambda **_: [body], close=lambda: None
        )

    import requests

    monkeypatch.setattr(requests.Session, "request", response)

    def acquire(request):
        with BoundedTransport("cja", None) as guarded:
            return collector.collect_api(
                guarded, {}, platform="cja", instance_id=impl.instance_id, org_id="org"
            )

    monkeypatch.setattr(collector, "_acquire", acquire)
    asked = []
    real_match = sdk_worker.match_projects

    def spy(platform, projects, components, checked_at, **kwargs):
        asked.extend(components)
        return real_match(platform, projects, components, checked_at, **kwargs)

    monkeypatch.setattr(collector, "match_projects", spy)
    return asked


def results_by_key(evidence):
    return {(r["component"]["type"], r["component"]["id"]): r for r in evidence["results"]}


def same_usage(left, right):
    return {**left, "component": None} == {**right, "component": None}


def test_generator_shape_holds_the_designed_pair():
    from sdr_visualizer.core.workspace_usage import shared_component_ids

    impl = implementation()
    assert {c.id for c in impl.derived_fields} == {METRIC, DIMENSION}
    assert METRIC in {c.id for c in impl.metrics}
    assert DIMENSION in {c.id for c in impl.dimensions}
    pairs, conflicts = shared_component_ids(
        (kind, c.id)
        for kind, items in (
            ("metric", impl.metrics),
            ("dimension", impl.dimensions),
            ("derived_field", impl.derived_fields),
        )
        for c in items
    )
    assert conflicts == []
    assert pairs[("dimension", DIMENSION)] == ("derived_field", DIMENSION)
    assert pairs[("derived_field", METRIC)] == ("metric", METRIC)


def test_default_collection_passes_and_asks_once_per_id(monkeypatch):
    impl = implementation()
    asked = fake_http(monkeypatch, impl, [synthetic_project("p", component=DIMENSION)])
    evidence = collector.collect_workspace_usage(impl, organization_context="org").evidence

    # The SDK helper sees each shared ID once, under its metric or dimension type.
    assert sorted(c["id"] for c in asked) == sorted(
        {METRIC, DIMENSION, "metrics/example_orders", "variables/example_page"}
    )
    assert not any(c["type"] == "derived_field" for c in asked)
    records = results_by_key(evidence)
    assert len(evidence["requested_components"]) == len(records) == 6
    for kind, identity in (("dimension", DIMENSION), ("metric", METRIC)):
        assert same_usage(records[(kind, identity)], records[("derived_field", identity)])
    assert records[("derived_field", DIMENSION)]["projects"] == [
        {"id": "p", "name": "Synthetic project p"}
    ]
    assert records[("derived_field", METRIC)]["projects"] == []


def test_both_entries_show_the_usage_and_replay_passes(monkeypatch, tmp_path):
    impl = implementation()
    fake_http(monkeypatch, impl, [synthetic_project("p", component=DIMENSION)])
    evidence = collector.collect_workspace_usage(impl, organization_context="org").evidence
    saved = tmp_path / "usage.json"
    saved.write_text(json.dumps(evidence), encoding="utf-8")

    replayed = bind_workspace_usage(
        load_workspace_usage(saved), implementation(), organization_context="org"
    )
    display = {
        (row["component"]["type"], row["component"]["id"]): row
        for row in replayed.project("2026-09-12T13:00:00Z")["display"]
    }
    for kind in ("dimension", "derived_field"):
        row = display[(kind, DIMENSION)]
        assert (row["state"], row["project_count"]) == ("partial", 1)
    assert display[("metric", METRIC)]["project_count"] == 0
    assert display[("derived_field", METRIC)]["project_count"] == 0


@pytest.mark.parametrize("kind", ["dimension", "derived_field"])
def test_selector_works_under_either_type(monkeypatch, kind):
    impl = implementation()
    asked = fake_http(monkeypatch, impl, [synthetic_project("p", component=DIMENSION)])
    evidence = collector.collect_workspace_usage(
        impl, organization_context="org", components=[{"type": kind, "id": DIMENSION}]
    ).evidence
    assert asked == [{"type": "dimension", "id": DIMENSION}]
    assert evidence["requested_components"] == [
        {"type": "derived_field", "id": DIMENSION},
        {"type": "dimension", "id": DIMENSION},
    ]
    records = results_by_key(evidence)
    assert records[("derived_field", DIMENSION)]["projects"]
    assert same_usage(records[("dimension", DIMENSION)], records[("derived_field", DIMENSION)])


def conflicting_snapshot(change):
    snapshot = raw()
    if change == "metric_and_dimension":
        snapshot["dimensions"][0]["id"] = "metrics/example_orders"
    elif change == "same_type":
        snapshot["metrics"].append(deepcopy(snapshot["metrics"][0]))
    else:
        snapshot["derived_fields"]["fields"].append(
            deepcopy(snapshot["derived_fields"]["fields"][1])
        )
    return snapshot


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ("metric_and_dimension", "metrics/example_orders (metric, dimension)"),
        ("same_type", "metrics/example_orders (metric, metric)"),
        ("repeated_derived_field", f"{DIMENSION} (dimension, derived_field, derived_field)"),
    ],
)
def test_other_repeats_are_refused_with_a_message_that_names_them(change, named):
    impl = implementation(conflicting_snapshot(change))
    with pytest.raises(InvalidSnapshotError) as caught:
        collector.preflight_collection(impl, organization_context="org")
    message = str(caught.value)
    assert named in message
    assert "--workspace-usage-component TYPE=ID" in message


def test_refusal_names_only_the_first_three_ids():
    snapshot = raw()
    snapshot["metrics"] += deepcopy(snapshot["metrics"])
    snapshot["dimensions"] += deepcopy(snapshot["dimensions"])
    impl = implementation(snapshot)
    with pytest.raises(InvalidSnapshotError, match=r"and 1 more\."):
        collector.preflight_collection(impl, organization_context="org")


def test_refusal_shows_control_characters_in_an_id_as_escapes():
    snapshot = raw()
    metric = deepcopy(snapshot["metrics"][0])
    metric["id"] = "metrics/line\nbreak\x1b[31m\x7f\x85end"
    snapshot["metrics"] += [metric, deepcopy(metric)]
    impl = implementation(snapshot)
    with pytest.raises(InvalidSnapshotError) as caught:
        collector.preflight_collection(impl, organization_context="org")
    message = str(caught.value)
    assert "metrics/line\\u000Abreak\\u001B[31m\\u007F\\u0085end (metric, metric)" in message
    assert not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in message)


def test_selector_avoids_a_refused_repeat(monkeypatch):
    impl = implementation(conflicting_snapshot("metric_and_dimension"))
    with pytest.raises(InvalidSnapshotError, match="metrics/example_orders"):
        collector.preflight_collection(
            impl,
            organization_context="org",
            components=[{"type": "metric", "id": "metrics/example_orders"}],
        )
    selected = collector.preflight_collection(
        impl, organization_context="org", components=[{"type": "derived_field", "id": METRIC}]
    )
    assert selected == [{"type": "derived_field", "id": METRIC}, {"type": "metric", "id": METRIC}]


def evidence_for(impl, components, results):
    from sdr_visualizer.core.workspace_usage import snapshot_digest

    return {
        "schema_version": 1,
        "target": {
            "platform": "cja",
            "ims_org_id": "org",
            "data_view_id": impl.instance_id,
            "snapshot_digest": snapshot_digest(impl.raw),
        },
        "collection": {
            "status": "partial",
            "project_scope": {"kind": "accessible_projects"},
            "permission_visibility": "limited",
            "limitations": ["synthetic limitation"],
        },
        "requested_components": components,
        "results": results,
    }


def record(kind, identity, projects=()):
    return {
        "component": {"type": kind, "id": identity},
        "status": "partial",
        "checked_at": "2026-09-12T12:00:00Z",
        "match_basis": "unverified_lookup",
        "projects": [{"id": p, "name": None} for p in projects],
        "limitations": [],
    }


def test_bind_requires_both_entries_and_the_same_usage():
    impl = implementation()
    both = [{"type": "derived_field", "id": DIMENSION}, {"type": "dimension", "id": DIMENSION}]
    good = [record("derived_field", DIMENSION, ["p"]), record("dimension", DIMENSION, ["p"])]
    bind_workspace_usage(evidence_for(impl, both, good), impl, organization_context="org")
    no_results = evidence_for(impl, both, [])
    no_results["collection"]["limitations"].append("No results were collected")
    bind_workspace_usage(no_results, impl, organization_context="org")
    for components, results in [
        (both[:1], good[:1]),
        (both, good[:1]),
        (both, [good[0], record("dimension", DIMENSION, ["q"])]),
    ]:
        with pytest.raises(InvalidSnapshotError, match="requested_components|results"):
            bind_workspace_usage(
                evidence_for(impl, components, results), impl, organization_context="org"
            )


def test_bind_still_refuses_other_repeats():
    impl = implementation(conflicting_snapshot("metric_and_dimension"))
    component = {"type": "metric", "id": "metrics/example_orders"}
    with pytest.raises(InvalidSnapshotError, match="ambiguous"):
        bind_workspace_usage(
            evidence_for(impl, [component], [record("metric", component["id"])]),
            impl,
            organization_context="org",
        )


def test_file_mode_warning_skips_the_designed_pair_only(capsys):
    build_payload(implementation())
    assert "duplicate component ids" not in capsys.readouterr().err
    build_payload(implementation(conflicting_snapshot("metric_and_dimension")))
    err = capsys.readouterr().err
    assert "duplicate component ids" in err
    assert "metrics/example_orders" in err
    assert DIMENSION not in err


def test_cli_collection_and_replay_on_the_generator_shape(tmp_path, monkeypatch, capsys):
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_bytes(FIXTURE.read_bytes())
    project = synthetic_project("p", component=DIMENSION)

    def acquisition(request):
        return {
            "projects": [project],
            "checked_at": "2026-09-12T12:00:00Z",
            "failure": None,
            "retrieval": {
                "status": "complete",
                "started_at": "2026-09-12T12:00:00Z",
                "finished_at": "2026-09-12T12:00:00Z",
                "include_type": "all",
                "request_attempts": 3,
                "pages_fetched": 1,
                "projects_discovered": 1,
                "projects_fetched": 1,
                "projects_failed": 0,
                "limitations": [],
            },
        }

    monkeypatch.setattr(collector, "_acquire", acquisition)
    output = tmp_path / "report.html"
    args = [str(snapshot), "--collect-workspace-usage", "--workspace-usage-org", "org"]
    assert main([*args, "--output", str(output)]) == 0
    assert "duplicate component ids" not in capsys.readouterr().err
    saved = tmp_path / "report.workspace-usage.json"
    monkeypatch.setattr(collector, "_acquire", lambda _: pytest.fail("replay made API call"))
    replay = tmp_path / "replay.html"
    assert (
        main(
            [
                str(snapshot),
                "--workspace-usage",
                str(saved),
                "--workspace-usage-org",
                "org",
                "--output",
                str(replay),
            ]
        )
        == 0
    )
    display = extract_payload(replay.read_text())["workspace_usage"]["display"]
    counts = {
        row["component"]["type"]: row["project_count"]
        for row in display
        if row["component"]["id"] == DIMENSION
    }
    assert counts == {"dimension": 1, "derived_field": 1}
