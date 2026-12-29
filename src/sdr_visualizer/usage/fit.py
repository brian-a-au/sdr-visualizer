"""Shorten long project lists and names, so that usage fits its limits."""

from __future__ import annotations

import json
import re
from itertools import accumulate

from sdr_visualizer.core.workspace_usage import (
    LIMITATIONS,
    MAX_INPUT_BYTES,
    MAX_PAYLOAD_BYTES,
    MAX_PROJECT_OCCURRENCES,
    bind_workspace_usage,
)

# Room for small differences between the measured report data and the final one,
# such as the length of a time or of a count.
_SPARE_BYTES = 32_768
MAX_LIMITATIONS = LIMITATIONS["maxItems"]
# The lengths to try for long project names when one whole name for each component
# is already too much. The longest that fits is used.
SHORT_NAME_LENGTHS = (80, 40, 20)
NAMES_LIMITATION = "Long project names are cut to fit the size limit"


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))


_SHORTENED = re.compile(r"Only [\d,]+ of ([\d,]+) matching projects are listed, ")


def _original(record) -> tuple[int, list[str]]:
    """The full count of matches and the limitations, without an earlier shortening."""
    total, kept = len(record["projects"]), []
    for text in record["limitations"]:
        note = _SHORTENED.match(text)
        if note:
            total = int(note[1].replace(",", ""))
        else:
            kept.append(text)
    return total, kept


def _limitation(shown: int, total: int) -> str:
    return (
        f"Only {shown:,} of {total:,} matching projects are listed, "
        "because the collection reached its size limit"
    )


def _with_short_names(evidence, length):
    """Cut project names to ``length``, and say so. ``None`` when that is not possible."""
    names = (project["name"] for record in evidence["results"] for project in record["projects"])
    if all(len(name) <= length for name in names):
        return None
    collection = evidence["collection"]
    limitations = list(dict.fromkeys([*collection["limitations"], NAMES_LIMITATION]))
    if len(limitations) > MAX_LIMITATIONS:
        return None

    def short(project):
        name = project["name"]
        return project if len(name) <= length else {**project, "name": name[: length - 1] + "…"}

    return {
        **evidence,
        "collection": {**collection, "limitations": limitations},
        "results": [
            {**record, "projects": [short(project) for project in record["projects"]]}
            for record in evidence["results"]
        ],
    }


def shorten_project_lists(evidence, implementation, *, generated_at, excess=0, **context):
    """Return ``(evidence, shortened)`` with every project list at one common length or below.

    The common length is the longest that keeps the number of matches, the usage
    file and the usage data in the report within their limits. Each shortened
    record says how many matches it had, and ``shortened`` is the number of these
    records. When one project for each component is already too much, the project
    names are cut too, and the collection says so. The same evidence object is
    returned when it fits, or when nothing helps.

    ``excess`` is the number of bytes that a finished report with this evidence
    was over its own limit.
    """
    if not any(record["projects"] for record in evidence["results"]):
        return evidence, 0
    largest = MAX_PAYLOAD_BYTES
    if excess:
        current = bind_workspace_usage(evidence, implementation, **context)
        largest = _size(current.project(generated_at)) - excess
    fitted = _fit_lists(evidence, implementation, generated_at, largest, context)
    for length in SHORT_NAME_LENGTHS:
        short = _with_short_names(evidence, length) if fitted is None else None
        if short is not None:
            fitted = _fit_lists(short, implementation, generated_at, largest, context)
    return fitted or (evidence, 0)


def _fit_lists(evidence, implementation, generated_at, largest, context):
    """Shorten the lists for ``largest`` bytes of report data. ``None`` when no length fits."""
    results = evidence["results"]
    longest = max(len(record["projects"]) for record in results)
    empty = {**evidence, "results": [{**record, "projects": []} for record in results]}
    bound = bind_workspace_usage(empty, implementation, **context)
    file_room = MAX_INPUT_BYTES - _size(empty) - _SPARE_BYTES
    report_room = largest - _size(bound.project(generated_at)) - _SPARE_BYTES
    # Bytes of the first 0, 1, 2, ... projects of each record, separators included.
    sizes = [
        list(accumulate((_size(p) + 2 for p in record["projects"]), initial=0))
        for record in results
    ]

    originals = [_original(record) for record in results]

    def fits(length):
        matches = listed = notes = 0
        for size, (total, limitations) in zip(sizes, originals, strict=True):
            shown = min(len(size) - 1, length)
            if shown < total and len(limitations) >= MAX_LIMITATIONS:
                # No room to say that the list is shortened.
                return False
            matches += shown
            listed += size[shown]
            if shown < total:
                notes += _size(_limitation(shown, total)) + 2
        # The report repeats a limitation twice, next to the evidence.
        return (
            matches <= MAX_PROJECT_OCCURRENCES
            and listed + notes <= file_room
            and listed + 3 * notes <= report_room
        )

    if fits(longest):
        return evidence, 0
    low, high = 0, longest
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if fits(middle) else (low, middle)
    if not low:
        return None
    shortened = 0
    fitted = []
    for record, (total, limitations) in zip(results, originals, strict=True):
        shown = min(len(record["projects"]), low)
        if total > shown:
            shortened += 1
            record = {
                **record,
                "projects": record["projects"][:shown],
                "limitations": [*limitations, _limitation(shown, total)],
            }
        fitted.append(record)
    return {**evidence, "results": fitted}, shortened
