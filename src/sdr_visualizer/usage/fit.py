"""Shorten long project lists and names, so that usage fits its limits."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.workspace_usage import (
    LIMITATIONS,
    MAX_INPUT_BYTES,
    MAX_PAYLOAD_BYTES,
    MAX_PROJECT_OCCURRENCES,
    bind_workspace_usage,
)
from sdr_visualizer.render.workspace_usage import usage_size

# Room for small differences between a new collection and its report, which is made
# later, such as the length of a time or of a count.
_SPARE_BYTES = 32_768
MAX_LIMITATIONS = LIMITATIONS["maxItems"]
# The lengths to try for long project names when one whole name for each component
# is already too much. The longest that fits is used.
SHORT_NAME_LENGTHS = (80, 40, 20)
# How many shorter versions to measure for each length of the names. The first one
# decides, unless the report data gets a field that _sizes() does not count.
MAX_TRIES = 12
NAMES_LIMITATION = "Long project names are cut to fit the size limit"


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))


_NUMBER = r"[1-9]\d{0,2}(?:,\d{3}){0,3}"
_SHORTENED = re.compile(
    rf"Only ({_NUMBER}) of ({_NUMBER}) matching projects are listed, "
    "because the collection reached its size limit"
)


def _original(record) -> tuple[int, list[str]]:
    """The full count of matches and the limitations, without an earlier shortening."""
    listed = len(record["projects"])
    total, kept = listed, []
    for text in record["limitations"]:
        note = _SHORTENED.fullmatch(text)
        # Supplied evidence can hold any text, so the note has to agree with the list.
        shown, count = (int(n.replace(",", "")) for n in note.groups()) if note else (0, 0)
        if shown == listed < count:
            total = max(total, count)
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
    # A project can have no name. The report then shows its ID.
    names = (project["name"] for record in evidence["results"] for project in record["projects"])
    if all(name is None or len(name) <= length for name in names):
        return None
    collection = evidence["collection"]
    limitations = list(dict.fromkeys([*collection["limitations"], NAMES_LIMITATION]))
    if len(limitations) > MAX_LIMITATIONS:
        return None

    def short(project):
        name = project["name"]
        if name is None or len(name) <= length:
            return project
        return {**project, "name": name[: length - 1] + "…"}

    return {
        **evidence,
        "collection": {**collection, "limitations": limitations},
        "results": [
            {**record, "projects": [short(project) for project in record["projects"]]}
            for record in evidence["results"]
        ],
    }


def _shorten(evidence, length):
    """Cut each project list to ``length``, and say so in its record."""
    results = []
    for record in evidence["results"]:
        if len(record["projects"]) > length:
            total, limitations = _original(record)
            record = {
                **record,
                "projects": record["projects"][:length],
                "limitations": [*limitations, _limitation(length, total)],
            }
        results.append(record)
    return {**evidence, "results": results}


def shorten_project_lists(
    evidence, implementation, *, generated_at, room: Mapping[str, int] | None = None, **context
):
    """Return ``(evidence, shortened)`` with every project list at one common length or below.

    The common length is the longest found that keeps the number of matches, the
    usage file, the usage data and each file in ``room`` within their limits. Each
    shortened record says how many matches it had, and ``shortened`` is the number
    of these records. When one project for each component is already too much, the
    project names are cut too, and the collection says so. The same evidence object
    is returned when it fits, or when nothing helps. The caller has to bind the
    result, as any evidence.

    ``room`` has the most bytes that the usage data may take in a finished ``html``
    or ``json`` report.
    """
    if not any(record["projects"] for record in evidence["results"]):
        return evidence, 0
    # The snapshot is the same for each version, and a large one is slow to check.
    without = {**evidence, "results": [{**r, "projects": []} for r in evidence["results"]]}
    bound = bind_workspace_usage(without, implementation, **context)
    limits = {
        "file": MAX_INPUT_BYTES,
        "data": MAX_PAYLOAD_BYTES - _SPARE_BYTES,
        **(room or {}),
    }

    def measure(candidate):
        """The report data and the size of each file. ``None`` when the data is too large."""
        try:
            data = bound.with_evidence(candidate).project(generated_at)
        except InvalidSnapshotError:
            return None
        return data, {
            kind: _size(candidate)
            if kind == "file"
            else (_size(data) if kind == "data" else usage_size(data, kind))
            for kind in limits
        }

    fitted = _fit_lists(evidence, limits, measure)
    for length in SHORT_NAME_LENGTHS:
        short = _with_short_names(evidence, length) if fitted is None else None
        if short is not None:
            fitted = _fit_lists(short, limits, measure)
    if fitted is None:
        return evidence, 0
    before = [len(record["projects"]) for record in evidence["results"]]
    after = [len(record["projects"]) for record in fitted["results"]]
    return fitted, sum(new < old for old, new in zip(before, after, strict=True))


def _list_size(kind, values, indent) -> int:
    """The bytes of a list in this kind of file, where its key has this indent."""
    if kind == "json":
        text = json.dumps(values, indent=2, allow_nan=False)
        return len(text) + indent * text.count("\n")
    return usage_size(values, "html") if kind == "html" else _size(values)


# The indents of a record in the evidence, and of its row for the catalog.
_RECORD_INDENT = 10
_ROW_INDENT = 8


def _note_size(kind, record, row, limitations) -> int:
    """How many bytes a record gets larger when it has these limitations."""
    old = record["limitations"]
    size = _list_size(kind, limitations, _RECORD_INDENT) - _list_size(kind, old, _RECORD_INDENT)
    if kind == "file":
        return size
    # The row has them alone, and after those of the whole collection.
    common = row["limitations"][: len(row["limitations"]) - len(old)]
    for before, after in (
        (row["component_limitations"], limitations),
        (row["limitations"], [*common, *limitations]),
    ):
        size += _list_size(kind, after, _ROW_INDENT) - _list_size(kind, before, _ROW_INDENT)
    return size + len("partial") - len(row["state"])


def _sizes(evidence, rows, first):
    """Return the size of each file for each common length of the lists.

    ``rows`` and ``first`` are the rows and the sizes of the report data with only the
    first project of each list. Lengths with too many matches are left out, and those
    that cut a list which cannot say so.
    """
    totals = dict(first)
    added: dict[str, dict[str, int]] = {}
    whole_at: dict[int, list[dict[str, int]]] = {}
    lists = []
    shortest = 1
    for index, record in enumerate(evidence["results"]):
        listed = len(record["projects"])
        if not listed:
            continue
        lists.append(record["projects"])
        notes = dict.fromkeys(first, 0)
        if listed > 1:
            total, limitations = _original(record)
            if len(limitations) >= MAX_LIMITATIONS:
                shortest = max(shortest, listed)
            limitations.append(_limitation(1, total))
            notes = {kind: _note_size(kind, record, rows[index], limitations) for kind in first}
            for kind in first:
                totals[kind] += notes[kind]
        whole_at.setdefault(listed, []).append(notes)
    sizes = {}
    matches = 0
    for length in range(1, max(whole_at) + 1):
        lists = [projects for projects in lists if len(projects) >= length]
        matches += len(lists)
        if matches > MAX_PROJECT_OCCURRENCES:
            break
        for projects in lists if length > 1 else ():
            project = projects[length - 1]
            item = added.get(project["id"])
            if item is None:
                item = added[project["id"]] = {
                    kind: _list_size(kind, [project, project], _RECORD_INDENT)
                    - _list_size(kind, [project], _RECORD_INDENT)
                    for kind in first
                }
            for kind in first:
                totals[kind] += item[kind]
        # A list of this length is whole now, so it needs no note.
        whole = whole_at.get(length, [])
        for notes in whole:
            for kind in first:
                totals[kind] -= notes[kind]
        cut = len(lists) - len(whole)
        # More digits: each note is in the evidence and twice in the row, and the row
        # has the number of projects.
        note_digits, count_digits = len(f"{length:,}") - 1, len(str(length)) - 1
        for kind in first:
            if kind != "file":
                totals[kind] += len(whole) * count_digits
        if length >= shortest:
            sizes[length] = {
                kind: totals[kind]
                + cut * (note_digits if kind == "file" else 3 * note_digits + count_digits)
                for kind in first
            }
    return sizes


def _fit_lists(evidence, limits, measure):
    """Shorten the lists to the longest length that fits. ``None`` when there is none."""
    # If this is over the limit of the usage data, then every other version is too. Only
    # supplied evidence that repeats the note of a shortened list could get smaller.
    start = measure(
        {**evidence, "results": [{**r, "projects": r["projects"][:1]} for r in evidence["results"]]}
    )
    if start is None:
        return None
    data, first = start
    rows = {row["result_index"]: row for row in data["display"] if "result_index" in row}
    longest = max(len(record["projects"]) for record in evidence["results"])
    fitting = [
        length
        for length, size in _sizes(evidence, rows, first).items()
        if all(size[kind] <= limits[kind] for kind in limits)
    ]
    # The sizes are exact, and the measurement makes sure of it.
    for length in sorted(fitting, reverse=True)[:MAX_TRIES]:
        candidate = evidence if length == longest else _shorten(evidence, length)
        measured = measure(candidate)
        if measured and all(measured[1][kind] <= limits[kind] for kind in limits):
            return candidate
    return None
