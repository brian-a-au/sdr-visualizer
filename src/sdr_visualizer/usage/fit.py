"""Shorten long project lists, so that a finished collection fits its limits."""

from __future__ import annotations

import json
from itertools import accumulate

from sdr_visualizer.core.workspace_usage import (
    MAX_INPUT_BYTES,
    MAX_PAYLOAD_BYTES,
    MAX_PROJECT_OCCURRENCES,
    bind_workspace_usage,
)

# Room for small differences between the measured report data and the final one,
# such as the length of a time or of a count.
_SPARE_BYTES = 32_768


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _limitation(shown: int, total: int) -> str:
    return (
        f"Only {shown:,} of {total:,} matching projects are listed, "
        "because the collection reached its size limit"
    )


def shorten_project_lists(evidence, implementation, *, generated_at, **context):
    """Return ``(evidence, shortened)`` with every project list at one common length or below.

    The common length is the longest that keeps the number of matches, the usage
    file and the usage data in the report within their limits. Each shortened
    record says how many matches it had. The evidence is returned unchanged when
    it fits, or when no length helps.
    """
    results = evidence["results"]
    longest = max((len(record["projects"]) for record in results), default=0)
    if not longest:
        return evidence, 0
    empty = {**evidence, "results": [{**record, "projects": []} for record in results]}
    bound = bind_workspace_usage(empty, implementation, **context)
    file_room = MAX_INPUT_BYTES - _size(empty) - _SPARE_BYTES
    report_room = MAX_PAYLOAD_BYTES - _size(bound.project(generated_at)) - _SPARE_BYTES
    # Bytes of the first 0, 1, 2, ... projects of each record, separators included.
    sizes = [
        list(accumulate((_size(p) + 2 for p in record["projects"]), initial=0))
        for record in results
    ]

    def fits(length):
        matches = listed = notes = 0
        for size in sizes:
            total = len(size) - 1
            shown = min(total, length)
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
        return evidence, 0
    shortened = 0
    fitted = []
    for record in results:
        total = len(record["projects"])
        if total > low:
            shortened += 1
            record = {
                **record,
                "projects": record["projects"][:low],
                "limitations": [*record["limitations"], _limitation(low, total)],
            }
        fitted.append(record)
    return {**evidence, "results": fitted}, shortened
