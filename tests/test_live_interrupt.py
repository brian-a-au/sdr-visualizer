"""A stopped live run must stop its exporter and remove the snapshot folder."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from sdr_visualizer.cli.main import main
from sdr_visualizer.core.interrupts import interrupt_on_termination, run_child
from sdr_visualizer.input import lineage_discovery
from sdr_visualizer.usage import collector, sdk_worker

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


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


def _start_exporter(monkeypatch):
    run_child(SLEEPER, timeout=30)


def _start_discovery(monkeypatch):
    lineage_discovery._run_bounded(  # noqa: SLF001 - process boundary
        SLEEPER, env=dict(os.environ), stdout_limit=1, stderr_limit=1, timeout_seconds=30
    )


def _start_collector(monkeypatch):
    monkeypatch.setattr(collector, "worker_command", lambda _name: SLEEPER)
    collector._acquire({})  # noqa: SLF001 - process boundary


def _start_matcher(monkeypatch):
    monkeypatch.setattr(sdk_worker, "worker_command", lambda _name: SLEEPER)
    component = {"type": "metric", "id": "metrics/m1"}
    project = {"id": "p1", "name": "P1", "definition": {}}
    sdk_worker.match_projects("cja", [project], [component], "2026-12-21T00:00:00Z")


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
@pytest.mark.parametrize(
    "start", [_start_exporter, _start_discovery, _start_collector, _start_matcher]
)
def test_signal_while_a_child_starts_still_stops_it(start, number, monkeypatch):
    """The signal lands before Popen returns, when no caller knows the child yet."""
    real_popen = subprocess.Popen
    started = []

    def popen(*args, **kwargs):
        started.append(real_popen(*args, **kwargs))
        os.kill(os.getpid(), number)
        time.sleep(0)
        return started[0]

    before = signal.getsignal(number)
    monkeypatch.setattr(subprocess, "Popen", popen)
    try:
        with pytest.raises(KeyboardInterrupt), interrupt_on_termination():
            start(monkeypatch)
        assert started[0].wait(timeout=5) != 0
    finally:
        for process in started:
            process.kill()
            process.wait()
    assert signal.getsignal(number) is before


def test_a_child_over_its_time_limit_is_stopped_with_its_output():
    program = "import sys, time; sys.stderr.write('seen\\n'); sys.stderr.flush(); time.sleep(60)"
    begun = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        run_child([sys.executable, "-c", program], timeout=3)
    assert time.monotonic() - begun < 30
    assert b"seen" in caught.value.stderr


def test_a_child_can_run_outside_the_main_thread():
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run_child, [sys.executable, "-c", "print(1)"], timeout=30).result()
    assert result.stdout.strip() == b"1"


# Runs a command and sends itself a signal at one point of the write.
SIGNAL_WHILE_WRITING = """
import json, os, sys
number, command, snapshot, output = int(sys.argv[1]), *sys.argv[2:]
replace = os.replace
def stopped(*paths):
    os.kill(os.getpid(), number)
    return replace(*paths)
os.replace = stopped
if command == "lineage":
    from sdr_visualizer.adapters.cja_lineage import adapt
    from sdr_visualizer.cli import lineage
    topology = adapt(json.load(open(snapshot)), scope_label="S")
    lineage.acquire_live = lambda *a, **k: topology
    sys.exit(lineage.main(["--live", "--binary", "/usr/bin/true", "--output", output]))
from sdr_visualizer.cli import main as catalog
if command == "live":
    catalog.shell_cja = lambda *a, **k: (json.load(open(snapshot)), "live")
source = ["--dataview", "dv_example"] if command == "live" else [snapshot]
sys.exit(catalog.main([*source, "--output", output]))
"""


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
@pytest.mark.parametrize("command", ["live", "saved", "lineage"])
def test_signal_while_writing_leaves_only_a_complete_report(command, number, tmp_path):
    fixture = "cja_lineage_shared.json" if command == "lineage" else "cja_snapshot_clean.json"
    output = tmp_path / "out.html"
    output.write_text("old", encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-c", SIGNAL_WHILE_WRITING, str(int(number)), command]
        + [str(FIXTURES / fixture), str(output)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    # A saved snapshot needs no cleanup, so the signal keeps its normal effect.
    assert done.returncode == (-number if command == "saved" else 1)
    if command != "saved":
        assert "interrupted" in done.stderr and "Traceback" not in done.stderr
    assert [path.name for path in tmp_path.iterdir()] == ["out.html"]
    assert output.read_text(encoding="utf-8").rstrip().endswith("</html>")


def test_a_write_works_where_signals_cannot_be_held(monkeypatch, tmp_path):
    from sdr_visualizer.cli.workspace_usage import write_report

    monkeypatch.delattr(signal, "pthread_sigmask")
    write_report(tmp_path / "out.html", "text")
    assert (tmp_path / "out.html").read_text(encoding="utf-8") == "text"
