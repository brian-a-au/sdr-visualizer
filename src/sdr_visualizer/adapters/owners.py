"""Read an owner cell as one line of display text."""

from __future__ import annotations

import json
import math

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.structure_limits import (
    validate_decoded_structure,
    validate_unicode_scalars,
)
from sdr_visualizer.input.json_io import unique_object

# The order that cja_auto_sdr uses when it turns an owner object into a name.
_OWNER_FIELDS = (
    "name",
    "fullName",
    "full_name",
    "ownerFullName",
    "login",
    "email",
    "imsUserId",
    "id",
)

# Text that cja_auto_sdr reads as an empty field of an owner object.
_OWNER_EMPTY_FIELDS = frozenset({"", "<na>", "n/a", "nan", "none", "null"})


def owner_text(value: object) -> str | None:
    """Return the owner as text, or None when the cell names nobody.

    An export can hold the owner object of the Adobe API, e.g.,
    ``{"id": 1, "name": "A. Person"}``, instead of a name. Its first filled field
    names the owner.
    """
    if isinstance(value, dict):
        return next(filter(None, (_field_text(value.get(key)) for key in _OWNER_FIELDS)), None)
    return _scalar_text(value)


def cja_owner_text(value: object) -> str | None:
    """Return the owner of a CJA cell, which can hold the owner object as JSON text.

    cja_auto_sdr writes the object of a metric or dimension in that form unless it
    runs with --json-typed. Text that is not one readable object is shown as it is,
    because an owner is no reason to reject a snapshot.
    """
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            owner = json.loads(value, object_pairs_hook=unique_object)
            validate_decoded_structure(owner, label="owner")
            validate_unicode_scalars(owner, label="owner")
        except (ValueError, RecursionError, InvalidSnapshotError):
            return value
        return owner_text(owner)
    return owner_text(value)


def _field_text(value: object) -> str | None:
    text = (_scalar_text(value) or "").strip()
    return None if text.lower() in _OWNER_EMPTY_FIELDS else text


def _scalar_text(value: object) -> str | None:
    """Return text or a number as text, as `_present` in the adapters does."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return str(value) if value else None
