"""The guards guard themselves.

A lint rule that no longer fires, or a test file that no job runs, looks exactly like a clean
result. So each static check runs here on code that has the bug, and has to report it.
docs/GUARDRAILS.md explains each guard and the bug that it is for.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from sdr_visualizer.adapters import cja
from sdr_visualizer.input import lineage_discovery
from sdr_visualizer.usage.normalize import SDK_VERSIONS

REPO = Path(__file__).resolve().parent.parent
CONFIG = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
RUFF = CONFIG["tool"]["ruff"]["lint"]
MYPY = CONFIG["tool"]["mypy"]
RULES = sorted((REPO / "lint" / "rules").glob("*.yml"))
BIN = Path(sys.executable).parent

# One bad line for each ruff rule that is on because of a past bug.
BAD_CODE = {
    "PGH004": "import os  # noqa\n",
    "PLE": 'NAME = "a\u202eb"\n',
    "PLW1510": "import subprocess\nsubprocess.run(['true'])\n",
    "PLW1514": "open('report.html').read()\n",
    "RUF100": "NAME = 1  # noqa: F401\n",
    "S602": "import subprocess\nsubprocess.Popen('ls ' + name, shell=True)\n",
    "S604": "run_child('ls', shell=True)\n",
    "S605": "import os\nos.system('ls ' + name)\n",
    "S701": "import jinja2\njinja2.Environment()\n",
    "T20": "print('message')\n",
}

# Modules without full annotations. Take a module off this list when it is typed. Do not add
# one: a new module starts with types.
FEW_ANNOTATIONS = {
    "sdr_visualizer.cli.workspace_usage",
    "sdr_visualizer.core.workspace_usage",
    "sdr_visualizer.input.workspace_usage",
    "sdr_visualizer.render.workspace_usage",
    "sdr_visualizer.usage.*",
}


def _run(*command: object, **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(part) for part in command],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=kwargs.pop("cwd", REPO),
        **kwargs,
    )


def _ruff_codes(code: str) -> set[str]:
    path = REPO / "src" / "sdr_visualizer" / "seeded.py"  # A name only. ruff reads stdin.
    result = _run(
        BIN / "ruff", "check", "--output-format=json", "--stdin-filename", path, "-", input=code
    )
    return {row["code"] for row in json.loads(result.stdout)}


def test_each_ruff_rule_still_reports_its_bug():
    for_bugs = {rule for rule in RUFF["select"] if rule not in {"E", "F", "I", "UP", "B", "SIM"}}
    assert for_bugs == {*BAD_CODE, "TID251"}, "give each rule a bad example here"
    silent = [
        rule
        for rule, code in BAD_CODE.items()
        if not any(found.startswith(rule) for found in _ruff_codes(code))
    ]
    assert silent == []


def test_each_banned_function_is_still_reported():
    banned = RUFF["flake8-tidy-imports"]["banned-api"]
    code = "".join(
        f"import {name.split('.')[0]}\nimport {name.rpartition('.')[0]}\n{name}\n"
        for name in banned
    )
    path = REPO / "src" / "sdr_visualizer" / "seeded.py"
    result = _run(BIN / "ruff", "check", "--output-format=json", "--stdin-filename", path, "-", input=code)  # fmt: skip
    messages = " ".join(row["message"] for row in json.loads(result.stdout))
    assert [name for name in banned if f"`{name}`" not in messages] == []


def test_only_the_listed_places_may_turn_a_ruff_rule_off():
    assert RUFF["per-file-ignores"] == {"{scripts,tests}/*": ["T20", "TID251"]}
    assert RUFF["ignore"] == ["E501"]


def test_each_pattern_rule_has_examples_and_stops_the_build():
    """`ast-grep test` in the lint job proves that each rule reports its examples."""
    for path in RULES:
        rule = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert rule["id"] == path.stem
        assert rule["severity"] == "error", f"{path.name} would not fail the build"
        assert "Bug" in rule["note"], f"{path.name} does not say which bug it is for"
        examples = yaml.safe_load(
            (REPO / "lint" / "tests" / f"{path.stem}-test.yml").read_text(encoding="utf-8")
        )
        assert examples["id"] == path.stem
        assert examples["valid"] and examples["invalid"], path.stem


def test_each_pattern_rule_looks_at_files_that_exist():
    """After a move, a rule for the old path would be silent."""
    for path in RULES:
        rule = yaml.safe_load(path.read_text(encoding="utf-8"))
        for pattern in rule["files"]:
            assert any(REPO.glob(pattern)), f"{path.name}: nothing matches {pattern}"
        for name in rule.get("ignores", []):
            assert (REPO / name).is_file(), f"{path.name}: {name} is gone"


def test_snapshot_code_cannot_use_a_value_before_checking_its_type(tmp_path):
    """The largest group of past bugs: a field of the wrong type, used as if it were right."""
    package = tmp_path / "sdr_visualizer"
    for name in ("adapters", "analysis", "core", "input", "render"):
        (package / name).mkdir(parents=True)
        (package / name / "__init__.py").touch()
        (package / name / "seeded.py").write_text(
            "from typing import Any\n\n\n"
            "def tags(raw: dict[str, object]) -> list[str]:\n"
            '    return [tag for tag in raw.get("tags")]\n\n\n'
            "def unchecked(raw: Any) -> str:\n"
            '    return raw["name"]\n',
            encoding="utf-8",
        )
    (package / "__init__.py").touch()
    shutil.copy(REPO / "pyproject.toml", tmp_path)
    result = _run(
        BIN / "mypy", "--config-file=pyproject.toml", "--cache-dir", tmp_path / "cache",
        "sdr_visualizer", cwd=tmp_path,
    )  # fmt: skip
    for name in ("adapters", "analysis", "core", "input", "render"):
        errors = [line for line in result.stdout.splitlines() if f"/{name}/seeded.py" in line]
        assert any("is not iterable" in line or '"__iter__"' in line for line in errors), name
        assert any("[explicit-any]" in line for line in errors), name


def test_the_list_of_modules_with_few_annotations_does_not_grow():
    overrides = MYPY["overrides"]
    relaxed = [entry for entry in overrides if entry.get("disallow_untyped_defs") is False]
    assert len(relaxed) == 1
    assert set(relaxed[0]["module"]) <= FEW_ANNOTATIONS
    assert {f"{name.removesuffix('.*')}" for name in MYPY["untyped_calls_exclude"]} <= {
        name.removesuffix(".*") for name in FEW_ANNOTATIONS
    }
    assert MYPY["strict"] is True
    assert not any(entry.get("ignore_errors") for entry in overrides)
    assert "exclude" not in MYPY


def test_a_type_or_pattern_exception_gives_its_reason():
    """A bare ignore hides the next bug at that place too."""
    bare = []
    for path in sorted((REPO / "src").rglob("*")):
        if path.suffix not in {".py", ".js", ".css"} or path.name == "d3.min.js":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"# type: ignore(?!\[)", line) or re.search(r"ast-grep-ignore\s*$", line):
                bare.append(f"{path.relative_to(REPO)}:{number}")
    assert bare == []


def _browser_tests() -> set[str]:
    """The test files that skip themselves when Playwright is not installed."""
    marker = 'importorskip("playwright.' + 'sync_api")'
    paths = (REPO / "tests").glob("test_*.py")
    return {f"tests/{path.name}" for path in paths if marker in path.read_text(encoding="utf-8")}


@pytest.mark.parametrize(
    "name",
    [".github/workflows/test.yml", ".github/workflows/release.yml", "AGENTS.md", "docs/RELEASING.md"],
)  # fmt: skip
def test_every_command_names_every_browser_test(name):
    """The browser tests are named one by one, so a new file could run nowhere."""
    expected = _browser_tests()
    assert len(expected) >= 3, "the search above no longer finds the browser tests"
    text = (REPO / name).read_text(encoding="utf-8").replace("\\\n", " ")
    commands = [line for line in text.splitlines() if "tests/test_browser_functional.py" in line]
    left_out = [line for line in commands if "--ignore=" in line]
    run = [line for line in commands if "--ignore=" not in line]
    assert left_out and run
    for line in left_out:
        assert set(re.findall(r"--ignore=(\S+)", line)) == expected, line.strip()
    for line in run:
        assert set(re.findall(r"tests/\S+\.py", line)) == expected, line.strip()


def test_the_sdk_versions_are_the_same_everywhere():
    """The run-time check refused the version that pyproject.toml installs (1.2.8, 1.2.10)."""
    pins = {
        name: version
        for extra in CONFIG["project"]["optional-dependencies"].values()
        for name, _, version in (requirement.partition("==") for requirement in extra)
    }
    for name, version in SDK_VERSIONS.values():
        assert pins[name] == version


def test_both_commands_accept_the_same_exporter():
    """The lineage command refused a version that the catalog command had accepted."""
    assert (
        lineage_discovery.TESTED_THROUGH_LIVE_GENERATOR_VERSION
        == cja.TESTED_THROUGH_GENERATOR_VERSION
    )


def test_nothing_that_ships_is_marked_as_unfinished():
    """The footer of a published report once said POC."""
    marks = re.compile(r"\b(POC|WIP|TODO|FIXME|XXX|HACK|TBD|[Ll]orem ipsum)\b")
    shipped = [
        path
        for path in (REPO / "src").rglob("*")
        if path.suffix in {".py", ".js", ".css", ".j2"} and not path.name.startswith("d3")
    ]
    assert len(shipped) > 50
    assert [
        f"{path.relative_to(REPO)}: {line.strip()}"
        for path in shipped
        for line in path.read_text(encoding="utf-8").splitlines()
        if marks.search(line)
    ] == []


def test_every_bug_in_the_list_names_a_guard_that_exists():
    """A guard that is renamed or removed must also change in docs/GUARDRAILS.md."""
    page = (REPO / "docs" / "GUARDRAILS.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| \d+\.\d+\.\d+ \| `\w+` \| .+ \| (.+) \|$", page, re.MULTILINE)
    assert len(rows) >= 140, "the search for rows does not find them any more"
    tests = {
        f"{path.stem.removeprefix('test_')}: {name}"
        for path in (REPO / "tests").glob("test_*.py")
        for name in re.findall(r"^def test_(\w+)", path.read_text(encoding="utf-8"), re.MULTILINE)
    }
    known = tests | {f"ast-grep: {path.stem}" for path in (REPO / "lint/rules").glob("*.yml")}
    known |= {f"ruff: {code}" for code in CONFIG["tool"]["ruff"]["lint"]["select"]} | {"mypy"}
    known |= {"none"}
    assert {row.strip("`") for row in rows} - known == set()
    caught = sum(row != "none" for row in rows)
    assert f"**{caught} of the {len(rows)}**" in page
