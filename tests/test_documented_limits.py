"""Everything within the documented limits works from one end to the other.

Limits that were each correct alone refused valid work together: a small snapshot with
much usage (1.3.2), "<" in project names (1.3.3), 200 projects per component (1.5.0) and
more than 10,000 matches (1.6.0). So these tests put every limit at its maximum at once,
in each size tier, and run the command.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from test_workspace_usage_sdk import project

from sdr_visualizer.adapters import cja_lineage
from sdr_visualizer.cli import lineage
from sdr_visualizer.cli.main import main
from sdr_visualizer.core import workspace_usage as core
from sdr_visualizer.core.structure_limits import MAX_STRUCTURE_NODES, measure_structure
from sdr_visualizer.input import lineage_discovery
from sdr_visualizer.render import lineage_renderer
from sdr_visualizer.usage import collector, fit
from sdr_visualizer.usage.normalize import MatchResult
from sdr_visualizer.usage.sdk_worker import match_projects

REPO = Path(__file__).parents[1]
SOURCE = REPO / "src" / "sdr_visualizer"
# The size tiers of a report, and one component above the last of them.
TIERS = (1, 100, 500, 1000, 2000)
TIME = "2026-09-12T12:00:00Z"


def _snapshot(count: int, name: str) -> dict:
    metrics = [{"id": f"metrics/m{i}", "name": f"{name} {i}"} for i in range(count)]
    return {
        "metadata": {"Data View ID": "dv_limits", "Data View Name": "Limits"},
        "metrics": metrics,
        "dimensions": [],
    }


def _collect_everything(
    monkeypatch, *, components: int, character: str = "n", projects: int | None = None
) -> None:
    """Replace the network with a collection that has every count at its maximum."""
    found = [
        {"id": f"p{i:04d}", "name": f"{i:04d} {character * 251}"}
        for i in range(projects or core.MAX_PROJECT_DETAILS)
    ]
    per_component = max(1, min(len(found), 2 * core.MAX_PROJECT_OCCURRENCES // components))
    retrieval = {
        "status": "complete",
        "started_at": TIME,
        "finished_at": TIME,
        "include_type": "all",
        "request_attempts": core.MAX_REQUEST_ATTEMPTS,
        "pages_fetched": core.MAX_INDEX_PAGES,
        "projects_discovered": len(found),
        "projects_fetched": len(found),
        "projects_failed": 0,
        "limitations": [],
    }
    acquired = {"projects": found, "checked_at": TIME, "failure": None, "retrieval": retrieval}
    monkeypatch.setattr(collector, "_acquire", lambda *_: acquired)
    monkeypatch.setattr(
        collector,
        "match_projects",
        lambda _platform, _projects, components, checked_at: MatchResult(
            [collector.candidate_record(c, checked_at, found[:per_component]) for c in components],
            [],
        ),
    )


@pytest.mark.parametrize("count", TIERS)
@pytest.mark.parametrize("character", ["n", "<", "é", "\u2028", '"', "\U0001f600"])
def test_a_full_collection_always_gives_a_report(
    count: int, character: str, tmp_path: Path, monkeypatch, capsys
) -> None:
    _collect_everything(monkeypatch, components=count, character=character)
    snapshot, older = tmp_path / "new.json", tmp_path / "old.json"
    snapshot.write_text(json.dumps(_snapshot(count, "Metric")), encoding="utf-8")
    older.write_text(json.dumps(_snapshot(count, "Old metric")), encoding="utf-8")
    collect = [str(snapshot), "--collect-workspace-usage", "--workspace-usage-org", "org"]

    code = main(
        [*collect, "--output", str(tmp_path / "r.html"), "--json", str(tmp_path / "r.json")]
        + ["--compare-to", str(older)]
    )

    assert code == 0, capsys.readouterr().err[-500:]
    # The saved evidence can be replayed, also with options that leave less room for usage:
    # a comparison allows a larger report.
    replay = [str(snapshot), "--workspace-usage", str(tmp_path / "r.workspace-usage.json")]
    replay += ["--workspace-usage-org", "org", "--output", str(tmp_path / "again.html")]
    for options in (["--compare-to", str(older)], []):
        assert main([*replay, *options]) == 0, capsys.readouterr().err[-500:]


def test_a_replay_with_less_room_cuts_long_names(tmp_path: Path, monkeypatch, capsys) -> None:
    """With one project for each component, no list can get shorter."""
    _collect_everything(monkeypatch, components=500, character="é", projects=1)
    snapshot, output = tmp_path / "new.json", tmp_path / "r.html"
    snapshot.write_text(json.dumps(_snapshot(500, "Metric")), encoding="utf-8")
    argv = [str(snapshot), "--workspace-usage-org", "org", "--output", str(output)]
    assert main([*argv, "--collect-workspace-usage", "--title", "Report"]) == 0
    room = 2_000_000 - output.stat().st_size
    copies = output.read_text(encoding="utf-8").count("Report</")
    capsys.readouterr()

    replay = [*argv, "--workspace-usage", str(tmp_path / "r.workspace-usage.json")]
    assert main([*replay, "--title", "x" * (room // copies + 10_000)]) == 0

    err = capsys.readouterr().err
    assert f"warning: {fit.NAMES_LIMITATION}\n" in err
    assert "project lists are shortened" not in err


@pytest.mark.parametrize("projects", [3, None], ids=["few", "most"])
@pytest.mark.parametrize("platform", ["cja", "aa"])
def test_usage_works_with_everything_that_an_export_has(
    platform: str, projects: int | None, tmp_path: Path, monkeypatch, capsys
) -> None:
    """A real export repeats the ID of a derived field, and once that stopped every run."""
    _collect_everything(monkeypatch, components=200, projects=projects)
    contract = Path(__file__).parent / "contracts" / f"{platform}_export.json"
    argv = [str(contract), "--collect-workspace-usage", "--workspace-usage-org", "org"]
    argv += ["--workspace-usage-company", "company"] if platform == "aa" else []
    output = tmp_path / "report.html"
    assert main([*argv, "--output", str(output)]) == 0, capsys.readouterr().err[-500:]


def test_every_lineage_text_works_at_its_maximum(tmp_path: Path) -> None:
    """The label is the title too, so the shorter of their two limits is the real one."""
    assert cja_lineage.MAX_SCOPE_LABEL_LENGTH == lineage_renderer._MAX_TITLE_LENGTH
    long_id = "i" * cja_lineage.MAX_ID_LENGTH
    long_name = "n" * cja_lineage.MAX_NAME_LENGTH
    entity = {"id": long_id, "name": long_name}
    snapshot = {
        "dataViews": [{**entity, "connection": entity, "datasets": [entity]}],
        "count": 1,
        "warning": "w" * cja_lineage.MAX_WARNING_LENGTH,
    }
    source = tmp_path / "lineage.json"
    source.write_text(json.dumps(snapshot), encoding="utf-8")
    label = "s" * cja_lineage.MAX_SCOPE_LABEL_LENGTH
    output = tmp_path / "out.html"
    argv = ["--saved", str(source), "--output", str(output), "--scope-label", label]
    assert lineage.main(argv) == 0
    assert long_id in output.read_text(encoding="utf-8")


def _limit_names() -> dict[str, str]:
    """Every limit of the package: an upper-case number whose name says so."""
    words = ("MAX", "LIMIT", "CAP", "SECONDS", "NODES", "BYTES", "THRESHOLD", "WARNING")
    limits = {}
    for path in sorted(SOURCE.rglob("*.py")):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            target = (
                node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
            )
            if not isinstance(target, ast.Name) or not isinstance(
                node, (ast.Assign, ast.AnnAssign)
            ):
                continue
            number = isinstance(node.value, ast.BinOp) or (
                isinstance(node.value, ast.Constant) and isinstance(node.value.value, (int, float))
            )
            if number and target.id.isupper() and set(target.id.split("_")) & set(words):
                limits[target.id] = str(path.relative_to(SOURCE))
    return limits


# A limit without a test by name, and where its behavior is tested instead.
TESTED_BY_BEHAVIOR = {
    "EXTREME_SIZE_WARNING": "test_cli.py builds a snapshot above it",
    "_FILENAME_TOKEN_MAX_LENGTH": "test_cli.py checks the length of default file names",
    "MAX_INPUT_BYTES": "test_workspace_usage_fit.py fills the usage file up to its size",
    "DEFAULT_STDOUT_LIMIT": "test_lineage_discovery.py sets small limits and reaches them",
    "DEFAULT_STDERR_LIMIT": "test_lineage_discovery.py sets small limits and reaches them",
    "DEFAULT_TIMEOUT_SECONDS": "test_lineage_discovery.py sets a short time and reaches it",
    "_VERSION_OUTPUT_LIMIT": "a version is one short line, so more than this is not one",
    "_VERSION_TIMEOUT_SECONDS": "a longer wait only delays the same error",
    "_MAX_CONFIG_PATH_LENGTH": "longer than any path that the system opens",
    "SHELL_OUT_TIMEOUT_SECONDS": "test_input_modes.py checks the time that the child gets",
    "MAX_TRIES": "a number of measurements; the first or second one nearly always decides",
    "ESCAPE_EXTRA_BYTES": "a size of one character, not a limit",
    "_SPARE_BYTES": "test_workspace_usage_fit.py checks the size of the result",
    "MAX_TEXT_CHARACTERS": "test_workspace_usage_sdk.py sends a longer text",
    "RATE_LIMIT_DELAY_SECONDS": "test_workspace_usage_transport.py checks the wait",
}


def test_every_limit_has_a_test() -> None:
    limits = _limit_names()
    assert len(limits) > 25, "the search for limits does not find them any more"
    tests = (
        "\n".join(
            path.read_text(encoding="utf-8")
            for path in Path(__file__).parent.glob("*.py")
            # That file compares a limit with the documents. It does not reach the limit.
            if path
            not in (Path(__file__), Path(__file__).with_name("test_documentation_accuracy.py"))
        )
        + Path(__file__).read_text(encoding="utf-8").split("TESTED_BY_BEHAVIOR")[0]
    )
    missing = {name: path for name, path in limits.items() if name not in tests}
    assert missing.keys() - TESTED_BY_BEHAVIOR.keys() == set(), "test it at its maximum"
    assert TESTED_BY_BEHAVIOR.keys() - missing.keys() == set(), "take these out"


def test_a_large_discovery_reaches_the_file_limit_first() -> None:
    """A real discovery repeats its datasets, and once a limit for small files refused it."""
    text = (Path(__file__).parent / "fixtures" / "cja_lineage_enriched.json").read_text("utf-8")
    # The exporter writes one dataset in at least this many bytes for each value.
    records = json.loads(text)["dataViews"]
    plain = [
        {
            "id": view["id"],
            "name": view["name"],
            "connection": view["connection"],
            "datasets": [{"id": d["id"], "name": d["name"]} for d in view["datasets"]],
        }
        for view in records
    ]
    nodes, _ = measure_structure(plain)
    bytes_per_node = len(json.dumps(plain, indent=2)) / nodes
    assert cja_lineage.MAX_LINEAGE_NODES * bytes_per_node > lineage_discovery.DEFAULT_STDOUT_LIMIT


@pytest.mark.parametrize("platform", ["cja", "aa"])
def test_the_most_projects_can_be_matched(platform: str) -> None:
    """The limit for one file was once also the limit for all projects of a collection."""
    projects = [project(project_id=f"p{i:04d}") for i in range(core.MAX_PROJECT_DETAILS)]
    for one in projects:
        # 100 panels make a large project, which is still far below its own limit.
        one["definition"]["workspaces"][0]["panels"] *= 100
    assert measure_structure(projects)[0] > MAX_STRUCTURE_NODES, "make the projects larger"
    component = {"type": "dimension", "id": "variables/evar1"}
    result = match_projects(platform, projects, [component], TIME)
    assert len(result.results[0]["projects"]) == core.MAX_PROJECT_DETAILS
