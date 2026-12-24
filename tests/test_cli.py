"""End-to-end public CLI tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import extract_payload

from sdr_visualizer.cli.main import _safe_filename_token, main
from sdr_visualizer.core.structure_limits import MAX_STRUCTURE_DEPTH
from sdr_visualizer.core.terminal import visible_text
from sdr_visualizer.core.visualizer import build_implementation
from sdr_visualizer.render.renderer import build_payload_with_options

FIXTURES = Path(__file__).parent / "fixtures"


def test_mode1_writes_html(tmp_path):
    output = tmp_path / "out.html"
    rc = main([str(FIXTURES / "cja_snapshot_clean.json"), "--output", str(output), "--quiet"])
    assert rc == 0
    assert output.exists()
    text = output.read_text(encoding="utf-8")
    assert "<!doctype html>" in text
    assert 'id="catalog-view"' in text


def test_missing_path_returns_input_validation_error(tmp_path, capsys):
    rc = main([str(tmp_path / "does-not-exist.json"), "--quiet"])
    assert rc == 3
    err = capsys.readouterr().err
    assert "snapshot path not found" in err


def test_explicit_platform_override(tmp_path):
    """Adapter-mismatch should fail with InvalidSnapshotError -> exit 3."""
    bogus = tmp_path / "bogus.json"
    bogus.write_text('{"foo": "bar"}', encoding="utf-8")
    rc = main([str(bogus), "--platform", "cja", "--quiet"])
    assert rc == 3


def test_default_output_path_uses_instance_id(tmp_path, monkeypatch):
    """Without --output, the file lands at ./visualize-{instance}-{ts}.html."""
    monkeypatch.chdir(tmp_path)
    rc = main([str(FIXTURES / "cja_snapshot_clean.json"), "--quiet"])
    assert rc == 0
    files = list(tmp_path.glob("visualize-dv_clean_prod_web-*.html"))
    assert len(files) == 1


@pytest.mark.parametrize(
    "instance_id",
    [
        "../escape",
        r"..\escape",
        ".",
        "!!!",
        "tenant\nname",
        "ténant",
        "x" * 200,
        "CON",
    ],
)
def test_default_output_filename_token_is_portable_and_bounded(instance_id):
    token = _safe_filename_token(instance_id)

    assert token
    assert len(token) <= 80
    assert all(char.isascii() and (char.isalnum() or char in "._-") for char in token)
    assert token[0] not in "._-"
    assert token[-1] not in "._-"


def test_transformed_filename_tokens_are_collision_resistant():
    tokens = {_safe_filename_token(value) for value in ("tenant/a", r"tenant\a", "tenant a")}

    assert len(tokens) == 3
    assert _safe_filename_token("dv_clean_prod_web") == "dv_clean_prod_web"


def test_hostile_instance_id_default_output_stays_in_working_directory(tmp_path, monkeypatch):
    snapshot = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snapshot["metadata"]["Data View ID"] = "../outside\nname"
    source = _write_json(tmp_path / "hostile-id.json", snapshot)
    monkeypatch.chdir(tmp_path)

    rc = main([str(source), "--quiet"])

    assert rc == 0
    outputs = list(tmp_path.glob("visualize-*.html"))
    assert len(outputs) == 1
    assert outputs[0].parent == tmp_path
    assert ".." not in outputs[0].name
    assert "\n" not in outputs[0].name


def test_visible_terminal_text_escapes_c0_c1_controls():
    raw = "tenant\n\r\x1b]8;;https://example.test\x07link\x1b\\\x9b"
    visible = visible_text(raw)

    assert not any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in visible)
    assert visible == (
        r"tenant\u000A\u000D\u001B]8;;https://example.test"
        r"\u0007link\u001B\\u009B"
    )


def test_filename_and_terminal_helpers_handle_surrogates_defensively():
    token = _safe_filename_token("tenant\ud800name")
    visible = visible_text("tenant\udfffname")

    assert token
    assert token.isascii()
    assert r"\uDFFF" in visible
    assert not any(0xD800 <= ord(character) <= 0xDFFF for character in visible)


@pytest.mark.parametrize("instance_field", ["Data View ID", "Data View Name"])
def test_surrogate_instance_identity_exits_3_without_default_artifact(
    tmp_path, monkeypatch, capsys, instance_field
):
    snapshot = _cja_compare_snapshot()
    snapshot["metadata"][instance_field] = "\ud800"
    source = _write_json(tmp_path / "surrogate.json", snapshot)
    monkeypatch.chdir(tmp_path)

    rc = main([str(source), "--quiet"])

    assert rc == 3
    assert list(tmp_path.glob("visualize-*.html")) == []
    err = capsys.readouterr().err
    assert "surrogate" in err
    assert "Traceback" not in err
    assert not any(0xD800 <= ord(character) <= 0xDFFF for character in err)


def test_compare_instance_mismatch_diagnostic_escapes_controls(tmp_path, capsys):
    hostile_id = "baseline\n\x1b]8;;https://example.test\x07name"
    old = _write_json(tmp_path / "old.json", _cja_compare_snapshot(dv_id=hostile_id))
    new = _write_json(tmp_path / "new.json", _cja_compare_snapshot(dv_id="primary"))

    rc = main(
        [
            str(new),
            "--compare-to",
            str(old),
            "--output",
            str(tmp_path / "out.html"),
            "--quiet",
        ]
    )

    assert rc == 3
    err = capsys.readouterr().err
    assert "\x1b" not in err
    assert "\x07" not in err
    assert r"baseline\u000A\u001B]8;;https://example.test\u0007name" in err


def test_overdeep_file_exits_3_without_artifacts_or_traceback(tmp_path, capsys):
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    snapshot = _cja_compare_snapshot()
    snapshot["hostile"] = nested
    source = _write_json(tmp_path / "deep.json", snapshot)
    output = tmp_path / "out.html"
    sidecar = tmp_path / "out.json"

    rc = main(
        [
            str(source),
            "--output",
            str(output),
            "--json",
            str(sidecar),
            "--quiet",
        ]
    )

    assert rc == 3
    assert not output.exists()
    assert not sidecar.exists()
    err = capsys.readouterr().err
    assert "depth" in err
    assert "Traceback" not in err


def test_embedded_json_decoder_limit_exits_3_without_artifacts_or_hostile_text(tmp_path, capsys):
    hostile_digits = "9" * 5_000
    snapshot = _cja_compare_snapshot()
    snapshot["calculated_metrics"] = {
        "metrics": [
            {
                "metric_id": "cm/decoder-limit",
                "definition_json": f'{{"value":{hostile_digits}}}',
            }
        ]
    }
    source = _write_json(tmp_path / "decoder-limit.json", snapshot)
    output = tmp_path / "out.html"
    sidecar = tmp_path / "out.json"

    rc = main(
        [
            str(source),
            "--output",
            str(output),
            "--json",
            str(sidecar),
            "--quiet",
        ]
    )

    assert rc == 3
    assert not output.exists()
    assert not sidecar.exists()
    err = capsys.readouterr().err
    assert "decoder limits" in err
    assert hostile_digits not in err
    assert "Traceback" not in err


def test_overdeep_live_snapshot_exits_3_without_artifact(tmp_path, monkeypatch, capsys):
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    snapshot = _cja_compare_snapshot()
    snapshot["hostile"] = nested
    monkeypatch.setattr(
        "sdr_visualizer.cli.main.shell_cja",
        lambda _dataview: (snapshot, "shell-out:cja_auto_sdr dv-deep"),
    )
    output = tmp_path / "out.html"

    rc = main(["--dataview", "dv-deep", "--output", str(output), "--quiet"])

    assert rc == 3
    assert not output.exists()
    assert "depth" in capsys.readouterr().err


def test_overdeep_compare_baseline_exits_3_without_artifact(tmp_path, capsys):
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    baseline_snapshot = _cja_compare_snapshot()
    baseline_snapshot["hostile"] = nested
    baseline = _write_json(tmp_path / "baseline.json", baseline_snapshot)
    primary = _write_json(tmp_path / "primary.json", _cja_compare_snapshot())
    output = tmp_path / "out.html"

    rc = main(
        [
            str(primary),
            "--compare-to",
            str(baseline),
            "--output",
            str(output),
            "--quiet",
        ]
    )

    assert rc == 3
    assert not output.exists()
    assert "depth" in capsys.readouterr().err


def test_overdeep_trend_member_is_skipped_as_unusable(tmp_path, capsys):
    series = tmp_path / "series"
    series.mkdir()
    _write_json(
        series / "snapshot_2026-01-01T00-00-00.json",
        _cja_compare_snapshot("Metric One"),
    )
    _write_json(
        series / "snapshot_2026-02-01T00-00-00.json",
        _cja_compare_snapshot("Metric Two"),
    )
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    deep = _cja_compare_snapshot("Metric Three")
    deep["hostile"] = nested
    _write_json(series / "snapshot_2026-03-01T00-00-00.json", deep)
    output = tmp_path / "out.html"

    rc = main([str(series), "--trend", "--output", str(output), "--quiet"])

    assert rc == 0
    assert output.exists()
    err = capsys.readouterr().err
    assert "skipping" in err
    assert "depth" in err


def test_surrogate_invalid_trend_member_is_skipped_as_unusable(tmp_path, capsys):
    series = tmp_path / "series"
    series.mkdir()
    _write_json(
        series / "snapshot_2026-01-01T00-00-00.json",
        _cja_compare_snapshot("Metric One"),
    )
    _write_json(
        series / "snapshot_2026-02-01T00-00-00.json",
        _cja_compare_snapshot("Metric Two"),
    )
    invalid = _cja_compare_snapshot("Metric Three")
    invalid["metrics"][0]["description"] = "\ud800"
    _write_json(series / "snapshot_2026-03-01T00-00-00.json", invalid)
    output = tmp_path / "out.html"

    rc = main([str(series), "--trend", "--output", str(output), "--quiet"])

    assert rc == 0
    assert output.exists()
    err = capsys.readouterr().err
    assert "skipping" in err
    assert "surrogate" in err


@pytest.mark.parametrize(
    "fixture_name",
    [
        "cja_snapshot_clean.json",
        "cja_snapshot_messy.json",
        "aa_snapshot_clean.json",
        "aa_snapshot_messy.json",
    ],
)
def test_renders_all_fixtures(tmp_path, fixture_name):
    output = tmp_path / "out.html"
    rc = main([str(FIXTURES / fixture_name), "--output", str(output), "--quiet"])
    assert rc == 0
    text = output.read_text(encoding="utf-8")
    assert "<!doctype html>" in text


def test_nan_snapshot_exits_3(tmp_path, capsys):
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"]["metrics"][0]["complexity_score"] = float("nan")
    bad = tmp_path / "nan_snapshot.json"
    bad.write_text(json.dumps(snap), encoding="utf-8")
    rc = main([str(bad), "--output", str(tmp_path / "out.html"), "--quiet"])
    assert rc == 3
    assert "NaN or Infinity" in capsys.readouterr().err


def test_no_input_source_exits_3():
    with pytest.raises(SystemExit) as exc_info:
        main([])
    assert exc_info.value.code == 3


def test_conflicting_input_sources_exit_3():
    with pytest.raises(SystemExit) as exc_info:
        main([str(FIXTURES / "cja_snapshot_clean.json"), "--dataview", "dv_1"])
    assert exc_info.value.code == 3


def test_unknown_flag_exits_3():
    with pytest.raises(SystemExit) as exc_info:
        main(["--no-such-flag"])
    assert exc_info.value.code == 3


def test_unwritable_output_exits_1_with_clean_message(tmp_path, capsys):
    rc = main(
        [
            str(FIXTURES / "cja_snapshot_clean.json"),
            "--output",
            str(tmp_path / "missing-dir" / "out.html"),
            "--quiet",
        ]
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "sdr-visualizer: could not write" in err
    assert "Traceback" not in err


def test_unexpected_collaborator_error_exits_1_with_clean_message(tmp_path, monkeypatch, capsys):
    def fail_to_load(_args):
        raise RuntimeError("renderer backend failed")

    monkeypatch.setattr("sdr_visualizer.cli.main._load", fail_to_load)

    rc = main(
        [
            str(FIXTURES / "cja_snapshot_clean.json"),
            "--output",
            str(tmp_path / "out.html"),
        ]
    )

    assert rc == 1
    assert not (tmp_path / "out.html").exists()
    err = capsys.readouterr().err
    assert err == "sdr-visualizer: unexpected error: renderer backend failed\n"
    assert "Traceback" not in err


def _cja_compare_snapshot(metric_name="Metric One", extra_metric=False, dv_id="dv_cmp"):
    metrics = [{"id": "metrics/m1", "name": metric_name, "description": "d"}]
    if extra_metric:
        metrics.append({"id": "metrics/m2", "name": "Metric Two", "description": "d"})
    return {
        "metadata": {"Data View ID": dv_id, "Data View Name": "Compare"},
        "data_view": {"id": dv_id},
        "metrics": metrics,
        "dimensions": [],
        "segments": {"segments": []},
        "calculated_metrics": {"metrics": []},
    }


def _write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_compare_to_embeds_changes_section(tmp_path):
    old = _write_json(tmp_path / "old.json", _cja_compare_snapshot("Metric One"))
    new = _write_json(
        tmp_path / "new.json", _cja_compare_snapshot("Metric One (renamed)", extra_metric=True)
    )
    out = tmp_path / "out.html"
    rc = main([str(new), "--compare-to", str(old), "--output", str(out), "--quiet"])
    assert rc == 0
    payload = extract_payload(out.read_text(encoding="utf-8"))
    changes = payload["changes"]
    assert [e["id"] for e in changes["added"]] == ["metrics/m2"]
    assert changes["removed"] == []
    assert changes["modified"][0]["fields"] == [
        {"field": "name", "old": "Metric One", "new": "Metric One (renamed)"}
    ]
    assert payload["meta"]["compared_to"]["source"].endswith("old.json")


def test_compare_to_accepts_snapshots_without_timestamps(tmp_path):
    old = _write_json(tmp_path / "old.json", _cja_compare_snapshot("Metric One"))
    new = _write_json(tmp_path / "new.json", _cja_compare_snapshot("Metric One (renamed)"))
    out = tmp_path / "out.html"
    sidecar = tmp_path / "payload.json"

    rc = main(
        [
            str(new),
            "--compare-to",
            str(old),
            "--output",
            str(out),
            "--json",
            str(sidecar),
            "--quiet",
        ]
    )

    assert rc == 0
    embedded = extract_payload(out.read_text(encoding="utf-8"))
    assert embedded["changes"]["baseline"]["taken_at"] is None
    assert embedded["meta"]["compared_to"]["taken_at"] is None
    assert embedded == json.loads(sidecar.read_text(encoding="utf-8"))


def test_no_compare_flag_means_no_changes_section(tmp_path):
    snap = _write_json(tmp_path / "snap.json", _cja_compare_snapshot())
    out = tmp_path / "plain.html"
    rc = main([str(snap), "--output", str(out), "--quiet"])
    assert rc == 0
    payload = extract_payload(out.read_text(encoding="utf-8"))
    assert "changes" not in payload
    assert "compared_to" not in payload["meta"]


def test_compare_to_platform_mismatch_exits_3(tmp_path, capsys):
    rc = main(
        [
            str(FIXTURES / "cja_snapshot_clean.json"),
            "--compare-to",
            str(FIXTURES / "aa_snapshot_clean.json"),
            "--output",
            str(tmp_path / "out.html"),
            "--quiet",
        ]
    )
    assert rc == 3
    assert "platform mismatch" in capsys.readouterr().err


def _with_failed_segments(snapshot):
    row = {"Status": "Segments inventory unavailable", "Data View ID": "dv_cmp", "Note": "see logs"}
    return {**snapshot, "segments": {"segments": [row]}}


def test_a_report_says_which_inventory_the_export_could_not_fetch(tmp_path, capsys):
    snap = _write_json(tmp_path / "snap.json", _with_failed_segments(_cja_compare_snapshot()))
    out = tmp_path / "o.html"
    sidecar = tmp_path / "o.json"
    assert main([str(snap), "--output", str(out), "--json", str(sidecar), "--quiet"]) == 0
    assert (
        "sdr-visualizer: warning: cja_auto_sdr could not fetch the segments, "
        "so the report does not show them"
    ) in capsys.readouterr().err
    assert "Not in this export: segments (could not be fetched)" in out.read_text(encoding="utf-8")
    assert json.loads(sidecar.read_text())["meta"]["not_fetched"] == ["segments"]


def test_a_complete_export_has_no_note_about_inventories(tmp_path, capsys):
    snap = _write_json(tmp_path / "snap.json", _cja_compare_snapshot())
    out = tmp_path / "o.html"
    assert main([str(snap), "--output", str(out), "--quiet"]) == 0
    assert capsys.readouterr().err == ""
    html = out.read_text(encoding="utf-8")
    assert "Not in this export" not in html and "not_fetched" not in html


@pytest.mark.parametrize("failed", ["baseline", "primary"])
def test_compare_to_refuses_a_snapshot_with_a_failed_inventory(tmp_path, capsys, failed):
    """A comparison would show every segment as added or removed."""
    good, bad = _cja_compare_snapshot(), _with_failed_segments(_cja_compare_snapshot())
    old = _write_json(tmp_path / "old.json", bad if failed == "baseline" else good)
    new = _write_json(tmp_path / "new.json", good if failed == "baseline" else bad)
    out = tmp_path / "o.html"
    assert main([str(new), "--compare-to", str(old), "--output", str(out), "--quiet"]) == 3
    err = capsys.readouterr().err
    assert (
        "could not fetch the segments" in err and ("old" if failed == "baseline" else "new") in err
    )
    assert "segment_id" not in err
    assert not out.exists()


def test_compare_to_refuses_a_snapshot_whose_dimensions_could_not_be_fetched(tmp_path, capsys):
    coverage = {"families": [{"family": "dimensions", "state": "failed"}]}
    old = _write_json(tmp_path / "old.json", _cja_compare_snapshot())
    new = _write_json(tmp_path / "new.json", {**_cja_compare_snapshot(), "coverage": coverage})
    out = tmp_path / "o.html"
    assert main([str(new), "--compare-to", str(old), "--output", str(out), "--quiet"]) == 3
    assert "could not fetch the dimensions" in capsys.readouterr().err
    assert not out.exists()


def test_trend_skips_a_snapshot_with_a_failed_inventory(tmp_path, capsys):
    series = tmp_path / "series"
    series.mkdir()
    for day in (1, 2, 3):
        snapshot = _cja_compare_snapshot()
        if day == 2:
            snapshot = _with_failed_segments(snapshot)
        _write_json(series / f"s_2026-04-0{day}.json", snapshot)
    out = tmp_path / "o.html"
    assert main([str(series), "--trend", "--output", str(out), "--quiet"]) == 0
    err = capsys.readouterr().err
    assert "skipping" in err and "s_2026-04-02.json" in err
    assert "could not fetch the segments" in err and "segment_id" not in err


def test_compare_to_rejects_stdin(tmp_path, capsys):
    snap = _write_json(tmp_path / "snap.json", _cja_compare_snapshot())
    rc = main([str(snap), "--compare-to", "-", "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 3
    assert "stdin" in capsys.readouterr().err


def test_compare_to_missing_path_exits_3(tmp_path, capsys):
    snap = _write_json(tmp_path / "snap.json", _cja_compare_snapshot())
    rc = main(
        [
            str(snap),
            "--compare-to",
            str(tmp_path / "nope.json"),
            "--output",
            str(tmp_path / "o.html"),
            "--quiet",
        ]
    )
    assert rc == 3
    assert "snapshot path not found" in capsys.readouterr().err


def test_compare_to_instance_mismatch_exits_3(tmp_path, capsys):
    # Instance divergence is fatal, matching --trend: comparing different data
    # views / report suites would diff unrelated inventories.
    old = _write_json(tmp_path / "old.json", _cja_compare_snapshot(dv_id="dv_other"))
    new = _write_json(tmp_path / "new.json", _cja_compare_snapshot(dv_id="dv_cmp"))
    rc = main([str(new), "--compare-to", str(old), "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 3
    assert "instance mismatch" in capsys.readouterr().err


def test_compare_to_instance_mismatch_allowed_with_flag(tmp_path, capsys):
    # Explicit opt-in restores the cross-instance comparison (e.g. staging vs
    # prod drift): the run proceeds with a warning instead of exiting 3.
    old = _write_json(tmp_path / "old.json", _cja_compare_snapshot(dv_id="dv_other"))
    new = _write_json(tmp_path / "new.json", _cja_compare_snapshot(dv_id="dv_cmp"))
    rc = main(
        [
            str(new),
            "--compare-to",
            str(old),
            "--allow-instance-mismatch",
            "--output",
            str(tmp_path / "o.html"),
            "--quiet",
        ]
    )
    assert rc == 0
    err = capsys.readouterr().err
    assert "different instances" in err
    assert "allow-instance-mismatch" in err


def test_compare_to_directory_resolves_latest(tmp_path):
    base_dir = tmp_path / "baselines"
    base_dir.mkdir()
    _write_json(base_dir / "snapshot_2026-01-01T00-00-00.json", _cja_compare_snapshot("Old Name"))
    _write_json(base_dir / "snapshot_2026-06-01T00-00-00.json", _cja_compare_snapshot("Metric One"))
    new = _write_json(tmp_path / "new.json", _cja_compare_snapshot("Metric One"))
    out = tmp_path / "out.html"
    rc = main([str(new), "--compare-to", str(base_dir), "--output", str(out), "--quiet"])
    assert rc == 0
    payload = extract_payload(out.read_text(encoding="utf-8"))
    # Latest baseline has the same name, so nothing is modified. If the old
    # one had been picked, metrics/m1 would report a name change.
    assert payload["changes"]["modified"] == []
    assert payload["meta"]["compared_to"]["source"].endswith("snapshot_2026-06-01T00-00-00.json")


def test_compare_to_directory_honors_at(tmp_path):
    # --at resolves a --compare-to baseline directory the same way it resolves
    # the primary directory: to the snapshot at or before the target, not latest.
    base_dir = tmp_path / "baselines"
    base_dir.mkdir()
    _write_json(base_dir / "snapshot_2026-01-01T00-00-00.json", _cja_compare_snapshot("Old Name"))
    _write_json(base_dir / "snapshot_2026-06-01T00-00-00.json", _cja_compare_snapshot("Metric One"))
    new = _write_json(tmp_path / "new.json", _cja_compare_snapshot("Metric One"))
    out = tmp_path / "out.html"
    rc = main(
        [
            str(new),
            "--compare-to",
            str(base_dir),
            "--at",
            "2026-03-01",
            "--output",
            str(out),
            "--quiet",
        ]
    )
    assert rc == 0
    payload = extract_payload(out.read_text(encoding="utf-8"))
    # --at pins the baseline to the January snapshot ("Old Name"); comparing the
    # "Metric One" primary against it shows the rename. Latest (June) shows none.
    assert payload["changes"]["modified"][0]["fields"] == [
        {"field": "name", "old": "Old Name", "new": "Metric One"}
    ]
    assert payload["meta"]["compared_to"]["source"].endswith("snapshot_2026-01-01T00-00-00.json")


def _trend_dir(tmp_path, names_and_metric_lists):
    d = tmp_path / "series"
    d.mkdir()
    for name, metrics in names_and_metric_lists:
        snap = _cja_compare_snapshot()
        snap["metrics"] = metrics
        _write_json(d / name, snap)
    return d


def test_trend_embeds_trend_section(tmp_path):
    d = _trend_dir(
        tmp_path,
        [
            (
                "snapshot_2026-01-01T00-00-00.json",
                [{"id": "metrics/m1", "name": "One", "description": "d"}],
            ),
            (
                "snapshot_2026-02-01T00-00-00.json",
                [
                    {"id": "metrics/m1", "name": "One", "description": "d"},
                    {"id": "metrics/m2", "name": "Two", "description": "d"},
                ],
            ),
            (
                "snapshot_2026-03-01T00-00-00.json",
                [{"id": "metrics/m2", "name": "Two", "description": "d"}],
            ),
        ],
    )
    out = tmp_path / "trend.html"
    rc = main([str(d), "--trend", "--output", str(out), "--quiet"])
    assert rc == 0
    payload = extract_payload(out.read_text(encoding="utf-8"))
    trend = payload["trend"]
    assert len(trend["snapshots"]) == 3
    assert [s["aggregates"]["metrics"] for s in trend["snapshots"]] == [1, 2, 1]
    assert len(trend["intervals"]) == 2
    assert trend["intervals"][0]["added"] == ["metrics/m2"]
    assert trend["intervals"][1]["removed"] == ["metrics/m1"]
    assert trend["capped"] is False
    # The primary report is the newest snapshot.
    ids = {c["id"] for c in payload["components"]}
    assert ids == {"metrics/m2"}


def test_no_trend_flag_means_no_trend_section(tmp_path):
    snap = _write_json(tmp_path / "snap.json", _cja_compare_snapshot())
    out = tmp_path / "plain.html"
    rc = main([str(snap), "--output", str(out), "--quiet"])
    assert rc == 0
    assert "trend" not in extract_payload(out.read_text(encoding="utf-8"))


def test_trend_with_file_input_exits_3(tmp_path, capsys):
    snap = _write_json(tmp_path / "snap.json", _cja_compare_snapshot())
    rc = main([str(snap), "--trend", "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 3
    assert "snapshot directory" in capsys.readouterr().err


def test_trend_with_compare_to_exits_3(tmp_path):
    d = _trend_dir(
        tmp_path,
        [
            ("snapshot_2026-01-01T00-00-00.json", []),
            ("snapshot_2026-02-01T00-00-00.json", []),
        ],
    )
    other = _write_json(tmp_path / "b.json", _cja_compare_snapshot())
    with pytest.raises(SystemExit) as exc_info:
        main([str(d), "--trend", "--compare-to", str(other), "--quiet"])
    assert exc_info.value.code == 3


def test_trend_with_dataview_exits_3():
    with pytest.raises(SystemExit) as exc_info:
        main(["--dataview", "dv_1", "--trend", "--quiet"])
    assert exc_info.value.code == 3


def test_trend_fewer_than_two_snapshots_exits_3(tmp_path, capsys):
    d = _trend_dir(
        tmp_path,
        [("snapshot_2026-01-01T00-00-00.json", [])],
    )
    rc = main([str(d), "--trend", "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 3
    assert "at least 2" in capsys.readouterr().err


def test_trend_with_no_usable_snapshots_exits_3(tmp_path, capsys):
    d = tmp_path / "series"
    d.mkdir()
    _write_json(d / "snapshot_2026-01-01T00-00-00.json", {"not": "a snapshot"})
    _write_json(d / "snapshot_2026-02-01T00-00-00.json", {"still": "not a snapshot"})

    rc = main([str(d), "--trend", "--output", str(tmp_path / "o.html"), "--quiet"])

    assert rc == 3
    err = capsys.readouterr().err
    assert err.count("warning: skipping") == 2
    assert "at least 2 usable snapshots" in err


_AA_SNAP = {"report_suite": {"rsid": "test"}, "dimensions": [], "metrics": []}


def test_trend_mixed_platform_without_declaration_exits_3(tmp_path, capsys):
    # Platform is declarable, so a directory mixing CJA and AA without
    # --platform is ambiguous: refuse rather than guess a majority (mirrors
    # --compare-to's platform-mismatch error).
    d = _trend_dir(
        tmp_path,
        [
            ("snapshot_2026-01-01T00-00-00.json", []),
            ("snapshot_2026-02-01T00-00-00.json", []),
        ],
    )
    _write_json(d / "snapshot_2026-03-01T00-00-00.json", _AA_SNAP)
    rc = main([str(d), "--trend", "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 3
    err = capsys.readouterr().err
    assert "mixes platforms" in err
    assert "--platform" in err


def test_trend_platform_declaration_selects_one_platform(tmp_path, capsys):
    # With --platform, the non-matching snapshot fails to adapt and is skipped,
    # leaving a clean single-platform series.
    d = _trend_dir(
        tmp_path,
        [
            (
                "snapshot_2026-01-01T00-00-00.json",
                [{"id": "metrics/m1", "name": "One", "description": "d"}],
            ),
            (
                "snapshot_2026-02-01T00-00-00.json",
                [{"id": "metrics/m1", "name": "One", "description": "d"}],
            ),
        ],
    )
    _write_json(d / "snapshot_2026-03-01T00-00-00.json", _AA_SNAP)
    out = tmp_path / "o.html"
    rc = main([str(d), "--trend", "--platform", "cja", "--output", str(out), "--quiet"])
    assert rc == 0
    assert "skipping" in capsys.readouterr().err  # AA snapshot failed CJA adaptation
    payload = extract_payload(out.read_text(encoding="utf-8"))
    assert len(payload["trend"]["snapshots"]) == 2


def test_trend_platform_selection_happens_before_sixty_snapshot_cap(tmp_path, capsys):
    series = tmp_path / "series"
    series.mkdir()
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for index in range(2):
        stamp = (start + timedelta(hours=index)).strftime("%Y-%m-%dT%H-%M-%S")
        _write_json(
            series / f"snapshot_{stamp}.json",
            _cja_trend_snapshot("dv_cja", [f"metrics/m{index}"]),
        )
    for index in range(60):
        stamp = (start + timedelta(hours=index + 2)).strftime("%Y-%m-%dT%H-%M-%S")
        aa_snapshot = {
            "report_suite": {"rsid": "aa_newer"},
            "dimensions": [],
            "metrics": [],
        }
        _write_json(series / f"snapshot_{stamp}.json", aa_snapshot)
    output = tmp_path / "out.html"

    rc = main(
        [
            str(series),
            "--trend",
            "--platform",
            "cja",
            "--output",
            str(output),
            "--quiet",
        ]
    )

    assert rc == 0
    payload = extract_payload(output.read_text(encoding="utf-8"))
    assert len(payload["trend"]["snapshots"]) == 2
    assert payload["trend"]["capped"] is False
    assert "capped at 60 snapshots" not in capsys.readouterr().err


def _cja_trend_snapshot(dv_id, metric_ids):
    return {
        "metadata": {"Data View ID": dv_id, "Data View Name": dv_id},
        "data_view": {"id": dv_id},
        "metrics": [{"id": mid, "name": mid, "description": "d"} for mid in metric_ids],
        "dimensions": [],
        "segments": {"segments": []},
        "calculated_metrics": {"metrics": []},
    }


def test_trend_mixed_instance_exits_3(tmp_path, capsys):
    # A directory mixing two data views of the same platform is refused rather
    # than diffing unrelated inventories, the same way --compare-to refuses an
    # instance mismatch.
    d = tmp_path / "series"
    d.mkdir()
    _write_json(d / "snapshot_2026-01-01T00-00-00.json", _cja_trend_snapshot("dv_main", ["m1"]))
    _write_json(
        d / "snapshot_2026-02-01T00-00-00.json", _cja_trend_snapshot("dv_main", ["m1", "m2"])
    )
    _write_json(
        d / "snapshot_2026-03-01T00-00-00.json", _cja_trend_snapshot("dv_other", ["x1", "x2"])
    )
    rc = main([str(d), "--trend", "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 3
    err = capsys.readouterr().err
    assert "mixes data views / report suites" in err
    assert "dv_main" in err and "dv_other" in err


def test_trend_mixed_instance_allowed_with_flag(tmp_path, capsys):
    # Explicit opt-in lets a mixed-instance directory chart anyway, with a
    # warning; every usable snapshot is included.
    d = tmp_path / "series"
    d.mkdir()
    _write_json(d / "snapshot_2026-01-01T00-00-00.json", _cja_trend_snapshot("dv_main", ["m1"]))
    _write_json(
        d / "snapshot_2026-02-01T00-00-00.json", _cja_trend_snapshot("dv_main", ["m1", "m2"])
    )
    _write_json(
        d / "snapshot_2026-03-01T00-00-00.json", _cja_trend_snapshot("dv_other", ["x1", "x2"])
    )
    out = tmp_path / "o.html"
    rc = main([str(d), "--trend", "--allow-instance-mismatch", "--output", str(out), "--quiet"])
    assert rc == 0
    err = capsys.readouterr().err
    assert "mixes data views / report suites" in err
    assert "allow-instance-mismatch" in err
    payload = extract_payload(out.read_text(encoding="utf-8"))
    assert len(payload["trend"]["snapshots"]) == 3


def test_trend_snapshot_with_bad_scalar_skipped_not_aborted(tmp_path, capsys):
    # A non-numeric scalar makes the adapter raise ValueError. Trend mode must
    # warn and skip that one snapshot, not abort the whole build with exit 1.
    d = _trend_dir(
        tmp_path,
        [
            (
                "snapshot_2026-01-01T00-00-00.json",
                [{"id": "metrics/m1", "name": "One", "description": "d"}],
            ),
            (
                "snapshot_2026-02-01T00-00-00.json",
                [
                    {"id": "metrics/m1", "name": "One", "description": "d"},
                    {"id": "metrics/m2", "name": "Two", "description": "d"},
                ],
            ),
        ],
    )
    bad = _cja_compare_snapshot()
    bad["calculated_metrics"] = {
        "metrics": [{"metric_id": "cm/c1", "name": "C", "complexity_score": "high"}]
    }
    _write_json(d / "snapshot_2026-03-01T00-00-00.json", bad)
    out = tmp_path / "o.html"
    rc = main([str(d), "--trend", "--output", str(out), "--quiet"])
    assert rc == 0
    err = capsys.readouterr().err
    assert "skipping" in err
    assert "snapshot_2026-03-01T00-00-00.json" in err
    payload = extract_payload(out.read_text(encoding="utf-8"))
    assert len(payload["trend"]["snapshots"]) == 2


def _snapshot_with_component_count(target: int) -> dict:
    """A valid CJA snapshot whose final payload component_count is target."""
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    base_payload = build_payload_with_options(build_implementation(snap, source="x"))
    non_metric = base_payload["meta"]["component_count"] - len(snap["metrics"])
    base = snap["metrics"][0]
    snap["metrics"] = [
        {**base, "id": f"metrics/gen_{i:05d}", "name": f"Generated Metric {i}"}
        for i in range(target - non_metric)
    ]
    return snap


def _extreme_snapshot() -> dict:
    """A valid CJA snapshot inflated past the Q4 threshold (more than 10,000 components)."""
    return _snapshot_with_component_count(10_001)


def test_extreme_size_warns_but_builds(tmp_path, capsys):
    src = tmp_path / "extreme.json"
    src.write_text(json.dumps(_extreme_snapshot()), encoding="utf-8")
    out = tmp_path / "report.html"
    rc = main([str(src), "--output", str(out), "--quiet"])
    assert rc == 0
    assert out.exists()
    err = capsys.readouterr().err
    # The warning states the size and that the graph view needs opt-in —
    # and --quiet must NOT suppress it (warnings are never quiet-gated).
    assert "warning:" in err
    assert "components" in err
    assert "--max-graph-nodes" in err


def test_normal_size_does_not_warn(tmp_path, capsys):
    out = tmp_path / "report.html"
    rc = main([str(FIXTURES / "cja_snapshot_clean.json"), "--output", str(out), "--quiet"])
    assert rc == 0
    assert "components" not in capsys.readouterr().err


def test_q4_warns_above_10000(tmp_path, capsys):
    src = tmp_path / "s.json"
    src.write_text(json.dumps(_snapshot_with_component_count(10_001)), encoding="utf-8")
    rc = main([str(src), "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 0
    err = capsys.readouterr().err
    assert "10,001 components" in err
    assert "--max-graph-nodes" in err


def test_q4_silent_at_10000(tmp_path, capsys):
    src = tmp_path / "s.json"
    src.write_text(json.dumps(_snapshot_with_component_count(10_000)), encoding="utf-8")
    rc = main([str(src), "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 0
    assert "--max-graph-nodes" not in capsys.readouterr().err


def test_q4_fires_once_under_compare_to(tmp_path, capsys):
    primary = tmp_path / "primary.json"
    primary.write_text(json.dumps(_snapshot_with_component_count(10_001)), encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        (FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rc = main(
        [
            str(primary),
            "--compare-to",
            str(baseline),
            "--output",
            str(tmp_path / "o.html"),
            "--quiet",
        ]
    )
    assert rc == 0
    err = capsys.readouterr().err
    assert err.count("--max-graph-nodes") == 1
    assert "10,001 components" in err


def test_q4_fires_once_under_trend(tmp_path, capsys):
    d = tmp_path / "series"
    d.mkdir()
    older = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    newer = _snapshot_with_component_count(10_001)
    _write_json(d / "snapshot_2026-01-01T00-00-00.json", older)
    _write_json(d / "snapshot_2026-02-01T00-00-00.json", newer)
    rc = main([str(d), "--trend", "--output", str(tmp_path / "o.html"), "--quiet"])
    assert rc == 0
    err = capsys.readouterr().err
    assert err.count("--max-graph-nodes") == 1
    assert "10,001 components" in err


def test_newer_generator_version_prints_compat_warning(tmp_path, capsys):
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["metadata"]["Tool Version"] = "99.\n0.0"
    src = tmp_path / "newer.json"
    src.write_text(json.dumps(snap), encoding="utf-8")
    rc = main([str(src), "--output", str(tmp_path / "r.html"), "--quiet"])
    assert rc == 0
    err = capsys.readouterr().err
    assert "warning:" in err
    assert "99.\\u000A0.0" in err
    assert err.count("\n") == 1


def test_newer_compare_baseline_generator_version_warns_with_tested_primary(tmp_path, capsys):
    primary_snapshot = _cja_compare_snapshot()
    primary_snapshot["metadata"]["Tool Version"] = "3.11.7"
    baseline_snapshot = _cja_compare_snapshot()
    baseline_snapshot["metadata"]["Tool Version"] = "99.\r0.0"
    primary = _write_json(tmp_path / "primary.json", primary_snapshot)
    baseline = _write_json(tmp_path / "baseline.json", baseline_snapshot)

    rc = main(
        [
            str(primary),
            "--compare-to",
            str(baseline),
            "--output",
            str(tmp_path / "report.html"),
            "--quiet",
        ]
    )

    assert rc == 0
    err = capsys.readouterr().err
    assert err.count("snapshot generator version 99.\\u000D0.0") == 1
    assert "\r" not in err


def test_trend_compatibility_warnings_cover_history_once_in_input_order(tmp_path, capsys):
    directory = tmp_path / "series"
    directory.mkdir()
    for index, version in enumerate(["98.\n0.0", "99.\r0.0", "98.\n0.0", "3.11.7"]):
        snapshot = _cja_trend_snapshot("dv_cja", [f"metrics/m{index}"])
        snapshot["metadata"]["Tool Version"] = version
        _write_json(
            directory / f"snapshot_2026-01-0{index + 1}T00-00-00.json",
            snapshot,
        )

    rc = main([str(directory), "--trend", "--output", str(tmp_path / "report.html"), "--quiet"])

    assert rc == 0
    err = capsys.readouterr().err
    assert err.count("snapshot generator version 98.\\u000A0.0") == 1
    assert err.count("snapshot generator version 99.\\u000D0.0") == 1
    assert err.index("98.\\u000A0.0") < err.index("99.\\u000D0.0")
    assert err.count("\n") == 2
    assert "\r" not in err


def test_trend_ambiguous_member_is_skipped_without_compat_warning(tmp_path, capsys):
    directory = tmp_path / "series"
    directory.mkdir()
    for day in (1, 3):
        snapshot = _cja_trend_snapshot("dv_cja", [f"metrics/m{day}"])
        snapshot["metadata"]["Tool Version"] = "3.11.7"
        _write_json(directory / f"snapshot_2026-01-0{day}T00-00-00.json", snapshot)
    hybrid = _cja_trend_snapshot("dv_cja", ["metrics/ambiguous"])
    hybrid["metadata"]["Tool Version"] = "99.0.0"
    hybrid["report_suite"] = {"rsid": "dv_cja"}
    _write_json(directory / "snapshot_2026-01-02T00-00-00.json", hybrid)

    rc = main([str(directory), "--trend", "--output", str(tmp_path / "report.html"), "--quiet"])

    assert rc == 0
    err = capsys.readouterr().err
    assert "matches both CJA and AA" in err
    assert "snapshot generator version 99.0.0" not in err


def test_trend_ambiguous_member_still_obeys_usable_underflow(tmp_path, capsys):
    directory = tmp_path / "series"
    directory.mkdir()
    valid = _cja_trend_snapshot("dv_cja", ["metrics/valid"])
    hybrid = _cja_trend_snapshot("dv_cja", ["metrics/ambiguous"])
    hybrid["report_suite"] = {"rsid": "dv_cja"}
    _write_json(directory / "snapshot_2026-01-01T00-00-00.json", valid)
    _write_json(directory / "snapshot_2026-01-02T00-00-00.json", hybrid)
    output = tmp_path / "report.html"

    rc = main([str(directory), "--trend", "--output", str(output), "--quiet"])

    assert rc == 3
    assert not output.exists()
    err = capsys.readouterr().err
    assert "matches both CJA and AA" in err
    assert "at least 2 usable snapshots" in err


def test_trend_section_covers_the_sixty_newest_and_keeps_one_inventory(tmp_path):
    from sdr_visualizer.adapters.cja import adapt
    from sdr_visualizer.analysis.trend import build_trend
    from sdr_visualizer.cli.main import _build_parser, _load_trend

    base = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    members = []
    for index in range(62):
        snapshot = json.loads(json.dumps(base))
        snapshot["metrics"][0]["description"] = f"Version {index}"
        if index % 2:
            snapshot["dimensions"] = snapshot["dimensions"][1:]
        source = tmp_path / f"s_2026-{1 + index // 28:02d}-{1 + index % 28:02d}T00-00-00.json"
        _write_json(source, snapshot)
        members.append(adapt(snapshot, source=str(source)))

    newest, trend, series = _load_trend(_build_parser().parse_args([str(tmp_path), "--trend"]))

    assert trend == build_trend(members[-60:], capped=True)
    assert len(trend["intervals"]) == 59
    assert newest is series[-1] and newest.metrics and newest.raw
    # The older snapshots of a long series do not stay in memory.
    assert all(not member.metrics and not member.raw for member in series[:-1])


def test_capped_out_trend_member_does_not_emit_compatibility_warning(tmp_path, capsys):
    directory = tmp_path / "series"
    directory.mkdir()
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for index in range(61):
        snapshot = _cja_trend_snapshot("dv_cja", [f"metrics/m{index}"])
        snapshot["metadata"]["Tool Version"] = "99.0.0" if index == 0 else "3.11.7"
        stamp = (start + timedelta(hours=index)).strftime("%Y-%m-%dT%H-%M-%S")
        _write_json(directory / f"snapshot_{stamp}.json", snapshot)

    rc = main([str(directory), "--trend", "--output", str(tmp_path / "report.html"), "--quiet"])

    assert rc == 0
    err = capsys.readouterr().err
    assert "capped at 60 snapshots" in err
    assert "snapshot generator version 99.0.0" not in err


def test_tested_generator_version_does_not_warn(tmp_path, capsys):
    rc = main(
        [
            str(FIXTURES / "cja_snapshot_clean.json"),
            "--output",
            str(tmp_path / "r.html"),
            "--quiet",
        ]
    )
    assert rc == 0
    assert "generator version" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("platform", "version", "warns"),
    [
        ("cja", "3.17.0", False),
        ("cja", "3.17.1", True),
        ("aa", "1.28.0", False),
        ("aa", "1.28.1", True),
    ],
)
def test_catalog_generator_warning_boundary(platform, version, warns, tmp_path, capsys):
    snapshot = json.loads(
        (FIXTURES / f"{platform}_snapshot_clean.json").read_text(encoding="utf-8")
    )
    if platform == "cja":
        snapshot["metadata"]["Tool Version"] = version
    else:
        snapshot["tool_version"] = version
    source = _write_json(tmp_path / "snapshot.json", snapshot)
    output = tmp_path / "report.html"

    assert main([str(source), "--output", str(output), "--quiet"]) == 0
    assert output.is_file()
    stderr = capsys.readouterr().err
    if warns:
        assert f"snapshot generator version {version}" in stderr
        assert "newer" in stderr
    else:
        assert "generator version" not in stderr
