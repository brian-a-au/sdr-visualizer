"""Auto-detect platform from a parsed JSON snapshot's top-level shape.

CJA snapshots have a `metadata` object with "Data View ID" and top-level
`metrics` / `dimensions` arrays. AA snapshots have `report_suite` with
rsid plus top-level `metrics` / `dimensions` / (often) classifications.

Both generators also write a diff snapshot, which sdr-visualizer does not read.
`diff_snapshot_tool` recognizes one so the error can name the right file.
"""

from __future__ import annotations

from typing import Any

from sdr_visualizer.core.exceptions import UnknownPlatformError


def detect_platform(snapshot: Any) -> str:
    """Return 'cja' or 'aa'. Raise UnknownPlatformError on ambiguous shape."""
    if not isinstance(snapshot, dict):
        raise UnknownPlatformError("snapshot is not a JSON object; cannot auto-detect platform")
    metadata = snapshot.get("metadata")
    looks_cja = isinstance(metadata, dict) and any(
        k in metadata for k in ("Data View ID", "data_view_id", "dataViewId")
    )
    looks_cja = looks_cja or "data_view" in snapshot or "dataView" in snapshot
    # Same key choice as the AA adapter: `report_suite` whenever present.
    rs = snapshot["report_suite"] if "report_suite" in snapshot else snapshot.get("reportSuite")
    looks_aa = isinstance(rs, dict) and bool(rs.get("rsid") or rs.get("RSID"))

    if looks_cja and looks_aa:
        raise UnknownPlatformError(
            "snapshot matches both CJA and AA shapes; pass --platform cja|aa to override"
        )
    if looks_cja:
        return "cja"
    if looks_aa:
        return "aa"
    raise UnknownPlatformError(
        "could not auto-detect platform from snapshot shape; pass --platform cja|aa to override"
    )


def diff_snapshot_tool(snapshot: Any) -> str | None:
    """Name the generator when `snapshot` is one of its diff snapshots.

    Both generators also write a diff snapshot (`--snapshot`), which is a
    different file from the SDR JSON (`--format json`) that sdr-visualizer
    reads. Only top-level keys are read. A file that carries the keys of a
    readable SDR JSON is never called a diff snapshot. Mirrors sdr-grader (#208).
    """
    if not isinstance(snapshot, dict):
        return None
    schema = snapshot.get("schema")
    if (
        isinstance(schema, str)
        and schema.startswith("aa-sdr-snapshot/")
        and "report_suite" not in snapshot
        and "reportSuite" not in snapshot
    ):
        return "aa_auto_sdr"
    metadata = snapshot.get("metadata")
    readable_cja = isinstance(metadata, dict) and any(
        k in metadata for k in ("Data View ID", "data_view_id", "dataViewId")
    )
    if "snapshot_version" in snapshot and "data_view_id" in snapshot and not readable_cja:
        return "cja_auto_sdr"
    return None
