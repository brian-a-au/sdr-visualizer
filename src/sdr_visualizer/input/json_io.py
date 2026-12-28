"""Object construction for external JSON read as snapshots."""

from __future__ import annotations


class DuplicateJSONKeyError(ValueError):
    """A serialized object repeats a decoded member name."""


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate names without exposing input keys or values in errors."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateJSONKeyError("JSON contains duplicate object keys")
        result[key] = value
    return result
