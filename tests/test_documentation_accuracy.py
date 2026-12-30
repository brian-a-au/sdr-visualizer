"""The documents say what the code does.

A document has no compiler. So each test here compares one kind of statement, e.g., a
command, an option, a limit or a list of modules, with the code that it is about.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
from pathlib import Path

import pytest

from sdr_visualizer.adapters import aa, cja, cja_lineage
from sdr_visualizer.cli import lineage, main
from sdr_visualizer.cli.lineage_output import LineageOutputFailureCode
from sdr_visualizer.core import structure_limits
from sdr_visualizer.core import workspace_usage as usage
from sdr_visualizer.input import lineage_discovery
from sdr_visualizer.usage import normalize, transport

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "src" / "sdr_visualizer"
# The changelog describes older versions too, so its commands may be gone.
PAGES = sorted(
    page
    for folder in (REPO, REPO / "docs", REPO / ".github")
    for page in folder.glob("*.md")
    if page.name not in ("CHANGELOG.md", "SPEC.md")
)
PARSERS = {
    "sdr-visualizer": main._build_parser(),
    "cja-lineage": lineage._build_parser(),
}


def _read(name: str) -> str:
    return (REPO / name).read_text(encoding="utf-8")


def _flat(name: str) -> str:
    return " ".join(_read(name).split())


def _options(program: str) -> set[str]:
    return {name for action in PARSERS[program]._actions for name in action.option_strings}


def _blocks(text: str, *languages: str) -> list[str]:
    found = re.findall(r"^ *```(\w+)\n(.*?)^ *```", text, flags=re.M | re.S)
    return [body for language, body in found if language in languages]


def _commands(text: str) -> list[list[str]]:
    """Every shell command, as words, with its continued lines joined."""
    commands = []
    for block in _blocks(text, "bash", "sh"):
        for line in re.sub(r"\\\n", " ", block).splitlines():
            words = shlex.split(line, comments=True)
            while "|" in words:
                commands.append(words[: words.index("|")])
                words = words[words.index("|") + 1 :]
            if words:
                commands.append(words)
    return commands


def test_the_search_finds_the_commands_of_the_documents() -> None:
    commands = [words for page in PAGES for words in _commands(page.read_text(encoding="utf-8"))]
    for program in PARSERS:
        assert sum(program in words for words in commands) >= 5, program


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_every_documented_command_can_be_run_as_it_is_written(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    for block in _blocks(text, "bash", "sh"):
        # The shell reads two backslashes as a character, and then the command ends.
        assert not re.search(r"\\\\$", block, flags=re.M), "one backslash continues a line"
    for words in _commands(text):
        for script in (word for word in words if word.startswith("scripts/")):
            assert (REPO / script).is_file(), script
        program = next((word for word in words if word in PARSERS), None)
        if words[0].startswith("--"):
            program = "sdr-visualizer"
        if program is None or "install" in words:
            continue
        start = words.index(program) if program in words else 0
        used = {word.split("=")[0] for word in words[start:] if word.startswith("--")}
        assert used <= _options(program), words


@pytest.mark.parametrize(
    ("program", "pages"),
    [
        ("sdr-visualizer", ("README.md", "docs/WORKSPACE_USAGE.md")),
        ("cja-lineage", ("docs/LINEAGE.md",)),
    ],
)
def test_every_option_is_documented(program: str, pages: tuple[str, ...]) -> None:
    text = " ".join(_read(page) for page in pages)
    named = set(re.findall(r"--[a-z][a-z-]*", text))
    assert {name for name in _options(program) if name.startswith("--")} <= named


def test_the_stability_list_of_the_readme_has_every_option() -> None:
    """The README calls an option that is not in this list internal."""
    section = _read("README.md").split("**Catalog CLI (`sdr-visualizer`).**", 1)[1]
    listed = set(re.findall(r"`(--[a-z-]+)`", section.split("\n\n", 1)[0]))
    assert listed == {name for name in _options("sdr-visualizer") if name[:2] == "--"} - {"--help"}


def test_the_module_map_is_complete() -> None:
    """Read the tree of ARCHITECTURE.md by its indentation, and compare it with the folder."""
    tree = next(
        block
        for block in _blocks(_read("docs/ARCHITECTURE.md"), "text")
        if block.startswith("src/sdr_visualizer/")
    )
    listed, folders = set(), []
    for line in tree.splitlines()[1:]:
        match = re.match(r"((?:│   |    )*)[├└]── (\S+)", line)
        assert match, line
        folders = folders[: len(match[1]) // 4]
        if match[2].endswith("/"):
            folders.append(match[2])
        else:
            listed.add("".join(folders) + match[2])
    there = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store"
    }
    assert listed == {name for name in there if not re.search(r"__(init|main)__\.py$", name)}


@pytest.mark.parametrize(
    ("heading", "definition"),
    [
        ("Top-level shape", None),
        ("`meta`", "meta"),
        ("`components` (one entry per metric / dimension / derived field)", "component"),
        ("`segments`", "segment"),
        ("`calculated_metrics`", "calculatedMetric"),
    ],
)
def test_the_payload_page_shows_every_field_of_the_schema(
    heading: str, definition: str | None
) -> None:
    schema = json.loads(_read("docs/payload-schema.json"))
    if definition == "meta":
        schema = schema["properties"]["meta"]
    elif definition:
        schema = schema["$defs"][definition]
    page = _read("docs/EMBEDDED_DATA_FORMAT.md")
    section = page.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    shown = re.findall(r'^  "(\w+)":', _blocks(section, "jsonc")[0], flags=re.M)
    assert sorted(shown) == sorted(schema["properties"])


def test_the_payload_page_limits_a_value_only_when_the_schema_does() -> None:
    """An exporter writes data types such as "double", so a closed list was wrong."""
    schema = json.loads(_read("docs/payload-schema.json"))["$defs"]["component"]["properties"]
    page = _read("docs/EMBEDDED_DATA_FORMAT.md")
    for name in ("data_type", "derived_kind", "polarity", "type"):
        choices = re.search(rf'"{name}": +("\w+"(?: \| "\w+")+)', page)
        shown = set(re.findall(r'"(\w+)"', choices[1])) if choices else set()
        assert shown == set(schema[name].get("enum", ())), name


def test_the_lineage_guide_explains_every_error_code() -> None:
    codes = {
        code.value
        for group in (lineage_discovery.LineageDiscoveryFailureCode, LineageOutputFailureCode)
        for code in group
    }
    table = _read("docs/LINEAGE.md").split("## Troubleshooting and exit codes", 1)[1]
    rows = [line.split("|")[1] for line in table.splitlines() if line.startswith("| `")]
    assert set(re.findall(r"`([a-z0-9-]+)`", " ".join(rows))) == codes


def _mib(size: int) -> str:
    assert size % (1024 * 1024) == 0
    return f"{size // (1024 * 1024)} MiB"


@pytest.mark.parametrize(
    ("page", "statement"),
    [
        ("docs/PRODUCT_CONTRACT.md", f"| CJA (`cja_auto_sdr`) | {cja.TESTED_THROUGH_GENERATOR_VERSION} |"),
        ("docs/PRODUCT_CONTRACT.md", f"| AA (`aa_auto_sdr`) | {aa.TESTED_THROUGH_GENERATOR_VERSION} |"),
        ("docs/PRODUCT_CONTRACT.md", f"nesting depth | {structure_limits.MAX_STRUCTURE_DEPTH} |"),
        ("docs/PRODUCT_CONTRACT.md", f"nodes | {structure_limits.MAX_SNAPSHOT_NODES:,} |"),
        ("docs/PRODUCT_CONTRACT.md", f"value | {structure_limits.MAX_DEFINITION_NODES:,} nodes |"),
        ("docs/LINEAGE.md", f"`cja_auto_sdr` {lineage_discovery.MINIMUM_LIVE_GENERATOR_VERSION} or newer"),
        ("docs/LINEAGE.md", f"newer than {lineage_discovery.TESTED_THROUGH_LIVE_GENERATOR_VERSION} run with"),
        ("docs/LINEAGE.md", f"more than {cja_lineage.MAX_LINEAGE_NODES:,} JSON values"),
        ("docs/LINEAGE.md", f"{_mib(lineage_discovery.DEFAULT_STDOUT_LIMIT)} for saved/stdout"),
        ("docs/LINEAGE.md", f"{_mib(lineage_discovery.DEFAULT_STDERR_LIMIT)} for stderr"),
        ("docs/WORKSPACE_USAGE.md", f"UTF-8 JSON, {usage.MAX_INPUT_BYTES:,} bytes"),
        ("docs/WORKSPACE_USAGE.md", f"| {usage.MAX_PAYLOAD_BYTES:,} UTF-8 serialized bytes |"),
        ("docs/WORKSPACE_USAGE.md", f"| {usage.MAX_PROJECT_OCCURRENCES:,} each |"),
        (
            "docs/WORKSPACE_USAGE.md",
            f"| {normalize.API_SECONDS} seconds, {usage.MAX_REQUEST_ATTEMPTS:,} attempts, "
            f"{usage.MAX_INDEX_PAGES} index pages of 50, "
            f"{usage.MAX_PROJECT_DETAILS:,} project details |",
        ),
        ("docs/WORKSPACE_USAGE.md", f"/ {_mib(transport.MAX_TRANSFER_BYTES)}; depth"),
        ("docs/WORKSPACE_USAGE.md", f"| {_mib(normalize.MAX_PROJECT_BYTES)} |"),
        ("docs/WORKSPACE_USAGE.md", f"Separate {normalize.MATCHING_SECONDS}-second"),
        ("docs/WORKSPACE_USAGE.md", f"up to {normalize.API_SECONDS + normalize.MATCHING_SECONDS} seconds"),
    ],
)  # fmt: skip
def test_a_documented_limit_is_the_one_in_the_code(page: str, statement: str) -> None:
    assert statement in _flat(page)


def test_the_performance_table_holds_the_budgets_of_the_gate() -> None:
    spec = importlib.util.spec_from_file_location("perf_check", REPO / "scripts" / "perf_check.py")
    assert spec and spec.loader
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    budgets = {
        "100": (gate.SMALL_BUILD_BUDGET_S, gate.SMALL_SIZE_BUDGET_BYTES),
        "500": (gate.MEDIUM_BUILD_BUDGET_S, gate.MEDIUM_SIZE_BUDGET_BYTES),
        "1,000": (gate.BUILD_BUDGET_S, gate.SIZE_BUDGET_BYTES),
        "10,000": (gate.XL_BUILD_BUDGET_S, gate.XL_SIZE_BUDGET_BYTES),
        "20,000": (gate.MAX_BUILD_BUDGET_S, gate.MAX_SIZE_BUDGET_BYTES),
    }
    table = _flat("docs/PERFORMANCE.md")
    for size, (seconds, size_bytes) in budgets.items():
        limit = f"{size_bytes // 1000} KB" if size_bytes < 1e6 else f"{size_bytes // 10**6} MB"
        assert f"| {size} components | < {seconds:g} s | < {limit} |" in table

    spec = importlib.util.spec_from_file_location(
        "perf_browser_check", REPO / "scripts" / "perf_browser_check.py"
    )
    assert spec and spec.loader
    browser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(browser)
    assert browser.LARGEST_CASES
    seconds, size = gate.MAX_BUILD_BUDGET_S, gate.MAX_SIZE_BUDGET_BYTES // 10**6
    for case in browser.LARGEST_CASES:
        row = f"| {case.expected_components:,} components | < {seconds:g} s | < {size} MB |"
        assert (
            f"{row} < {case.render_budget_ms / 1000:g} s | < {case.filter_budget_ms:g} ms |"
            in table
        )


@pytest.mark.parametrize("page", sorted((REPO / "docs").glob("*.md")), ids=lambda page: page.name)
def test_another_document_links_each_page(page: Path) -> None:
    others = (other for other in PAGES if other != page)
    assert any(f"{page.name})" in other.read_text(encoding="utf-8") for other in others)


def test_the_labels_that_the_readme_names_are_in_the_report() -> None:
    readme = _flat("README.md")
    for template, label in (
        ("catalog.html.j2", "Has incoming references"),
        ("graph.html.j2", "Connected only"),
        ("graph.html.j2", "All nodes"),
    ):
        text = (SOURCE / "render" / "templates" / template).read_text(encoding="utf-8")
        assert f">{label}</option>" in text
        assert f"**{label}**" in readme
