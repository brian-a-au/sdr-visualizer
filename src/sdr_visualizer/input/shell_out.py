"""Live mode: shell out to cja_auto_sdr / aa_auto_sdr.

The visualizer does not call Adobe APIs directly. To run against a live
data view or report suite, it asks the upstream snapshot tool for JSON
and parses the emitted snapshot as if it were a Mode 1 file.

The child's stderr stays hidden, except its credential notice lines and error
lines. See :func:`_pass_child_lines`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.interrupts import run_child
from sdr_visualizer.core.terminal import say
from sdr_visualizer.input.json_io import DuplicateJSONKeyError, unique_object

SHELL_OUT_TIMEOUT_SECONDS = 600

# The credential notice lines and error lines of the generator child, the only
# part of its stderr that sdr-visualizer shows. The other lines can quote
# implementation names and owners, so they stay hidden. The Adobe credentials
# standard (rule L1.1) keeps every part of the secret out of these lines.
# cja_auto_sdr prints "Notice [code]: text", and aa_auto_sdr prints it from its
# next release and "notice: text" before. Both print "Error [code]: text" on a
# failed credential lookup from their next releases. The child's stderr is
# untrusted text, so each line loses its control characters and terminal
# escape sequences, and the length and number of lines are limited. A real
# line is a few sentences with at most one file path, and a generator has
# fewer than ten notice and error codes, so no real line reaches these limits.
# This mirrors the notice lines of sdr-grader and adds the error form.
MAX_CHILD_LINE_CHARS = 2000
MAX_CHILD_LINES = 20
_CHILD_LINE_PREFIX = r"(?:Notice \[[a-z0-9_]+\]|notice|Error \[[a-z0-9_]+\]): "
_CHILD_LINE_START = re.compile(_CHILD_LINE_PREFIX)
_CHILD_LINE = re.compile(_CHILD_LINE_PREFIX + r"\S.*")
_TERMINAL_ESCAPE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]?|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|.?)",
    re.DOTALL,
)
_HIDDEN_CHARACTER_CATEGORIES = {"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"}


def _profile_args(profile: str | None) -> list[str]:
    """The ``--profile`` option for the child, after a check of the name.

    Mirrors sdr-grader. A valid name starts with a letter or a digit, so the
    child cannot read it as an option, and it holds no path separator. The
    message does not repeat the name, because the name can hold control
    characters.
    """
    if profile is None:
        return []
    from sdr_visualizer.usage.credential_source import PROFILE_NAME_RULE, valid_profile_name

    if not valid_profile_name(profile):
        raise InvalidSnapshotError(
            f"invalid profile name [invalid_profile_name]: {PROFILE_NAME_RULE}"
        )
    return ["--profile", profile]


def _profile_test_hint(tool: str, profile: str | None) -> str:
    # The child's own error output is hidden, so name the command that shows
    # whether the credential works.
    name = profile if profile is not None else "NAME"
    return (
        f"The error output of {tool} is hidden, except its notice and error lines. To test "
        f"the credential of a profile, run: {tool} --profile-test {name}"
    )


def _clean_child_line(line: str) -> str:
    """Remove terminal escape sequences and characters that a terminal acts on."""
    line = _TERMINAL_ESCAPE.sub("", line)
    return "".join(
        character
        for character in line
        if unicodedata.category(character) not in _HIDDEN_CHARACTER_CATEGORIES
    )


def _child_lines(stderr: str) -> list[str]:
    """Return the distinct, cleaned notice and error lines of ``stderr``, in order.

    The form is checked on the raw line first, so a line that takes the form
    only once its control characters are removed stays hidden.
    """
    found: list[str] = []
    seen: set[str] = set()
    for raw_line in stderr.split("\n"):
        raw_line = raw_line.removesuffix("\r")
        if _CHILD_LINE_START.match(raw_line) is None:
            continue
        line = _clean_child_line(raw_line).rstrip()
        if _CHILD_LINE.fullmatch(line) is None:
            continue
        if len(line) > MAX_CHILD_LINE_CHARS:
            line = line[:MAX_CHILD_LINE_CHARS] + "..."
        if line not in seen:
            seen.add(line)
            found.append(line)
    return found


def _pass_child_lines(
    tool: str, stderr: str | bytes | None, *, whole_lines_only: bool = False
) -> None:
    """Print the child's notice and error lines on stderr. Every other line stays hidden.

    ``whole_lines_only`` drops a last line that has no line end, because a
    child that was stopped can leave its last line cut.
    """
    if not stderr:
        return
    if isinstance(stderr, str):
        stderr = stderr.encode("utf-8", errors="surrogateescape")
    stderr = stderr.decode("utf-8", errors="replace")
    if whole_lines_only:
        stderr = stderr[: stderr.rfind("\n") + 1]
    lines = _child_lines(stderr)
    for line in lines[:MAX_CHILD_LINES]:
        say(line)
    if len(lines) > MAX_CHILD_LINES:
        say(
            f"sdr-visualizer: warning: {tool} printed more notice and error lines; "
            f"{len(lines) - MAX_CHILD_LINES} not shown",
        )


def shell_cja(
    dataview_id: str,
    *,
    extra_args: list[str] | None = None,
    profile: str | None = None,
) -> tuple[dict[str, object], str]:
    """Shell out to cja_auto_sdr against a CJA data view ID.

    ``profile`` is a profile name for the child. It is checked against the
    profile name rule and added after ``extra_args`` as ``--profile <name>``.
    """
    _require_positional_id(dataview_id, flag="--dataview")
    extra = [*(extra_args or []), *_profile_args(profile)]
    try:
        with tempfile.TemporaryDirectory(prefix="sdr-visualizer-cja-") as output_dir:
            return _shell_out(
                "cja_auto_sdr",
                [
                    dataview_id,
                    "--format",
                    "json",
                    "--output-dir",
                    output_dir,
                    "--include-all-inventory",
                    "--quiet",
                    *extra,
                ],
                flag="--dataview",
                json_output_dir=Path(output_dir),
                profile=profile,
            )
    except OSError as exc:
        raise InvalidSnapshotError(f"cja_auto_sdr temporary output handling failed: {exc}") from exc


def shell_aa(
    rsid: str,
    *,
    extra_args: list[str] | None = None,
    profile: str | None = None,
) -> tuple[dict[str, object], str]:
    """Shell out to aa_auto_sdr against an AA report suite ID.

    ``profile`` is handled as in :func:`shell_cja`.
    """
    _require_positional_id(rsid, flag="--rsid")
    extra = [*(extra_args or []), *_profile_args(profile)]
    return _shell_out(
        "aa_auto_sdr",
        [rsid, "--format", "json", "--output", "-", *extra],
        flag="--rsid",
        profile=profile,
    )


def _require_positional_id(identifier: str, *, flag: str) -> None:
    # The ID is the upstream tool's first positional argument. An empty or
    # dash-leading value would be read there as a missing ID or an option.
    if not identifier or identifier.startswith("-"):
        raise InvalidSnapshotError(
            f"{flag} requires an ID that is not empty and does not start with '-'"
        )


def _shell_out(
    tool: str,
    argv: list[str],
    *,
    flag: str,
    json_output_dir: Path | None = None,
    profile: str | None = None,
) -> tuple[dict[str, object], str]:
    binary = shutil.which(tool)
    if not binary:
        raise InvalidSnapshotError(
            f"{tool} not found on PATH; install it before using {flag}, or "
            "pass a snapshot file path / stdin instead."
        )
    cmd = [binary, *argv]
    try:
        result = run_child(
            cmd,
            text=True,
            encoding="utf-8",
            # A stray byte in a hidden log line must not reject a good snapshot.
            # The snapshot text itself is checked below.
            errors="surrogateescape",
            timeout=SHELL_OUT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        _pass_child_lines(tool, exc.stderr, whole_lines_only=True)
        raise InvalidSnapshotError(
            f"{tool} exceeded {SHELL_OUT_TIMEOUT_SECONDS}-second timeout"
        ) from exc
    except subprocess.CalledProcessError as exc:
        # Generator stderr can quote implementation names and owners; keep it out
        # of diagnostics, as sdr-grader does. Only its notice and error lines pass.
        _pass_child_lines(tool, exc.stderr)
        raise InvalidSnapshotError(
            f"{tool} exited {exc.returncode}. Run {tool} directly to see the details. "
            f"{_profile_test_hint(tool, profile)}"
        ) from None
    except (OSError, UnicodeError) as exc:
        raise InvalidSnapshotError(f"{tool} could not be invoked: {exc}") from exc
    _pass_child_lines(tool, result.stderr)

    if json_output_dir is None:
        try:
            snapshot_text = result.stdout
            snapshot_text.encode("utf-8")
        except UnicodeError as exc:
            raise InvalidSnapshotError(f"{tool} output is not valid UTF-8: {exc}") from exc
    else:
        try:
            json_outputs = [
                path
                for path in json_output_dir.iterdir()
                if path.suffix == ".json" and os.path.isfile(path)
            ]
        except OSError as exc:
            raise InvalidSnapshotError(
                f"{tool} JSON outputs could not be inspected: {exc}"
            ) from exc
        if len(json_outputs) != 1:
            raise InvalidSnapshotError(
                f"{tool} produced {len(json_outputs)} JSON outputs; expected exactly one"
            )
        try:
            snapshot_text = json_outputs[0].read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise InvalidSnapshotError(f"{tool} JSON output could not be read: {exc}") from exc

    try:
        snapshot = json.loads(snapshot_text, object_pairs_hook=unique_object)
    except DuplicateJSONKeyError:
        raise InvalidSnapshotError(f"{tool} output contains duplicate object keys") from None
    except json.JSONDecodeError as exc:
        raise InvalidSnapshotError(f"{tool} produced output that is not valid JSON: {exc}") from exc
    except ValueError as exc:
        raise InvalidSnapshotError(f"{tool} produced output that is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise InvalidSnapshotError(f"{tool} output JSON exceeds nesting limits") from exc
    return snapshot, f"shell-out:{tool} {argv[0]}"
