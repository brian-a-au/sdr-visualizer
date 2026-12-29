"""Every option, in every mode, with every kind of difficult value.

The options come from the parsers, so a new one is covered without a change here. The
rules hold for all of them:

- the exit code is documented, and nothing is reported as an unexpected error;
- terminal text has no control or invisible character, whoever wrote it;
- a failed run names every file that it leaves, and no run leaves a temporary file;
- the JSON file follows its published schema;
- an option that changes nothing says so (NO_EFFECT names the ones that may not).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from sdr_visualizer.cli import lineage, main

FIXTURES = Path(__file__).parent / "fixtures"
CONTRACTS = Path(__file__).parent / "contracts"

SCHEMA = Draft202012Validator(
    json.loads((CONTRACTS.parents[1] / "docs" / "payload-schema.json").read_text(encoding="utf-8"))
)

DIFFICULT = {
    "empty": "",
    "space": " ",
    "dash": "-",
    "terminal": "\x1b[31mred\x07\r\n\u202egnp",
    "invisible": "a\u200b\ufeffb\U000e0041",
    "not-unicode": "a\udcffb",
    "long": "a" * 5000,
    "many-digits": "9" * 5000,
    "not-a-number": "nan",
    "missing-folder": "no/such/folder/file",
    "folder": ".",
    "device": "/dev/null",
    "first-year": "0001-01-01T00:00:00+14:00",
    "last-year": "9999-12-31T23:59:59-14:00",
}
# Options that choose a mode; the modes below set them.
CATALOG_MODES: dict[str, list[str]] = {
    "file": ["new.json"],
    "folder": ["series"],
    "stdin": ["-"],
    "compare": ["new.json", "--compare-to", "old.json"],
    "trend": ["series", "--trend"],
    "live": ["--dataview", "dv_contract"],
}
# (option, mode) pairs that change nothing and print nothing, each with its reason.
NO_EFFECT: dict[tuple[str, str], str] = {
    **{
        ("--platform", mode): "It confirms the platform that the snapshot shows."
        for mode in ("file", "folder", "stdin", "compare", "trend")
    },
    **{
        ("--allow-instance-mismatch", mode): "It permits a mismatch, and there is none."
        for mode in CATALOG_MODES
    },
}


EMPTY_IS_VALID = {"--title": "the report then has its usual title"}


def _options(parser: argparse.ArgumentParser) -> dict[str, argparse.Action]:
    return {
        action.option_strings[-1]: action
        for action in parser._actions
        if action.option_strings and action.dest not in ("help", "version")
    }


CATALOG = _options(main._build_parser())
LINEAGE = _options(lineage._build_parser())


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A working folder with snapshots, and no exporter on PATH."""
    new = json.loads((CONTRACTS / "cja_export.json").read_text(encoding="utf-8"))
    old = json.loads(json.dumps(new))
    old["metrics"].pop()
    (tmp_path / "new.json").write_text(json.dumps(new), encoding="utf-8")
    (tmp_path / "old.json").write_text(json.dumps(old), encoding="utf-8")
    (tmp_path / "series").mkdir()
    for day, snapshot in (("01", old), ("02", old), ("03", new)):
        path = tmp_path / "series" / f"CJA_{'2026-01-' + day}.json"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
    shutil.copy(CONTRACTS / "aa_export.json", tmp_path / "aa.json")
    shutil.copy(FIXTURES / "cja_lineage_enriched.json", tmp_path / "lineage.json")
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(
        main, "shell_cja", lambda _id, **_: (json.loads(json.dumps(new)), "cja_auto_sdr:dv")
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(
    command: Callable[[list[str]], int],
    argv: list[str],
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    keep: bool = False,
) -> tuple[int, str, dict[str, str]]:
    """Return the exit code, the terminal text and the files that the run wrote."""
    before = {path for path in folder.rglob("*") if path.is_file()}
    with (folder / "new.json").open(encoding="utf-8") as stdin:
        monkeypatch.setattr("sys.stdin", stdin)
        try:
            code = command(argv)
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 0
    captured = capsys.readouterr()
    written = {}
    for path in sorted({path for path in folder.rglob("*") if path.is_file()} - before):
        text = path.read_text(encoding="utf-8")
        written[path.name] = re.sub(r'("generated_at": ?|Z?)"?20\d\d-\d\d-\d\dT[\d:]+Z', "", text)
        if not keep:
            path.unlink()
    return code, captured.out + captured.err, written


def _broken_rules(
    code: int, text: str, written: dict[str, str], *, allowed_codes: set[int], paths: set[str]
) -> list[str]:
    problems = []
    if code not in allowed_codes:
        problems.append(f"exit code {code}")
    if "Traceback" in text or "unexpected error" in text:
        problems.append(text[-200:])
    raw = {
        f"U+{ord(character):04X}"
        for character in text
        if character != "\n" and unicodedata.category(character) in ("Cc", "Cf", "Cs", "Co")
    }
    if raw:
        problems.append(f"raw characters in the terminal text: {sorted(raw)}")
    unnamed = [name for name in written if f"wrote {name}" not in text]
    if code and unnamed:
        problems.append(f"a failed run left {unnamed} and did not say so")
    extra = {name for name in written if name not in paths and not name.startswith("visualize-")}
    if extra:
        problems.append(f"files that nobody asked for: {sorted(extra)}")
    return problems


@pytest.mark.parametrize("mode", CATALOG_MODES)
@pytest.mark.parametrize("option", [name for name, a in CATALOG.items() if a.nargs != 0])
def test_a_difficult_value_never_breaks_the_catalog_command(
    option: str, mode: str, folder: Path, monkeypatch, capsys
) -> None:
    problems = {}
    for kind, value in DIFFICULT.items():
        argv = [*CATALOG_MODES[mode], f"{option}={value}"]
        if option != "--output":
            argv += ["--output", "out.html"]
        run = _run(main.main, argv, folder, monkeypatch, capsys)
        broken = _broken_rules(*run, allowed_codes={0, 1, 3}, paths={"out.html", Path(value).name})
        if broken:
            problems[kind] = broken
    assert problems == {}


@pytest.mark.parametrize("option", [name for name, a in CATALOG.items() if a.nargs != 0])
def test_an_empty_value_is_refused(option: str, folder: Path, monkeypatch, capsys) -> None:
    """A shell variable that is not set gives an empty value, and that is a mistake."""
    argv = ["new.json", f"{option}="]
    code, _, _ = _run(main.main, argv, folder, monkeypatch, capsys)
    assert code == 3 or option in EMPTY_IS_VALID


@pytest.mark.parametrize("option", [name for name, a in LINEAGE.items() if a.nargs != 0])
def test_a_difficult_value_never_breaks_the_lineage_command(
    option: str, folder: Path, monkeypatch, capsys
) -> None:
    problems = {}
    for kind, value in DIFFICULT.items():
        argv = [f"{option}={value}"]
        if option != "--saved":
            argv += ["--saved", "lineage.json"]
        if option != "--output":
            argv += ["--output", "out.html"]
        run = _run(lineage.main, argv, folder, monkeypatch, capsys)
        broken = _broken_rules(
            *run, allowed_codes={0, 1, 2, 3}, paths={"out.html", Path(value).name}
        )
        if broken:
            problems[kind] = broken
    assert problems == {}


@pytest.mark.parametrize("option", [name for name, a in CATALOG.items() if a.nargs != 0])
def test_a_refused_option_is_refused_before_the_export(
    option: str, folder: Path, monkeypatch, capsys
) -> None:
    """A live export takes minutes, and its data is lost when the run ends after it."""
    export = main.shell_cja
    calls: list[str] = []
    monkeypatch.setattr(
        main, "shell_cja", lambda *a, **k: calls.append("export") or export(*a, **k)
    )
    if option in ("--dataview", "--rsid"):
        pytest.skip("the next test has the IDs")
    late = {}
    for kind, value in DIFFICULT.items():
        if kind == "not-unicode" and option in ("--output", "--json"):
            continue  # Only a write shows if the file system takes such a name.
        calls.clear()
        argv = [*CATALOG_MODES["live"], f"{option}={value}"]
        if option != "--output":
            argv += ["--output", "out.html"]
        code, text, _ = _run(main.main, argv, folder, monkeypatch, capsys)
        if code and calls:
            late[kind] = (code, text[-160:])
    assert late == {}


def _fake_exporter(folder: Path, name: str) -> Path:
    """Write a program that notes its arguments and fails, and return the path of its notes."""
    # Outside the folder, because _run deletes each file that a run leaves there.
    notes = folder.parent / f"{folder.name}-{name}.txt"
    program = folder / "bin" / name
    program.write_text(
        f'#!/bin/sh\n[ "$1" = --version ] && echo "cja_auto_sdr 3.18.0" && exit 0\n'
        f'printf "%s\\n" "$@" >> "{notes}"\nexit 1\n',
        encoding="utf-8",
    )
    program.chmod(0o755)
    return notes


@pytest.mark.parametrize("option", ["--dataview", "--rsid"])
def test_an_id_is_never_an_option_of_the_exporter(
    option: str, folder: Path, monkeypatch, capsys
) -> None:
    monkeypatch.undo()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("PATH", str(folder / "bin"))
    notes = [_fake_exporter(folder, name) for name in ("cja_auto_sdr", "aa_auto_sdr")]
    assert main.main([f"{option}=good", "--output", "out.html"]) != 0
    assert any(path.exists() for path in notes), "the fake exporter was not used"
    for path in notes:
        path.unlink(missing_ok=True)
    for value in ("", "-", "-x", "--help", "--output=stolen.json"):
        code, _, _ = _run(
            main.main, [f"{option}={value}", "--output", "out.html"], folder, monkeypatch, capsys
        )
        assert code == 3, value
        assert not any(path.exists() for path in notes), value
    capsys.readouterr()


@pytest.mark.parametrize("option", [name for name, a in LINEAGE.items() if a.nargs != 0])
def test_a_refused_lineage_option_is_refused_before_the_discovery(
    option: str, folder: Path, monkeypatch, capsys
) -> None:
    if option in ("--saved", "--binary"):
        pytest.skip("it replaces the live discovery")
    notes = _fake_exporter(folder, "cja_auto_sdr")
    good = ["--live", "--binary", str(folder / "bin" / "cja_auto_sdr"), "--output", "out.html"]
    _run(lineage.main, good, folder, monkeypatch, capsys)
    assert notes.exists(), "the fake exporter was not used"
    late = {}
    for kind, value in DIFFICULT.items():
        notes.unlink(missing_ok=True)
        argv = ["--live", "--binary", str(folder / "bin" / "cja_auto_sdr"), f"{option}={value}"]
        if option != "--output":
            argv += ["--output", "out.html"]
        code, text, _ = _run(lineage.main, argv, folder, monkeypatch, capsys)
        # The exporter itself refuses a profile or a configuration that it does not have.
        if notes.exists() and _destination_is_wrong(option, folder / value):
            late[kind] = (code, text[-160:])
    assert late == {}


def _destination_is_wrong(option: str, path: Path) -> bool:
    try:
        return option == "--output" and (path.is_dir() or not path.parent.is_dir())
    except (OSError, ValueError):
        return True


# Each command with the path that it reads.
READS = {
    "file": (main.main, "new.json"),
    "folder": (main.main, "series/CJA_2026-01-03.json"),
    "compare": (main.main, "old.json"),
    "trend": (main.main, "series/CJA_2026-01-01.json"),
    "lineage": (lineage.main, "lineage.json"),
}


@pytest.mark.parametrize("path_is", ["the file", "a link", "a hard link"])
@pytest.mark.parametrize("mode", READS)
def test_no_output_replaces_an_input(mode: str, path_is: str, folder: Path) -> None:
    command, name = READS[mode]
    source = folder / name
    content = source.read_bytes()
    target = source
    if path_is == "a link":
        target = folder / "link.json"
        target.symlink_to(source)
    elif path_is == "a hard link":
        target = folder / "link.json"
        target.hardlink_to(source)
    argv = ["--saved", name] if mode == "lineage" else CATALOG_MODES[mode]
    options = LINEAGE if mode == "lineage" else CATALOG
    for option in ("--output", "--json"):
        if option in options:
            assert command([*argv, option, str(target)]) in (2, 3), option
            assert source.read_bytes() == content, option


@pytest.mark.parametrize("mode", [*CATALOG_MODES, "aa"])
@pytest.mark.parametrize("dated", [True, False], ids=["dated", "undated"])
def test_the_json_file_follows_its_schema_with_every_option(
    mode: str, dated: bool, folder: Path, monkeypatch, capsys
) -> None:
    if not dated:
        for path in [folder / "new.json", folder / "old.json", *(folder / "series").iterdir()]:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            del snapshot["metadata"]["Generated Date & timestamp and timezone"]
            path.write_text(json.dumps(snapshot), encoding="utf-8")
        aa = json.loads((folder / "aa.json").read_text(encoding="utf-8"))
        del aa["captured_at"]
        (folder / "aa.json").write_text(json.dumps(aa), encoding="utf-8")
    problems = {}
    sources = CATALOG_MODES.get(mode, ["aa.json"])
    for option, action in {"": None, **CATALOG}.items():
        if option == "--json" or option in sources:
            continue
        value = _good_value(option, action) if action else None
        extra = [f"{option}={value}" if value else option] if option else []
        argv = [*sources, "--output", "out.html", "--json", "out.json", *extra]
        code, _text, _written = _run(main.main, argv, folder, monkeypatch, capsys, keep=True)
        if code == 0:
            payload = json.loads((folder / "out.json").read_text(encoding="utf-8"))
            errors = [f"{list(e.path)}: {e.message[:200]}" for e in SCHEMA.iter_errors(payload)]
            if errors:
                problems[option] = errors[:3]
        (folder / "out.json").unlink(missing_ok=True)
    assert problems == {}, "docs/payload-schema.json does not describe this output"


def _good_value(option: str, action: argparse.Action) -> str | None:
    """A valid value that differs from the default, or None for a flag."""
    if action.nargs == 0:
        return None
    if action.choices:
        return next(str(choice) for choice in action.choices if choice != action.default)
    known = {
        "--at": "2026-01-02",
        "--compare-to": "old.json",
        "--max-graph-nodes": "7",
    }
    return known.get(option, "value")


@pytest.mark.parametrize("mode", CATALOG_MODES)
def test_an_option_that_changes_nothing_says_so(
    mode: str, folder: Path, monkeypatch, capsys
) -> None:
    base = [*CATALOG_MODES[mode], "--output", "out.html"]
    without = _run(main.main, base, folder, monkeypatch, capsys)
    assert without[0] == 0, without[1]
    silent = set()
    for option, action in CATALOG.items():
        if option in base:
            continue
        value = _good_value(option, action)
        argv = [*base, option if value is None else f"{option}={value}"]
        if _run(main.main, argv, folder, monkeypatch, capsys) == without:
            silent.add((option, mode))
    listed = {pair for pair in NO_EFFECT if pair[1] == mode}
    assert silent - listed == set(), "print a message, or give the reason in NO_EFFECT"
    assert listed - silent == set(), "take these out of NO_EFFECT"


BAD_TIMES = (
    "2026-13-01",
    "2026-01-32",
    "2026-01-02T25:00",
    "2026-01-02T",
    "2026-01-02x",
    "2026-01-02ZZ",
    "x",
)


@pytest.mark.parametrize("mode", ["folder", "trend"])
def test_a_time_that_does_not_exist_is_refused(mode: str, folder: Path, monkeypatch, capsys):
    accepted = []
    for value in BAD_TIMES:
        argv = [*CATALOG_MODES[mode], f"--at={value}", "--output", "out.html"]
        if _run(main.main, argv, folder, monkeypatch, capsys)[0] != 3:
            accepted.append(value)
    assert accepted == []


@pytest.mark.parametrize("name", ["cja_export", "aa_export"])
def test_every_id_gives_a_filename(name: str, folder: Path, monkeypatch, capsys) -> None:
    """Without --output the filename comes from the ID, and an ID can be anything."""
    failed = {}
    for value in (*DIFFICULT.values(), "..", "/", "a/b", "é" * 200, "CON", ".hidden"):
        snapshot = json.loads((CONTRACTS / f"{name}.json").read_text(encoding="utf-8"))
        if name == "cja_export":
            snapshot["metadata"]["Data View ID"] = value
        else:
            snapshot["report_suite"]["rsid"] = value
        (folder / "new.json").write_text(json.dumps(snapshot), encoding="utf-8")
        code, text, written = _run(main.main, ["new.json"], folder, monkeypatch, capsys)
        # An ID that no export can have is refused. Any other ID has to work.
        if code not in (0, 3) or (code == 0 and len(written) != 1):
            failed[value[:20]] = (code, text[-160:])
    assert failed == {}


# What can go wrong at any call that a write makes.
FAULTS = {"full disk": OSError(28, "No space left on device"), "Ctrl+C": KeyboardInterrupt()}
WRITE_CALLS = ("os.replace", "os.fsync", "os.open", "tempfile.mkstemp")


@pytest.mark.parametrize("fault", FAULTS)
@pytest.mark.parametrize("call", WRITE_CALLS)
@pytest.mark.parametrize("mode", ["file", "live", "lineage"])
def test_a_write_that_fails_leaves_the_old_report(
    mode: str, call: str, fault: str, folder: Path, monkeypatch, capsys
) -> None:
    command = lineage.main if mode == "lineage" else main.main
    source = ["--saved", "lineage.json"] if mode == "lineage" else CATALOG_MODES[mode]
    report = folder / "out.html"
    report.write_text("the old report", encoding="utf-8")
    before = {path for path in folder.rglob("*")}
    module, name = call.split(".")
    real = getattr(__import__(module), name)
    raised = []

    def fail(*args: Any, **kwargs: Any) -> Any:
        # Only calls of this package count, and not those of the test tools.
        caller = sys._getframe(1).f_globals.get("__name__", "")
        if raised or not caller.startswith(("sdr_visualizer", "tempfile", "contextlib")):
            return real(*args, **kwargs)
        raised.append(call)
        raise FAULTS[fault]

    monkeypatch.setattr(call, fail)
    try:
        code = command([*source, "--output", "out.html"])
    except KeyboardInterrupt:
        code = 1
    monkeypatch.undo()
    if raised:
        assert code != 0
        assert report.read_text(encoding="utf-8") == "the old report"
    left = {path for path in folder.rglob("*")} - before
    assert left == set(), "a part of the report is left behind"
    text = capsys.readouterr().err
    assert "Traceback" not in text
    assert "unexpected error" not in text


@pytest.mark.parametrize("call", WRITE_CALLS)
@pytest.mark.parametrize("mode", ["file", "live", "lineage"])
def test_a_signal_during_a_write_leaves_one_complete_report(
    mode: str, call: str, folder: Path, monkeypatch, capsys
) -> None:
    command = lineage.main if mode == "lineage" else main.main
    source = ["--saved", "lineage.json"] if mode == "lineage" else CATALOG_MODES[mode]
    before = {path for path in folder.rglob("*")}
    module, name = call.split(".")
    real = getattr(__import__(module), name)
    left_at_the_signal: list[set[Path]] = []
    raised: list[str] = []

    def kill(*_: Any) -> None:
        # Here the process ends at once, so nothing after this point can clean up.
        left_at_the_signal.append({path for path in folder.rglob("*")} - before)
        raise SystemExit(143)

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        caller = sys._getframe(1).f_globals.get("__name__", "")
        if caller.startswith(("sdr_visualizer", "tempfile")):
            raised.append(call)
            signal.raise_signal(signal.SIGTERM)
        return result

    previous = signal.signal(signal.SIGTERM, kill)
    try:
        monkeypatch.setattr(call, interrupted)
        code = command([*source, "--output", "out.html"])
    except SystemExit as stop:
        code = stop.code
    finally:
        signal.signal(signal.SIGTERM, previous)
        monkeypatch.undo()
    left = left_at_the_signal[0] if left_at_the_signal else set(folder.rglob("*")) - before
    assert raised or call != "os.replace", "the test missed the write"
    assert left <= {folder / "out.html"}, "a part of the report is left behind"
    if left:
        assert "</html>" in (folder / "out.html").read_text(encoding="utf-8")[-20:]
    if mode == "live" and raised:
        assert code == 1, "a live run answers a signal with its own exit code"
    capsys.readouterr()


# What each exporter does with the arguments of a live run. The contracts are its output.
EXPORTER = """#!{python}
import json, pathlib, sys
contract = json.loads(pathlib.Path({contract!r}).read_text("utf-8"))
arguments = sys.argv[1:]
def value(option):
    return arguments[arguments.index(option) + 1] if option in arguments else None
if value("--format") != "json":
    sys.exit("no JSON was asked for")
if {tool!r} == "cja_auto_sdr":
    # It writes a file, whatever --output says, and an inventory only on request.
    if "--include-all-inventory" not in arguments:
        for section in ("segments", "calculated_metrics", "derived_fields"):
            contract.pop(section, None)
    folder = pathlib.Path(value("--output-dir") or ".")
    (folder / "CJA_contract_SDR.json").write_text(json.dumps(contract), "utf-8")
    print("a line of its log")
else:
    print(json.dumps(contract))
"""


@pytest.mark.parametrize(
    ("option", "tool", "name"),
    [("--dataview", "cja_auto_sdr", "cja_export"), ("--rsid", "aa_auto_sdr", "aa_export")],
)
def test_a_live_run_gives_the_report_of_the_saved_file(
    option: str, tool: str, name: str, folder: Path, monkeypatch, capsys
) -> None:
    monkeypatch.undo()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("PATH", str(folder / "bin"))
    contract = CONTRACTS / f"{name}.json"
    program = folder / "bin" / tool
    program.write_text(
        EXPORTER.format(python=sys.executable, contract=str(contract), tool=tool), encoding="utf-8"
    )
    program.chmod(0o755)
    data = []
    for source in ([f"{option}=an_id"], [str(contract)]):
        argv = [*source, "--output", "out.html", "--json", "out.json"]
        assert main.main(argv) == 0, capsys.readouterr().err
        payload = json.loads((folder / "out.json").read_text(encoding="utf-8"))
        del payload["meta"]["generated_at"], payload["meta"]["snapshot_source"]
        data.append(payload)
    assert data[0] == data[1]


@pytest.mark.parametrize("other", ["OUT.html", "./out.html", "series/../out.html", "Out.HTML"])
def test_two_outputs_are_never_one_file(other: str, folder: Path, monkeypatch, capsys) -> None:
    """macOS and Windows read two names that differ only in case as one file."""
    argv = ["new.json", "--output", "out.html", "--json", other]
    code, _, written = _run(main.main, argv, folder, monkeypatch, capsys)
    assert (code, written) == (3, {})


@pytest.mark.parametrize("mode", CATALOG_MODES)
def test_an_error_names_the_option_that_caused_it(
    mode: str, folder: Path, monkeypatch, capsys
) -> None:
    """`--trend --at` once said that the files are unreadable, but the time left them out."""
    source = CATALOG_MODES[mode]
    assert _run(main.main, [*source, "--output", "o.html"], folder, monkeypatch, capsys)[0] == 0
    unclear = {}
    for option, action in CATALOG.items():
        values = ["1990-01-01", "aa", "cja", "0", "1", "absent"]
        for value in [None] if action.nargs == 0 else values:
            if option in source or option in ("--help", "--version"):
                continue
            argv = [*source, "--output", "o.html", option, *([] if value is None else [value])]
            code, text, _ = _run(main.main, argv, folder, monkeypatch, capsys)
            # Its own name, the name of an option that it needs, or its value.
            named = {name for name in re.findall(r"--[a-z-]+", text) if name not in source}
            if code and not named and not re.search(rf"\b{value}\b", text, re.IGNORECASE):
                unclear[f"{option} {value}"] = text[-200:]
    assert unclear == {}


@pytest.mark.parametrize("rest", [[], ["--trend"], ["--at", "2026-01-02"]], ids=str)
def test_a_difficult_path_never_breaks_the_catalog_command(
    rest: list[str], folder: Path, monkeypatch, capsys
) -> None:
    """Before Python 3.14, `Path.is_dir()` raises for a path that is too long."""
    problems = {}
    for kind, value in DIFFICULT.items():
        if value.startswith("-"):
            continue  # an option, or standard input
        argv = [value, *rest, "--output", "out.html"]
        run = _run(main.main, argv, folder, monkeypatch, capsys)
        if broken := _broken_rules(*run, allowed_codes={0, 3}, paths={"out.html"}):
            problems[kind] = broken
    assert problems == {}


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root opens all")
@pytest.mark.parametrize(
    "argv",
    [
        ["locked/x.json"],
        ["locked/x.json", "--at", "2026-01-02"],
        ["locked/x.json", "--trend"],
        ["new.json", "--compare-to", "locked/x.json"],
        ["new.json", "--json", "locked/y.json"],
        ["new.json", "--output", "locked/y.html"],
        ["new.json", "--workspace-usage", "locked/x.json", "--workspace-usage-org", "org"],
        ["lineage", "--saved", "locked/x.json"],
        ["lineage", "--saved", "lineage.json", "--output", "locked/y.html"],
    ],
    ids=" ".join,
)
def test_a_path_in_a_locked_folder_is_an_input_error(
    argv: list[str], folder: Path, monkeypatch, capsys
) -> None:
    locked = folder / "locked"
    locked.mkdir()
    shutil.copy(folder / "new.json", locked / "x.json")
    command = main.main
    if argv[0] == "lineage":
        command, argv = lineage.main, argv[1:]
    if "--output" not in argv:
        argv = [*argv, "--output", "out.html"]
    locked.chmod(0)
    try:
        code, text, written = _run(command, argv, folder, monkeypatch, capsys)
    finally:
        locked.chmod(0o755)
    assert "unexpected error" not in text and "Traceback" not in text
    assert (code, written) == (3, {}), text
