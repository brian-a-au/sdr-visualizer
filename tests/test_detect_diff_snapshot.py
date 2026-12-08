"""Diff snapshots from the generators are not sdr-visualizer input (mirrors sdr-grader #208)."""

from __future__ import annotations

import json

import pytest

from sdr_visualizer.core.exceptions import InvalidSnapshotError, UnknownPlatformError
from sdr_visualizer.core.visualizer import build_implementation
from sdr_visualizer.input.detect import diff_snapshot_tool

AA_DIFF_SNAPSHOT = {
    "schema": "aa-sdr-snapshot/v4",
    "captured_at": "2026-01-01T00:00:00Z",
    "collected_components": ["dimensions", "metrics"],
    "components": {"dimensions": [], "metrics": []},
    "rsid": "prod_us",
}
CJA_DIFF_SNAPSHOT = {
    "snapshot_version": "2.0",
    "created_at": "2026-01-01T00:00:00Z",
    "data_view_id": "dv_prod_web",
    "data_view_name": "Prod Web",
    "owner": "someone",
    "description": "",
    "metrics": [],
    "dimensions": [],
    "metadata": {"tool_version": "3.14.1", "metrics_count": 0, "dimensions_count": 0},
}
AA_MESSAGE = (
    "this file is an aa_auto_sdr diff snapshot (written with --snapshot), which "
    "sdr-visualizer does not read; use the SDR JSON file that aa_auto_sdr writes "
    "with --format json"
)
CJA_MESSAGE = AA_MESSAGE.replace("aa_auto_sdr", "cja_auto_sdr")


@pytest.mark.parametrize(
    ("snapshot", "message"),
    [(AA_DIFF_SNAPSHOT, AA_MESSAGE), (CJA_DIFF_SNAPSHOT, CJA_MESSAGE)],
    ids=["aa", "cja"],
)
@pytest.mark.parametrize("platform", [None, "aa", "cja"])
def test_a_diff_snapshot_is_named_and_the_right_file_is_given(snapshot, message, platform):
    with pytest.raises(InvalidSnapshotError) as excinfo:
        build_implementation(dict(snapshot), source="x.json", platform=platform)
    assert str(excinfo.value) == message


def test_a_diff_snapshot_message_does_not_echo_the_file():
    for snapshot in (
        {**AA_DIFF_SNAPSHOT, "schema": "aa-sdr-snapshot/v9\x1b[31m", "rsid": "secret_suite"},
        {**CJA_DIFF_SNAPSHOT, "snapshot_version": "9.9", "data_view_id": "secret_view"},
    ):
        with pytest.raises(InvalidSnapshotError) as excinfo:
            build_implementation(snapshot, source="x.json")
        text = str(excinfo.value)
        assert "secret" not in text
        assert "\x1b" not in text
        assert "v9" not in text and "9.9" not in text


@pytest.mark.parametrize(
    "snapshot",
    [
        # A readable file keeps its normal path even if it carries a marker key.
        {"schema": "aa-sdr-snapshot/v4", "report_suite": {"rsid": "r"}, "dimensions": [],
         "metrics": []},
        {"snapshot_version": "1.0", "data_view_id": "dv",
         "metadata": {"Data View ID": "dv"}, "dimensions": [], "metrics": []},
    ],
    ids=["aa", "cja"],
)  # fmt: skip
def test_a_readable_file_with_a_marker_key_is_still_read(snapshot):
    assert diff_snapshot_tool(snapshot) is None
    assert build_implementation(snapshot, source="x.json").instance_id


@pytest.mark.parametrize(
    "snapshot",
    [
        {"schema": "something-else/v1"},
        {"schema": 4},
        {"snapshot_version": "1.0"},
        {"data_view_id": "dv"},
        {},
    ],
)
def test_other_unknown_shapes_keep_the_detection_error(snapshot):
    with pytest.raises(UnknownPlatformError, match="could not auto-detect platform"):
        build_implementation(snapshot, source="x.json")


@pytest.mark.parametrize("extra", [[], ["--platform", "aa"]])
def test_cli_names_a_diff_snapshot(tmp_path, capsys, extra):
    from sdr_visualizer.cli.exit_codes import INPUT_VALIDATION_ERROR
    from sdr_visualizer.cli.main import main

    path = tmp_path / "prod_us.snapshot.json"
    path.write_text(json.dumps(AA_DIFF_SNAPSHOT), encoding="utf-8")
    html = tmp_path / "out.html"
    assert main([str(path), "--output", str(html), *extra]) == INPUT_VALIDATION_ERROR
    assert AA_MESSAGE in capsys.readouterr().err
    assert not html.exists()


def test_a_non_object_input_is_not_a_diff_snapshot():
    assert diff_snapshot_tool(["schema", "aa-sdr-snapshot/v4"]) is None
