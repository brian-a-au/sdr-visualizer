"""No text from a file, a filename or an option may control the terminal."""

from __future__ import annotations

import ast
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

import sdr_visualizer
from sdr_visualizer.cli.exit_codes import INPUT_VALIDATION_ERROR, RUNTIME_ERROR, SUCCESS
from sdr_visualizer.cli.main import main
from sdr_visualizer.core.terminal import visible_text

CLEAN = (Path(__file__).parent / "fixtures" / "cja_snapshot_clean.json").read_text(encoding="utf-8")
# A color code, a line that looks like one of ours, a code above U+007F, and a mark
# that turns the direction of the text after it.
BAD = "\x1b[31m\nsdr-visualizer: wrote fake\x9b2J\u202e"
SHOWN = "\\u001B[31m\\u000Asdr-visualizer: wrote fake\\u009B2J\\u202E"


def _write(name: str, text: str) -> str:
    Path(name).parent.mkdir(exist_ok=True)
    Path(name).write_text(text, encoding="utf-8")
    return name


def _folder(name: str, text: str) -> str:
    _write("d/s_2026-04-01.json", CLEAN)
    _write("d/s_2026-04-02.json", CLEAN)
    _write(f"d/{name}.json", text)
    return "d"


def _failed_fetch() -> str:
    """What cja_auto_sdr writes when it could not fetch the metrics."""
    coverage = {"families": [{"family": "metrics", "state": "failed"}]}
    return json.dumps({**json.loads(CLEAN), "metrics": [], "coverage": coverage})


def _run(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    if "--output" not in arguments:
        arguments = [*arguments, "--output", "out.html"]
    try:
        code = main(arguments)
    except SystemExit as exc:
        code = int(exc.code or 0)
    captured = capsys.readouterr()
    assert captured.out == ""
    return code, captured.err


def _assert_harmless(err: str) -> None:
    assert SHOWN in err
    assert all(c == "\n" or c.isprintable() for c in err)
    assert not any(line.startswith("sdr-visualizer: wrote fake") for line in err.splitlines())


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([f"no{BAD}.json"], INPUT_VALIDATION_ERROR),
        (["ok.json", f"--x{BAD}"], INPUT_VALIDATION_ERROR),
        (["ok.json", "--compare-to", f"no{BAD}.json"], INPUT_VALIDATION_ERROR),
        (["ok.json", "--output", f"no{BAD}/x.html"], RUNTIME_ERROR),
        (["ok.json", "--json", f"no{BAD}/x.json"], RUNTIME_ERROR),
        (["--dataview", "dv_x", "--output", f"no{BAD}/x.html"], RUNTIME_ERROR),
    ],
    ids=["snapshot", "option", "compare-to", "output", "json", "live-output"],
)
def test_an_option_cannot_control_the_terminal(tmp_path, monkeypatch, capsys, options, expected):
    monkeypatch.chdir(tmp_path)
    _write("ok.json", CLEAN)
    code, err = _run(options, capsys)
    assert code == expected
    _assert_harmless(err)


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow these names")
@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        (lambda: [_write(f"bad{BAD}.json", "{")], INPUT_VALIDATION_ERROR),
        (lambda: [_folder(f"{BAD}_2026-04-03", "{")], INPUT_VALIDATION_ERROR),
        (lambda: [_folder(BAD, CLEAN)], SUCCESS),
        (lambda: [_folder(BAD, CLEAN), "--trend"], SUCCESS),
        (lambda: [_folder(f"{BAD}_2026-04-03", "{"), "--trend"], SUCCESS),
        (lambda: [_folder(f"{BAD}_2026-04-03", _failed_fetch()), "--trend"], SUCCESS),
        (
            lambda: [
                _write("ok.json", CLEAN),
                "--compare-to",
                _write(f"old{BAD}.json", _failed_fetch()),
            ],
            INPUT_VALIDATION_ERROR,
        ),
        (lambda: [_write("ok.json", CLEAN), "--output", f"out{BAD}.html"], SUCCESS),
        (lambda: [_write("ok.json", CLEAN), "--json", f"out{BAD}.json"], SUCCESS),
    ],
    ids=[
        "file",
        "folder",
        "folder-undated",
        "trend-undated",
        "trend-json",
        "trend-failed-fetch",
        "compare-failed-fetch",
        "output",
        "json",
    ],
)
def test_a_filename_cannot_control_the_terminal(
    tmp_path, monkeypatch, capsys, prepare: Callable[[], list[str]], expected
):
    monkeypatch.chdir(tmp_path)
    code, err = _run(prepare(), capsys)
    assert code == expected
    _assert_harmless(err)


@pytest.mark.parametrize(
    ("character", "shown"),
    [
        ("\u202e", "\\u202E"),
        ("\u2066", "\\u2066"),
        ("\u200b", "\\u200B"),
        ("\u2028", "\\u2028"),
        ("\ud800", "\\uD800"),
        ("\U000e0001", "\\U000E0001"),
    ],
)
def test_a_character_that_nobody_can_see_is_written_as_its_escape(character, shown):
    assert visible_text(f"a{character}b") == f"a{shown}b"


def test_an_ordinary_name_is_shown_as_it_is():
    text = "C:\\data\\Übersicht 売上\u3000日次 é\u00a0x 3.04\u202fPM 🙂.json"
    assert visible_text(text) == text


def test_every_message_goes_through_the_same_function():
    """A new message that calls print() itself would skip the escaping."""
    root = Path(sdr_visualizer.__file__).parent
    callers = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print"
    }
    assert callers == {"core/terminal.py"}
