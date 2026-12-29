"""The parts that both HTML reports share: embedded JSON and Jinja templates."""

from __future__ import annotations

import json
from functools import cache
from typing import TYPE_CHECKING

from sdr_visualizer.core.structure_limits import validate_unicode_scalars

if TYPE_CHECKING:
    from jinja2 import Environment  # noqa: TID251


@cache
def template_environment() -> Environment:
    """Return the one environment of the report templates."""
    # Imported here so that --help, --version and option errors do not wait for it.
    from jinja2 import Environment, PackageLoader  # noqa: TID251

    return Environment(
        loader=PackageLoader("sdr_visualizer.render", "templates"),
        # autoescape=True covers all templates unconditionally, eliminating the
        # extension-matching gap that select_autoescape(["html"]) had with
        # "index.html.j2" (final extension ".j2", not ".html").
        autoescape=True,
    )


def embedded_json(payload: object, *, label: str) -> str:
    """Serialize ``payload``, or raise the error of :func:`validate_unicode_scalars`.

    ``json.dumps`` finds a circular reference, and encoding its text finds a
    surrogate. So a valid payload needs no walk in Python, and the walk runs only
    to name the error. An error of ``json.dumps`` alone, e.g., the ValueError for
    NaN, goes to the caller.
    """
    # allow_nan=False: Python's json module would happily emit bare NaN /
    # Infinity, which browser JSON.parse rejects — the report would render
    # dead while the build exits 0.
    try:
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        validate_unicode_scalars(payload, label=label)
        raise
    if not text.isascii():
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            validate_unicode_scalars(payload, label=label)
    return text


__all__ = ["embedded_json", "template_environment"]
