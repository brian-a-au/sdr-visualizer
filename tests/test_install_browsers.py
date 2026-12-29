"""The CI browser install must be able to succeed on its second attempt."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "install_browsers.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _run(tmp_path, outcomes, mirrors, **variables):
    """Run the script with stub commands. ``outcomes`` are the exits of the attempts."""
    folder = tmp_path / "bin"
    folder.mkdir()
    log = tmp_path / "log"
    codes = tmp_path / "codes"
    codes.write_text("".join(f"{code}\n" for code in outcomes), encoding="utf-8")
    listing = tmp_path / "mirrors.txt"
    listing.write_text(mirrors, encoding="utf-8")
    stubs = {
        "timeout": f'echo "install" >> "{log}"\necho "$*" >> "{tmp_path}/commands"\ncode=$(head -1 "{codes}")\n'
        f'tail -n +2 "{codes}" > "{codes}.next"; mv "{codes}.next" "{codes}"\nexit "$code"\n',
        # Only the change of the mirror list runs. The rest is recorded.
        "sudo": f'echo "$*" >> "{log}"\nif [ "$1" = sed ]; then shift; exec sed "$@"; fi\n',
        "apt-get": "exit 0\n",
        "pgrep": "exit 1\n",
        "sleep": "exit 0\n",
    }
    for name, body in stubs.items():
        path = folder / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
    environment = {
        **os.environ,
        "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
        "APT_MIRROR_LIST": str(listing),
        **variables,
    }
    done = subprocess.run(
        ["bash", str(SCRIPT), "--locked"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    return done, log.read_text(encoding="utf-8").splitlines(), listing.read_text(encoding="utf-8")


NEAR = "http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n"
OTHER = "https://archive.ubuntu.com/ubuntu/\tpriority:2\n"


def test_a_stalled_attempt_frees_the_package_lock_and_changes_the_mirror(tmp_path):
    done, log, mirrors = _run(tmp_path, [124, 0], NEAR + OTHER)
    assert done.returncode == 0, done.stderr
    assert log[0] == log[-1] == "install"
    assert log[1:4] == [
        "pkill -TERM -x apt-get|dpkg",
        "pkill -KILL -x apt-get|dpkg",
        "dpkg --configure -a",
    ]
    assert mirrors == OTHER
    assert "attempt 1 of 2 timed out after 150s" in done.stdout


def test_the_only_mirror_is_kept(tmp_path):
    done, _, mirrors = _run(tmp_path, [1, 0], NEAR)
    assert done.returncode == 0
    assert mirrors == NEAR


def test_a_normal_install_changes_nothing(tmp_path):
    done, log, mirrors = _run(tmp_path, [0], NEAR + OTHER)
    assert (done.returncode, log, mirrors) == (0, ["install"], NEAR + OTHER)


def test_two_failures_stop_the_job(tmp_path):
    done, log, _ = _run(tmp_path, [124, 1], NEAR + OTHER)
    assert done.returncode == 1
    assert log.count("install") == 2
    assert "did not finish after 2 attempts" in done.stdout


@pytest.mark.parametrize(
    ("variables", "browsers"), [({}, "chromium webkit"), ({"BROWSERS": "webkit"}, "webkit")]
)
def test_a_job_can_install_one_browser(tmp_path, monkeypatch, variables, browsers):
    monkeypatch.delenv("BROWSERS", raising=False)
    done, _, _ = _run(tmp_path, [0], NEAR, **variables)
    assert done.returncode == 0, done.stderr
    command = (tmp_path / "commands").read_text(encoding="utf-8").strip()
    assert command.endswith(f"150 uv run --locked playwright install --with-deps {browsers}")
