"""Read an owner cell as one line of display text."""

from __future__ import annotations

import math
from typing import Any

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


def owner_text(value: Any) -> str | None:
    """Return the owner as text, or None when the cell names nobody.

    An export can hold the owner object of the Adobe API, e.g.,
    ``{"id": 1, "name": "A. Person"}``, instead of a name.
    """
    if isinstance(value, dict):
        return next(filter(None, (_scalar_text(value.get(key)) for key in _OWNER_FIELDS)), None)
    return _scalar_text(value)


def _scalar_text(value: Any) -> str | None:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return str(value) if value and isinstance(value, (str, int, float)) else None
