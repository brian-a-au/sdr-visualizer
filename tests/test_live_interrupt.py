"""A stopped live run must stop its exporter and remove the snapshot folder."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sdr_visualizer.cli.main import main

FIXTURES = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX signals")

EXPORTER = f"""#!{sys.executable}
import os, pathlib, sys, time
home = pathlib.Path(__file__).parent.parent
if "--output-dir" in sys.argv:
    folder = pathlib.Path(sys.argv[sys.argv.index("--output-dir") + 1])
    (folder / "snapshot.json").write_text("{{}}")
(home / "pid.tmp").write_text(str(os.getpid()))
(home / "pid.tmp").rename(home / "pid")
time.sleep(60)
"""


def _wait_until(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
@pytest.mark.parametrize("command", ["catalog", "lineage"])
def test_signal_during_a_live_run_stops_the_exporter(command, number, tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    exporter = folder / "cja_auto_sdr"
    exporter.write_text(EXPORTER, encoding="utf-8")
    exporter.chmod(0o755)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    output = tmp_path / "out.html"
    argv = {
        "catalog": ["sdr_visualizer", "--dataview", "dv_example"],
        "lineage": ["sdr_visualizer.cli.lineage", "--live", "--binary", str(exporter)],
    }[command]
    environment = {
        **os.environ,
        "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(temporary),
    }
    process = subprocess.Popen(
        [sys.executable, "-m", *argv, "--output", str(output)],
        env=environment,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _wait_until((tmp_path / "pid").exists)
        exporter_pid = int((tmp_path / "pid").read_text())
        process.send_signal(number)
        _, err = process.communicate(timeout=20)
    finally:
        process.kill()
    assert process.returncode == 1
    assert "interrupted" in err
    assert "Traceback" not in err
    _wait_until(lambda: not _running(exporter_pid))
    assert list(temporary.iterdir()) == []
    assert not output.exists()


@pytest.mark.parametrize("bad_stdout", [False, True])
def test_only_the_snapshot_must_be_utf8(bad_stdout, tmp_path, monkeypatch, capsys):
    snapshot = json.dumps(
        json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))
    ).encode()
    if bad_stdout:
        snapshot = snapshot.replace(b'"', b'"\xff', 1)
    (tmp_path / "snapshot").write_bytes(snapshot)
    exporter = tmp_path / "aa_auto_sdr"
    exporter.write_text(
        f"#!/bin/sh\nprintf 'log \\377\\nnotice: seen \\377\\n' >&2\ncat '{tmp_path}/snapshot'\n",
        encoding="utf-8",
    )
    exporter.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    output = tmp_path / "out.html"
    code = main(["--rsid", "examplersid", "--output", str(output), "--quiet"])
    err = capsys.readouterr().err
    assert "notice: seen" in err
    assert "log" not in err
    assert code == (3 if bad_stdout else 0)
    assert output.exists() is not bad_stdout
