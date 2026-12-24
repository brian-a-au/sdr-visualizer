"""A time after the date in a filename, also when a space separates them."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from sdr_visualizer.input.loader import _extract_timestamp, load_snapshot


@pytest.mark.parametrize(
    ("label", "clock"),
    [
        ("09-14-00", (9, 14)),
        ("09:14", (9, 14)),
        ("091400", (9, 14)),
        ("18-30-00.125", (18, 30)),
        ("09-14-00Z", (9, 14)),
        ("09-14-00 (1)", (9, 14)),
        ("09-14-00_export", (9, 14)),
        ("09-14-00-prod", (9, 14)),
    ],
)
def test_a_complete_clock_after_a_space_is_a_time(label, clock):
    path = Path(f"snapshot_2026-04-25 {label}.json")
    assert _extract_timestamp(path) == datetime(2026, 4, 25, *clock)


@pytest.mark.parametrize(
    "label",
    [
        *("2", "(1)", "copy", "2026-04-26", "2026_04_26", "2025 baseline", "1000 rows"),
        *("1200-1300", "0914", "09.14.00", "99-99", "25-00-00", "09-60", "1500ms", "1200x800"),
        *("09-14-00 PM", "09-14 am", "09-14-00+", "09-14-00-12", "0914001"),
    ],
)
def test_other_text_after_a_space_stays_a_label(label):
    path = Path(f"snapshot_2026-04-25 {label}.json")
    assert _extract_timestamp(path) == datetime(2026, 4, 25)


def test_a_folder_gives_the_latest_snapshot_of_a_day(tmp_path):
    """`date '+%Y-%m-%d %H-%M-%S'` writes this form."""
    for clock in ("09-14-00", "18-30-00", "12-00-00"):
        (tmp_path / f"snapshot_2026-04-25 {clock}.json").write_text("{}", encoding="utf-8")
    assert load_snapshot(str(tmp_path))[1].endswith(" 18-30-00.json")
    assert load_snapshot(str(tmp_path), at="2026-04-25T13:00")[1].endswith(" 12-00-00.json")
