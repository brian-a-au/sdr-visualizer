"""A folder of snapshots gives the right one, whatever else is in it.

A trend read a folder with one damaged file wrongly in five different ways, and a time in
a filename was missed twice, each time in a form that nobody had tried. So these tests
make every combination.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from sdr_visualizer.cli.main import main
from sdr_visualizer.input.loader import load_snapshot
from sdr_visualizer.input.series import TREND_SNAPSHOT_CAP

CONTRACT = json.loads(
    (Path(__file__).parent / "contracts" / "cja_failed.json").read_text(encoding="utf-8")
)

# What writes a clock after a date: ISO, `date`, Finder, Windows and scripts.
SEPARATORS = ("T", "_", "-", " ")
CLOCKS = ("%H-%M-%S", "%H_%M_%S", "%H:%M:%S", "%H%M%S", "%H-%M", "%H:%M", "%H-%M-%S.%f")


@pytest.mark.parametrize("date", ["%Y-%m-%d", "%Y_%m_%d"])
@pytest.mark.parametrize("clock", CLOCKS)
@pytest.mark.parametrize("separator", SEPARATORS)
def test_a_time_in_a_filename_is_read(separator, clock, date, tmp_path):
    late = datetime(2026, 1, 2, 23, 14, 25).strftime(f"{date}{separator}{clock}")
    for stamp in ("2026-01-02T08-00-00", late, "2026-01-02T12-00-00"):
        (tmp_path / f"CJA_view_{stamp}.json").write_text("{}", encoding="utf-8")
    assert Path(load_snapshot(str(tmp_path))[1]).name == f"CJA_view_{late}.json"


def _snapshot(metrics: int, view: str = "dv_folder") -> dict:
    row = CONTRACT["metrics"][0]
    return {
        "metadata": {"Data View ID": view, "Data View Name": "Folder"},
        "metrics": [{**row, "id": f"metrics/m{index}"} for index in range(metrics)],
        "dimensions": [],
    }


def _bytes(text: str) -> Callable[[Path], object]:
    return lambda path: path.write_bytes(text.encode("utf-8", "surrogatepass"))


BAD_FILES: dict[str, Callable[[Path], object]] = {
    "empty": _bytes(""),
    "not JSON": _bytes("{"),
    "not UTF-8": lambda path: path.write_bytes(b'{"metadata": "\xff"}'),
    "surrogate": _bytes('{"metadata": "\\ud800"}'),
    "a list": _bytes("[]"),
    "another file": _bytes('{"a": 1}'),
    "no records": _bytes('{"metadata": {}, "metrics": 7}'),
    "wrong number": _bytes(
        json.dumps({**_snapshot(1), "segments": [{"segment_id": "s", "nesting_depth": "x"}]})
    ),
    "wrong row": _bytes(json.dumps({**_snapshot(1), "dimensions": [None]})),
    "repeated key": _bytes('{"metadata": {}, "metadata": {}}'),
    "not a number": _bytes('{"metadata": NaN}'),
    "too deep": _bytes("[" * 100_000),
    "broken link": lambda path: path.symlink_to(path.parent / "gone"),
    "folder": lambda path: path.mkdir(),
    "unreadable": lambda path: (path.write_text("{}", encoding="utf-8"), path.chmod(0)),
}


def _trend(folder: Path, tmp_path: Path) -> list[int]:
    """Return the number of metrics in each snapshot of the trend."""
    output = tmp_path / "trend.json"
    argv = [str(folder), "--trend", "--json", str(output), "--output", str(tmp_path / "r.html")]
    assert main(argv) == 0
    trend = json.loads(output.read_text(encoding="utf-8"))["trend"]
    return [snapshot["aggregates"]["metrics"] for snapshot in trend["snapshots"]]


@pytest.mark.parametrize("kind", BAD_FILES)
@pytest.mark.parametrize("day", ["01", "31"], ids=["oldest", "newest"])
def test_a_bad_file_does_not_change_a_trend(kind, day, tmp_path, capsys):
    if kind == "unreadable" and os.geteuid() == 0:
        pytest.skip("root reads every file")
    folder = tmp_path / "series"
    folder.mkdir()
    for index in range(1, 4):
        path = folder / f"CJA_2026-01-0{index + 1}.json"
        path.write_text(json.dumps(_snapshot(index)), encoding="utf-8")
    bad = folder / f"CJA_2026-01-{day}.json"
    BAD_FILES[kind](bad)

    assert _trend(folder, tmp_path) == [1, 2, 3]
    if kind != "folder":
        assert bad.name in capsys.readouterr().err, "the reader does not learn that it was skipped"


def test_a_trend_never_mixes_two_data_views(tmp_path, capsys):
    for day, view in (("01", "dv_a"), ("02", "dv_b"), ("03", "dv_a")):
        path = tmp_path / f"CJA_2026-01-{day}.json"
        path.write_text(json.dumps(_snapshot(1, view=view)), encoding="utf-8")
    assert main([str(tmp_path), "--trend", "--output", str(tmp_path / "r.html")]) == 3
    assert "dv_b" in capsys.readouterr().err


def test_bad_files_take_no_place_in_the_newest_snapshots(tmp_path):
    folder = tmp_path / "series"
    folder.mkdir()
    for index in range(TREND_SNAPSHOT_CAP + 4):
        path = folder / f"CJA_2026-{index // 28 + 1:02d}-{index % 28 + 1:02d}.json"
        path.write_text(json.dumps(_snapshot(index)), encoding="utf-8")
    for index, make in enumerate((BAD_FILES["wrong row"], BAD_FILES["not JSON"])):
        make(folder / f"CJA_2026-12-0{index + 1}.json")
    assert _trend(folder, tmp_path) == list(range(4, TREND_SNAPSHOT_CAP + 4))


@pytest.mark.parametrize("options", [[], ["--at", "2026-01-02"], ["--trend"]], ids=str)
@pytest.mark.parametrize("name", [None, "notes.txt", "data.json.bak"])
def test_a_folder_without_snapshots_says_so(name, options, tmp_path, capsys):
    folder = tmp_path / "series"
    folder.mkdir()
    if name:
        (folder / name).write_text("{}", encoding="utf-8")
    assert main([str(folder), *options, "--output", str(tmp_path / "r.html")]) == 3
    assert "no .json snapshots found" in capsys.readouterr().err


@pytest.mark.parametrize("views", ["ab", "aab", "aabb", "aba", "aaa"])
def test_a_trend_opens_the_newest_snapshot(views, tmp_path, capsys):
    """With as many files of an old data view as of a new one, the trend opened the old one."""
    folder = tmp_path / "series"
    folder.mkdir()
    for index, view in enumerate(views, 1):
        path = folder / f"CJA_2026-01-0{index}.json"
        path.write_text(json.dumps(_snapshot(index, view=f"dv_{view}")), encoding="utf-8")
    metrics = []
    for options in ([], ["--trend"]):
        output = tmp_path / "out.json"
        argv = [str(folder), *options, "--json", str(output), "--output", str(tmp_path / "r.html")]
        if main(argv) == 0:
            payload = json.loads(output.read_text(encoding="utf-8"))
            metrics.append([row["id"] for row in payload["components"]])
        else:
            assert options and len(set(views)) > 1, capsys.readouterr().err
    assert all(rows == metrics[0] and len(rows) == len(views) for rows in metrics)
