"""The generator's credential notice lines and error lines in live mode.

The child's stderr stays hidden, except these lines. They carry no
implementation names or owners, and rule L1.1 of the Adobe credentials
standard keeps every part of the secret out of them.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from sdr_visualizer.cli.main import main
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.input import shell_out

# cja_auto_sdr prints "Notice [code]: text". aa_auto_sdr prints the same form
# from its next release, and "notice: text" before it. Both generators print
# "Error [code]: text" on a failed credential lookup from their next releases.
CJA_NOTICE = (
    "Notice [dotenv_and_config_differ]: The .env file and the config.json file in "
    "/home/example hold different credentials. This run uses the .env file."
)
AA_NOTICE = (
    "notice: config.json set some credential fields and not scopes, so this source "
    "was skipped. Release 1.27.0 will stop with an error in this situation."
)
ERROR_LINE = (
    "Error [partial_source]: The credential in the environment variables is missing: "
    "SCOPES. A credential needs org_id, client_id, secret and scopes, and all four "
    "come from one source."
)
FAKE_SECRET = "p8e-FAKE0SECRET0VALUE0NOT0REAL0x9Q"
PRIVATE_LINES = (
    "INFO Loading data view 'Acme Retail Web' owned by Jane Example",
    f"DEBUG token request client_secret={FAKE_SECRET}",
    "Traceback (most recent call last): /Users/example/private/path.py",
)


def _stderr_with(*lines: str) -> str:
    return "".join(f"{line}\n" for line in (PRIVATE_LINES[0], *lines, *PRIVATE_LINES[1:]))


def _succeed_with_stderr(monkeypatch: pytest.MonkeyPatch, stderr: str | None) -> None:
    monkeypatch.setattr(shell_out.shutil, "which", lambda name: "/bin/" + name)

    def run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr=stderr)

    monkeypatch.setattr(shell_out.subprocess, "run", run)


def _fail_with_stderr(monkeypatch: pytest.MonkeyPatch, stderr: str | bytes | None) -> None:
    monkeypatch.setattr(shell_out.shutil, "which", lambda name: "/bin/" + name)

    def run(cmd, **_kwargs):
        raise subprocess.CalledProcessError(1, cmd, output="", stderr=stderr)

    monkeypatch.setattr(shell_out.subprocess, "run", run)


def _assert_private_values_absent(text: str) -> None:
    for line in PRIVATE_LINES:
        assert line not in text
    assert FAKE_SECRET not in text
    assert "Acme Retail Web" not in text
    assert "Jane Example" not in text
    assert "/Users/example/private" not in text


@pytest.mark.parametrize("line", [CJA_NOTICE, AA_NOTICE, ERROR_LINE])
def test_each_form_passes_once_when_the_child_succeeds(monkeypatch, capsys, line) -> None:
    _succeed_with_stderr(monkeypatch, _stderr_with(line))

    snapshot, _source = shell_out.shell_aa("rs1")

    assert snapshot == {}
    err = capsys.readouterr().err
    assert err == f"{line}\n"
    _assert_private_values_absent(err)


@pytest.mark.parametrize("line", [CJA_NOTICE, AA_NOTICE, ERROR_LINE])
def test_each_form_passes_once_when_the_child_fails(monkeypatch, capsys, line) -> None:
    _fail_with_stderr(monkeypatch, _stderr_with(line))

    with pytest.raises(InvalidSnapshotError) as raised:
        shell_out.shell_cja("dv1")

    message = str(raised.value)
    assert "cja_auto_sdr exited 1" in message
    assert "except its notice lines and error lines" in message
    err = capsys.readouterr().err
    assert err == f"{line}\n"
    _assert_private_values_absent(err + message)


def test_lines_pass_in_order_when_the_child_fails_with_bytes(monkeypatch, capsys) -> None:
    stderr = _stderr_with(CJA_NOTICE, AA_NOTICE, ERROR_LINE).encode("utf-8") + b"\xff\n"
    _fail_with_stderr(monkeypatch, stderr)

    with pytest.raises(InvalidSnapshotError):
        shell_out.shell_aa("rs1")

    assert capsys.readouterr().err == f"{CJA_NOTICE}\n{AA_NOTICE}\n{ERROR_LINE}\n"


@pytest.mark.parametrize("stderr", [None, "", "\n\n"])
def test_empty_stderr_prints_nothing(monkeypatch, capsys, stderr) -> None:
    _succeed_with_stderr(monkeypatch, stderr)

    shell_out.shell_aa("rs1")

    assert capsys.readouterr().err == ""


def test_whole_lines_pass_when_the_child_times_out(monkeypatch, capsys) -> None:
    monkeypatch.setattr(shell_out.shutil, "which", lambda name: "/bin/" + name)
    # After a timeout, subprocess hands back bytes even in text mode, and the
    # last line can be cut.
    partial = f"{PRIVATE_LINES[0]}\n{ERROR_LINE}\nError [partial_source]: cut he".encode()

    def run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"], stderr=partial)

    monkeypatch.setattr(shell_out.subprocess, "run", run)

    with pytest.raises(InvalidSnapshotError, match="exceeded 600-second timeout"):
        shell_out.shell_aa("rs1")

    assert capsys.readouterr().err == f"{ERROR_LINE}\n"


@pytest.mark.parametrize(
    "line",
    [
        "Notice [Partial]: a code in upper case",
        "Notice [partial-source]: a code with a hyphen",
        "Notice []: no code",
        "Notice [code] no colon",
        "Error [Partial]: a code in upper case",
        "Error []: no code",
        "Error: no code",
        "error: lower case error with no code",
        "ERROR [partial_source]: upper case",
        "error [partial_source]: lower case with a code",
        " Error [partial_source]: a leading space",
        "\x1b[1mError [partial_source]: an escape sequence first",
        "\x07Notice [partial_source]: a bell first",
        "‮Error [partial_source]: a direction mark first",
        "xError [partial_source]: text before the line",
        "NOTICE: Both environment variables AND config file detected",
        "Notice: no code",
        "Warning [file_readable_by_others]: a warning is not passed",
        "warning: a warning is not a notice",
        "notice:no space",
        "Error [partial_source]:no space",
        "Notice [mixed_sources]: \x1b[2K\x07",
        "Error [partial_source]: \x1b]8;;file:///x\x07\x1b]8;;\x07",
        '{"level": "ERROR", "kind": "error", "code": "partial_source"}',
    ],
)
def test_lines_of_any_other_form_stay_hidden(monkeypatch, capsys, line) -> None:
    _succeed_with_stderr(monkeypatch, line + "\n")

    shell_out.shell_aa("rs1")

    assert capsys.readouterr().err == ""


def test_a_secret_or_a_name_in_any_other_line_stays_hidden(monkeypatch, capsys) -> None:
    stderr = (
        f"ERROR sign-in failed with client_secret={FAKE_SECRET}\n"
        f"{ERROR_LINE}\n"
        f"Error [partial_source] {FAKE_SECRET}\n"
        f"secret: {FAKE_SECRET}\n"
        "Data view 'Acme Retail Web', owner Jane Example\n"
    )
    _fail_with_stderr(monkeypatch, stderr)

    with pytest.raises(InvalidSnapshotError) as raised:
        shell_out.shell_aa("rs1")

    err = capsys.readouterr().err
    assert err == f"{ERROR_LINE}\n"
    _assert_private_values_absent(err + str(raised.value))
    windows = {FAKE_SECRET[index : index + 4] for index in range(len(FAKE_SECRET) - 3)}
    assert not any(window in err for window in windows)


def test_lines_lose_control_characters_and_escape_sequences(monkeypatch, capsys) -> None:
    line = (
        "Error [partial_source]: \x1b[31mred\x1b[0m \x1b]8;;file:///x\x07link\x1b]8;;\x07 "
        "bell\x07 back\x08 cr\rnul\x00 c1\x9b2J bidi‮ end next\x1b"
    )
    _succeed_with_stderr(monkeypatch, line + "\r\n")

    shell_out.shell_aa("rs1")

    assert capsys.readouterr().err == (
        "Error [partial_source]: red link bell back crnul c12J bidi endnext\n"
    )


def test_each_distinct_line_is_printed_once(monkeypatch, capsys) -> None:
    stderr = (
        f"{CJA_NOTICE}\n{ERROR_LINE}\n{CJA_NOTICE}\n{CJA_NOTICE}\x07\n"
        f"{ERROR_LINE}\r\n{AA_NOTICE}\n{ERROR_LINE}   \n"
    )
    _succeed_with_stderr(monkeypatch, stderr)

    shell_out.shell_aa("rs1")

    assert capsys.readouterr().err == f"{CJA_NOTICE}\n{ERROR_LINE}\n{AA_NOTICE}\n"


def test_line_length_and_count_are_limited(monkeypatch, capsys) -> None:
    long_line = "Error [partial_source]: " + "y" * 5000
    limit = shell_out.MAX_CHILD_LINES
    many = "".join(f"Notice [mixed_sources]: line {number}\n" for number in range(limit + 5))
    _succeed_with_stderr(monkeypatch, long_line + "\n" + many)

    shell_out.shell_aa("rs1")

    lines = capsys.readouterr().err.splitlines()
    assert lines[0] == long_line[: shell_out.MAX_CHILD_LINE_CHARS] + "..."
    assert lines[1:limit] == [f"Notice [mixed_sources]: line {n}" for n in range(limit - 1)]
    assert lines[limit:] == [
        "sdr-visualizer: warning: aa_auto_sdr printed more notice lines and error lines; "
        "6 not shown"
    ]


def test_limits_are_above_real_lines() -> None:
    # A real line is a few sentences with at most one file path, and a
    # generator has fewer than ten notice and error codes.
    assert shell_out.MAX_CHILD_LINE_CHARS == 2000
    assert shell_out.MAX_CHILD_LINES == 20


def test_cli_prints_the_error_line_of_a_failed_child(tmp_path, monkeypatch, capsys) -> None:
    _fail_with_stderr(monkeypatch, _stderr_with(ERROR_LINE))
    output = tmp_path / "report.html"

    rc = main(["--rsid", "rs1", "--output", str(output), "--quiet"])

    assert rc == 3
    assert not output.exists()
    err = capsys.readouterr().err
    assert err.startswith(f"{ERROR_LINE}\nsdr-visualizer: aa_auto_sdr exited 1;")
    _assert_private_values_absent(err)


@pytest.mark.skipif(os.name != "posix", reason="the fake generator is a POSIX script")
def test_a_real_child_process_passes_only_its_credential_lines(tmp_path, monkeypatch, capsys):
    script = tmp_path / "aa_auto_sdr"
    stderr = _stderr_with(AA_NOTICE, ERROR_LINE, AA_NOTICE)
    script.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stderr.write({stderr!r})\nsys.exit(2)\n",
        encoding="utf-8",
    )
    script.chmod(0o700)
    monkeypatch.setattr(shell_out.shutil, "which", lambda _name: str(script))

    with pytest.raises(InvalidSnapshotError, match="aa_auto_sdr exited 2") as raised:
        shell_out.shell_aa("rs1")

    err = capsys.readouterr().err
    assert err == f"{AA_NOTICE}\n{ERROR_LINE}\n"
    _assert_private_values_absent(err + str(raised.value))
