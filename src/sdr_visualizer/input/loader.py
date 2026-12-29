"""Input loading for the file, directory, stdin, and live CLI modes.

- Mode 1: file path -> read JSON.
- Mode 2: directory path -> pick the latest snapshot in it, or `--at` to
  pick the closest one not after a target timestamp.
- Mode 3: shell out to cja_auto_sdr / aa_auto_sdr (handled in shell_out.py).
- Mode 4: stdin -> read sys.stdin.

Returns (parsed_snapshot, source_label) so the adapter and the rendered
output can record where the data came from.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.terminal import say
from sdr_visualizer.input.json_io import DuplicateJSONKeyError, unique_object

STDIN_TOKEN = "-"

# Filename timestamp pattern: snapshot_2026-04-25T09-14-00.json or similar.
_TIMESTAMP_RE = re.compile(
    r"(?P<year>\d{4})[-_](?P<month>\d{2})[-_](?P<day>\d{2})"
    r"(?:[T_-](?:(?P<hour>\d{2})[-_:](?P<minute>\d{2})(?:[-_:](?P<second>\d{2}))?"
    # A time without separators, such as T091400. Digits that cannot be a time
    # stay a label, so the file keeps its date.
    r"|(?P<compact>(?:[01]\d|2[0-3])[0-5]\d(?:[0-5]\d)?)(?!\d)))?"
)
# After a space people write many things: " 2" for a copy, " 2026-04-26" for a
# range, " 1000 rows". Only a complete clock counts there, and only when the name
# ends after it or goes on with a word other than AM or PM. sdr-grader has the
# same pattern.
_CLOCK_AFTER_SPACE_RE = re.compile(
    r" (?:[01]\d|2[0-3])"
    r"(?:[-_:][0-5]\d(?![-_:]\d)|(?:[-_:][0-5]\d[-_:]|[0-5]\d)[0-5]\d(?:\.\d+)?"
    r"(?:Z|[+-](?:[01]\d|2[0-3])[-_:]?[0-5]\d)?)"
    r"(?![ _-]?[ap]m\b)(?=$| |[_-][a-z])",
    re.IGNORECASE,
)


def load_snapshot(path_or_token: str, *, at: str | None = None) -> tuple[dict[str, object], str]:
    """Read and parse a snapshot from a file path, directory, or stdin token.

    Returns (parsed_snapshot, source_label).
    """
    if path_or_token == STDIN_TOKEN:
        if at is not None:
            say(
                "sdr-visualizer: --at applies only to snapshot directories; ignoring",
            )
        return _load_stdin()
    p = Path(path_or_token)
    if os.path.isdir(p):
        return _load_from_directory(p, at=at)
    if os.path.isfile(p):
        if at is not None:
            say(
                "sdr-visualizer: --at applies only to snapshot directories; ignoring",
            )
        return _load_from_file(p)
    raise InvalidSnapshotError(f"snapshot path not found: {path_or_token}")


def _load_stdin() -> tuple[dict[str, object], str]:
    # Decode stdin bytes as UTF-8, like file input, instead of the locale
    # encoding of sys.stdin. A text-only stream (no .buffer) is already decoded.
    try:
        buffer = getattr(sys.stdin, "buffer", None)
        # A stream without bytes has no encoding to get wrong.
        # ast-grep-ignore: stdin-is-bytes
        raw = buffer.read().decode("utf-8") if buffer is not None else sys.stdin.read()
    except UnicodeError:
        raise InvalidSnapshotError("stdin is not valid UTF-8") from None
    if not raw.strip():
        raise InvalidSnapshotError("stdin is empty; expected JSON snapshot")
    try:
        snapshot = json.loads(raw, object_pairs_hook=unique_object)
    except DuplicateJSONKeyError:
        raise InvalidSnapshotError("stdin JSON contains duplicate object keys") from None
    except json.JSONDecodeError as exc:
        raise InvalidSnapshotError(f"stdin is not valid JSON: {exc}") from exc
    except ValueError as exc:
        raise InvalidSnapshotError(f"stdin is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise InvalidSnapshotError("stdin JSON exceeds nesting limits") from exc
    return snapshot, "stdin"


def _load_from_file(path: Path) -> tuple[dict[str, object], str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise InvalidSnapshotError(f"could not read {path}: {exc}") from exc
    try:
        snapshot = json.loads(text, object_pairs_hook=unique_object)
    except DuplicateJSONKeyError:
        raise InvalidSnapshotError(f"{path}: JSON contains duplicate object keys") from None
    except json.JSONDecodeError as exc:
        raise InvalidSnapshotError(f"{path}: not valid JSON: {exc}") from exc
    except ValueError as exc:
        raise InvalidSnapshotError(f"{path}: not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise InvalidSnapshotError(f"{path}: JSON exceeds nesting limits") from exc
    return snapshot, str(path)


def _load_from_directory(directory: Path, *, at: str | None) -> tuple[dict[str, object], str]:
    candidates = list_snapshot_candidates(directory)
    if not candidates:
        raise InvalidSnapshotError(f"no .json snapshots found in {directory}")
    chosen = _pick_snapshot(candidates, at=at)
    return _load_from_file(chosen)


def list_snapshot_candidates(directory: Path) -> list[Path]:
    """Return every sorted ``.json`` candidate owned by a snapshot directory."""
    # iterdir() raises when the directory cannot be read; glob() returns no
    # matches instead, which reported an unreadable directory as empty.
    try:
        candidates = sorted(p for p in directory.iterdir() if p.name.endswith(".json"))
    except (OSError, RuntimeError) as exc:
        raise InvalidSnapshotError(
            f"could not inspect snapshot directory {directory}: {exc}"
        ) from exc
    return candidates


def _pick_snapshot(candidates: list[Path], *, at: str | None) -> Path:
    """Pick a single snapshot file from a directory.

    Without `at`: use the most recent by extracted filename timestamp; mtime
    is used only when NO file in the directory carries a filename timestamp.
    With `at`: use the snapshot closest to (and not after) the target.
    """
    annotated: list[tuple[Path, datetime | None]] = [(p, _extract_timestamp(p)) for p in candidates]
    has_timestamp = [(p, ts) for p, ts in annotated if ts is not None]
    if has_timestamp and len(has_timestamp) < len(annotated):
        # Mixed directory: some files carry a filename timestamp, some don't.
        # The un-timestamped ones can't be ordered against the rest, so they are
        # excluded from selection — with the same warning --trend emits.
        for p, ts in annotated:
            if ts is None:
                say(
                    f"sdr-visualizer: warning: skipping {p.name}: no filename timestamp "
                    "while other snapshots have one",
                )
    if not has_timestamp:
        # Fall back to filesystem mtime on the same UTC-naive clock used by
        # filename timestamps and parsed --at values.
        has_timestamp = mtime_candidates(candidates)
        if not has_timestamp:
            raise InvalidSnapshotError(
                f"no readable .json snapshots found in {candidates[0].parent}"
            )

    if at is None:
        return _newest(has_timestamp)

    target = _parse_iso_timestamp(at)
    if target is None:
        raise InvalidSnapshotError(
            f"--at value {at!r} is not a recognized timestamp; "
            "use ISO-8601 (e.g. 2026-04-25 or 2026-04-25T09:14)."
        )
    not_after = [(p, ts) for p, ts in has_timestamp if ts <= target]
    if not_after:
        return _newest(not_after)
    raise InvalidSnapshotError(f"no snapshot in directory is at or before {at!r}")


def _newest(stamped: list[tuple[Path, datetime]]) -> Path:
    # Equal timestamps go to the last name, as in --trend.
    return max(stamped, key=lambda pair: (pair[1], pair[0].name))[0]


def _extract_timestamp(path: Path) -> datetime | None:
    stem = path.stem
    match = _TIMESTAMP_RE.search(stem)
    if not match:
        return None
    if match.end() == match.end("day") and _CLOCK_AFTER_SPACE_RE.match(stem, match.end()):
        stem = f"{stem[: match.end()]}T{stem[match.end() + 1 :]}"
        match = _TIMESTAMP_RE.match(stem, match.start()) or match
    parts = match.groupdict()
    try:
        year = int(parts["year"])
        month = int(parts["month"])
        day = int(parts["day"])
        compact = parts["compact"] or ""
        hour = int(parts["hour"] or compact[:2] or 0)
        minute = int(parts["minute"] or compact[2:4] or 0)
        second = int(parts["second"] or compact[4:] or 0)
        return datetime(year, month, day, hour, minute, second)
    except (TypeError, ValueError):
        return None


def _mtime_timestamp(path: Path) -> datetime:
    """Return filesystem mtime on the loader's UTC-naive comparison clock."""
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).replace(tzinfo=None)


def mtime_candidates(candidates: list[Path]) -> list[tuple[Path, datetime]]:
    """Pair candidates with mtime, skipping any that cannot be inspected.

    A dangling symlink or a file removed after listing has no mtime. It stays
    a protected output candidate, but it cannot be selected.
    """
    stamped = []
    for path in candidates:
        try:
            stamped.append((path, _mtime_timestamp(path)))
        except OSError:
            say(
                f"sdr-visualizer: warning: skipping {path.name}: could not read file metadata",
            )
    return stamped


def _parse_iso_timestamp(value: str) -> datetime | None:
    candidate = value.strip().replace("/", "-")
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
        if parsed.tzinfo is not None:
            # Filename timestamps are naive; compare on the UTC clock.
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    except (ValueError, OverflowError):
        # OverflowError: an offset pushes the value outside datetime's range.
        return None
    return parsed
