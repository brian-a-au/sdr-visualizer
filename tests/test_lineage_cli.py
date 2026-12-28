"""Public lineage command contracts, using saved synthetic input."""

import os
from pathlib import Path

import pytest

from sdr_visualizer import __version__
from sdr_visualizer.cli import lineage

FIXTURE = Path(__file__).parent / "fixtures" / "cja_lineage_shared.json"


def test_saved_report_and_help(tmp_path, capsys):
    output = tmp_path / "lineage.html"
    assert lineage.main(["--saved", str(FIXTURE), "--output", str(output)]) == 0
    assert 'id="sdr-lineage-data"' in output.read_text()
    assert output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(SystemExit) as caught:
        lineage.main(["--help"])
    assert caught.value.code == 0
    help_text = capsys.readouterr().out
    assert "--output" in help_text
    assert "3.11.8 or newer" in help_text


def test_alias_preserves_source(tmp_path):
    source = tmp_path / "source.json"
    source.write_bytes(FIXTURE.read_bytes())
    assert lineage.main(["--saved", str(source), "--output", str(source)]) == 3
    assert source.read_bytes() == FIXTURE.read_bytes()


def test_missing_output_parent_fails_preflight_before_discovery(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(lineage, "acquire_saved", lambda *a, **k: calls.append(a))
    output = tmp_path / "missing" / "lineage.html"
    assert lineage.main(["--saved", str(FIXTURE), "--output", str(output)]) == 3
    assert "unsafe destination" in capsys.readouterr().err
    assert not calls
    assert not output.parent.exists()


def test_output_parent_that_cannot_be_inspected_fails_preflight(tmp_path, monkeypatch):
    from sdr_visualizer.cli import lineage_output

    original = os.stat

    def fail(path, *args, **kwargs):
        if path == tmp_path:
            raise PermissionError("private")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", fail)
    failure = lineage_output.validate_lineage_destination(tmp_path / "lineage.html")
    assert failure.code == lineage_output.LineageOutputFailureCode.UNSAFE_DESTINATION


@pytest.mark.parametrize(
    "args",
    [[], ["--live"], ["--saved", "x", "--profile", "x"], ["--saved", "x", "--scope-label", ""]],
)
def test_invalid_arguments_are_content_free(args, capsys):
    with pytest.raises(SystemExit) as caught:
        lineage.main(args)
    assert caught.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_bad_saved_input_has_actionable_private_error(tmp_path, capsys):
    source = tmp_path / "PRIVATE_CANARY.json"
    source.write_text("PRIVATE_CANARY")
    assert lineage.main(["--saved", str(source), "--output", str(tmp_path / "out.html")]) == 3
    error = capsys.readouterr().err
    assert "invalid-json" in error
    assert "PRIVATE_CANARY" not in error


def test_aa_snapshot_is_rejected(tmp_path, capsys):
    source = FIXTURE.with_name("aa_snapshot_messy.json")
    assert source.is_file()
    assert lineage.main(["--saved", str(source), "--output", str(tmp_path / "out.html")]) == 3
    error = capsys.readouterr().err
    assert "invalid-structure" in error
    assert "not AA or component snapshots" in error


def test_live_route_and_runtime_failures(tmp_path, monkeypatch, capsys):
    from sdr_visualizer.cli.lineage_output import LineageOutputFailure, LineageOutputFailureCode

    args = [
        "--live",
        "--binary",
        "/tmp/cja_auto_sdr",
        "--config-file",
        "/tmp/config.json",
        "--output",
        str(tmp_path / "out.html"),
        "--quiet",
    ]
    calls = []
    monkeypatch.setattr(lineage, "acquire_live", lambda *a, **kw: calls.append((a, kw)))
    monkeypatch.setattr(lineage, "render", lambda *a, **kw: "report")
    assert lineage.main(args) == 0
    assert calls[0][1]["config_file"] == Path("/tmp/config.json")
    assert capsys.readouterr().err == ""
    monkeypatch.setattr(
        lineage,
        "write_lineage_output",
        lambda *a, **kw: LineageOutputFailure(LineageOutputFailureCode.WRITE_FAILED),
    )
    assert lineage.main(args) == 1

    def fail(*a, **kw):
        raise ValueError("PRIVATE_CANARY")

    monkeypatch.setattr(lineage, "render", fail)
    assert lineage.main(args) == 1
    assert "PRIVATE_CANARY" not in capsys.readouterr().err
    with pytest.raises(SystemExit) as caught:
        lineage.main(["--live", "--binary", "/tmp/tool", "--config-file", "relative"])
    assert caught.value.code == 2


def test_live_version_warning_prints_even_when_quiet(tmp_path, monkeypatch, capsys):
    def acquire(*_a, on_warning, **_kw):
        on_warning("cja_auto_sdr 3.15.1 is newer than tested")

    monkeypatch.setattr(lineage, "acquire_live", acquire)
    monkeypatch.setattr(lineage, "render", lambda *a, **kw: "report")
    args = ["--live", "--binary", "/tmp/cja_auto_sdr", "--output", str(tmp_path / "out.html")]

    assert lineage.main([*args, "--quiet"]) == 0
    assert (
        capsys.readouterr().err
        == "cja-lineage: warning: cja_auto_sdr 3.15.1 is newer than tested\n"
    )


def test_module_version(monkeypatch, capsys):
    import runpy
    import sys

    monkeypatch.delitem(sys.modules, "sdr_visualizer.cli.lineage", raising=False)
    monkeypatch.setattr(sys, "argv", ["cja-lineage", "--version"])
    with pytest.raises(SystemExit) as caught:
        runpy.run_module("sdr_visualizer.cli.lineage", run_name="__main__")
    assert caught.value.code == 0
    assert f"cja-lineage {__version__}" in capsys.readouterr().out


@pytest.mark.parametrize("control", ["\u202e", "\u2066", "\u200f", "\u061c"])
def test_bidi_scope_label_rejected_before_discovery(tmp_path, monkeypatch, control):
    def acquire(*args, **kwargs):
        raise AssertionError("discovery must not run for an invalid scope label")

    monkeypatch.setattr(lineage, "acquire_saved", acquire)
    monkeypatch.setattr(lineage, "acquire_live", acquire)
    args = ["--saved", str(FIXTURE), "--output", str(tmp_path / "out.html")]
    with pytest.raises(SystemExit) as caught:
        lineage.main([*args, "--scope-label", f"Scope{control} x"])
    assert caught.value.code == 2
    assert not (tmp_path / "out.html").exists()
