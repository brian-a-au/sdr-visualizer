"""scripts/check_adapter_parity.py, run on small stand-ins for the two repositories."""

from __future__ import annotations

import importlib.util
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check_adapter_parity.py"
AGREES = """
def observe(snapshot, platform):
    fields = {"metrics": repr(snapshot.get("metrics"))}
    return {"accepted": True, "links": {}, "fields": fields}
"""
CASES = {
    "bases": {"aa": {"report_suite": {"rsid": "example"}, "metrics": [{"id": "metrics/a"}]}},
    "cases": [{"name": "plain", "platform": "aa", "expect": {}}],
}
WITHOUT_METRICS = {"name": "no-metrics", "platform": "aa", "remove": ["metrics"], "expect": {}}


@pytest.fixture
def script(monkeypatch):
    monkeypatch.syspath_prepend(SCRIPT.parent)
    spec = importlib.util.spec_from_file_location("check_adapter_parity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, encoding="utf-8"
    )
    return done.stdout.strip()


def _repo(tmp_path: Path, label: str, adapter: str = AGREES, cases: dict = CASES) -> Path:
    root = tmp_path / label
    package = root / "src" / f"sdr_{label}"
    folder = root / "tests" / "parity_cases"
    package.mkdir(parents=True)
    folder.mkdir(parents=True)
    (package / "__init__.py").write_text(adapter, encoding="utf-8")
    observer = f"from sdr_{label} import observe  # noqa: F401\n"
    (root / "tests" / "parity_observer.py").write_text(observer, encoding="utf-8")
    (folder / "adapter-cases.json").write_text(json.dumps(cases), encoding="utf-8")
    shutil.copy(REPO / "tests" / "parity_cases" / "loader.py", folder)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Parity Test")
    _git(root, "config", "user.email", "parity@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "adapter")
    return root


def _run(visualizer: Path, grader: Path, *extra: str, grader_sha: str | None = None):
    command = [sys.executable, str(SCRIPT), "--count", "0"]
    command += ["--visualizer-root", str(visualizer)]
    command += ["--visualizer-sha", _git(visualizer, "rev-parse", "HEAD")]
    command += ["--grader-root", str(grader)]
    command += ["--grader-sha", grader_sha or _git(grader, "rev-parse", "HEAD"), *extra]
    return subprocess.run(command, check=False, capture_output=True, encoding="utf-8")


def test_two_commits_that_agree_pass_even_when_the_working_tree_does_not(tmp_path):
    visualizer, grader = _repo(tmp_path, "visualizer"), _repo(tmp_path, "grader")
    (grader / "src" / "sdr_grader" / "__init__.py").write_text("broken(", encoding="utf-8")

    done = _run(visualizer, grader, "--count", "50")

    assert done.returncode == 0, done.stderr
    assert "1 cases, 50 damaged" in done.stdout
    assert "no new difference" in done.stdout


def test_a_new_difference_fails_and_shows_both_answers(tmp_path):
    differs = AGREES.replace('"links": {}', '"links": {"c1": ["metrics/a"]}')
    visualizer, grader = _repo(tmp_path, "visualizer"), _repo(tmp_path, "grader", differs)

    done = _run(visualizer, grader)

    assert done.returncode == 1
    assert "new difference, 1: made-up aa, links" in done.stderr
    assert "links > c1: visualizer None, grader ['metrics/a']" in done.stderr


REJECTS_MISSING = AGREES.replace(
    "    return",
    """    if snapshot.get("metrics") is None:
        return {"accepted": False, "links": {}, "fields": {}}
    return""",
)


def test_a_difference_with_a_known_cause_passes_and_is_counted(tmp_path):
    cases = {**CASES, "cases": [*CASES["cases"], WITHOUT_METRICS]}
    visualizer = _repo(tmp_path, "visualizer", cases=cases)
    grader = _repo(tmp_path, "grader", REJECTS_MISSING, cases)

    done = _run(visualizer, grader)

    assert done.returncode == 0, done.stderr
    assert "a required AA list that is missing (1 made-up, 0 private)" in done.stdout


def test_a_known_cause_does_not_hide_a_second_difference(tmp_path):
    cases = {**CASES, "cases": [*CASES["cases"], WITHOUT_METRICS]}
    also = REJECTS_MISSING.replace(
        '    return {"accepted": True',
        '    fields["extra"] = {} if snapshot["metrics"] else {"new": 1}\n    return {"accepted": True',
    )
    same = AGREES.replace("    return", '    fields["extra"] = {}\n    return')
    visualizer = _repo(tmp_path, "visualizer", same, cases)
    grader = _repo(tmp_path, "grader", also, cases)

    done = _run(visualizer, grader)

    assert done.returncode == 1
    assert "new difference, 1: made-up aa, fields" in done.stderr
    assert "no-metrics" in done.stderr


def test_an_adapter_that_crashes_fails_even_when_both_do(tmp_path):
    crash = "def observe(snapshot, platform):\n    raise KeyError('x')\n"
    visualizer, grader = _repo(tmp_path, "visualizer", crash), _repo(tmp_path, "grader", crash)

    done = _run(visualizer, grader)

    assert done.returncode == 1
    assert "made-up aa, crash" in done.stderr
    assert "KeyError" in done.stderr


def test_different_case_files_fail(tmp_path):
    other = {**CASES, "about": ["changed"]}
    visualizer, grader = _repo(tmp_path, "visualizer"), _repo(tmp_path, "grader", cases=other)

    done = _run(visualizer, grader)

    assert done.returncode == 1
    assert "different copies of tests/parity_cases/adapter-cases.json" in done.stderr


def test_a_commit_that_cannot_be_compared_exits_2(tmp_path):
    visualizer, grader = _repo(tmp_path, "visualizer"), _repo(tmp_path, "grader")

    missing = _run(visualizer, grader, grader_sha="0" * 40)
    _git(grader, "rm", "-q", "tests/parity_observer.py")
    _git(grader, "commit", "-qm", "no observer")
    older = _run(visualizer, grader)
    (tmp_path / "empty").mkdir()
    _git(grader, "revert", "--no-edit", "HEAD")
    absent = _run(visualizer, grader, "--private", str(tmp_path / "nowhere"))
    empty = _run(visualizer, grader, "--private", str(tmp_path / "empty"))

    assert [done.returncode for done in (missing, older, absent, empty)] == [2, 2, 2, 2]
    assert "commit SHA not found" in missing.stderr
    assert "has no parity cases or observer" in older.stderr
    assert "does not exist" in absent.stderr
    assert "has no snapshot" in empty.stderr


def test_one_repository_cannot_stand_in_for_the_other(tmp_path):
    visualizer = _repo(tmp_path, "visualizer")

    done = _run(visualizer, visualizer)

    assert done.returncode == 2
    assert "not a commit of sdr-grader" in done.stderr


def test_private_snapshots_give_totals_and_no_content(tmp_path):
    differs = AGREES.replace(
        '"links": {}', '"links": {m["id"]: ["x"] for m in snapshot["metrics"]}'
    )
    visualizer, grader = _repo(tmp_path, "visualizer"), _repo(tmp_path, "grader", differs)
    folder = tmp_path / "secret-folder"
    folder.mkdir()
    snapshot = {"report_suite": {"rsid": "secret-suite"}, "metrics": [{"id": "secret-metric"}]}
    (folder / "secret-file.json").write_text(json.dumps(snapshot), encoding="utf-8")
    (folder / "broken.json").write_text("{", encoding="utf-8")
    (folder / "list.json").write_text("[]", encoding="utf-8")

    done = _run(visualizer, grader, "--private", str(folder))

    assert done.returncode == 1
    assert "private snapshots compared: 1 aa, 1 other files, 1 unreadable files" in done.stdout
    assert "new difference, 1: private aa, links" in done.stderr
    assert "secret" not in done.stdout + done.stderr


def test_an_error_on_a_private_snapshot_shows_only_its_type(script, tmp_path, monkeypatch, capsys):
    visualizer, grader = _repo(tmp_path, "visualizer"), _repo(tmp_path, "grader")
    folder = tmp_path / "private"
    folder.mkdir()
    (folder / "one.json").write_text('{"report_suite": {"rsid": "secret"}}', encoding="utf-8")
    compare = script.compare

    def fail_on_private(snapshot, platform, observers):
        if snapshot["report_suite"]["rsid"] == "secret":
            raise ValueError("secret")
        return compare(snapshot, platform, observers)

    monkeypatch.setattr(script, "compare", fail_on_private)
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setattr(
        script,
        "_load_observer",
        lambda folder, label: (
            lambda snapshot, platform: {"accepted": True, "links": {}, "fields": {}}
        ),
    )

    code = script.main(
        [
            "--count",
            "0",
            "--private",
            str(folder),
            "--visualizer-root",
            str(visualizer),
            "--visualizer-sha",
            _git(visualizer, "rev-parse", "HEAD"),
            "--grader-root",
            str(grader),
            "--grader-sha",
            _git(grader, "rev-parse", "HEAD"),
        ]
    )

    shown = "".join(capsys.readouterr())
    assert code == 1
    assert "private aa, not compared, ValueError" in shown
    assert "secret" not in shown


def test_a_repair_leaves_the_lists_and_the_definition_with_the_same_names(script):
    """A name inside the ID of another node goes with that node, so its list entry must go too."""
    record = {
        "metric_id": "c1",
        "metric_references": ["orders"],
        "segment_references": [],
        "definition_json": {
            "func": "segment",
            "segment_id": {"func": "metric", "name": "metrics/orders"},
        },
    }
    snapshot = {"metadata": {}, "calculated_metrics": {"metrics": [record]}}
    script._cja_sources(snapshot)
    assert record["definition_json"] == {"func": "segment"}
    assert record["metric_references"] == []


def test_the_same_seed_makes_the_same_damage(script):
    def damaged(seed: int) -> str:
        snapshot = json.loads(json.dumps(CASES["bases"]["aa"]))
        return repr((script.damage(snapshot, random.Random(seed)), snapshot))

    assert damaged(3) == damaged(3)
    assert len({damaged(seed) for seed in range(20)}) > 10
