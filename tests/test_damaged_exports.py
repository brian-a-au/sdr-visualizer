"""A wrong value anywhere in an export is a report without it, or one clear error.

Each test puts one kind of wrong value at every path of the export contracts. The
fuzz tests try random places; this one leaves none out, so a new field is covered on
the day it is in the contract. The rules hold for every place:

- the adapter and the report data raise InvalidSnapshotError or nothing;
- the data is strict JSON and follows docs/payload-schema.json;
- no value shows as Python text, e.g., "None", "nan" or "{'id': 7}";
- an error names the place, and never the content of the snapshot.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from sdr_visualizer.adapters import aa, cja, cja_lineage
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.structure_limits import MAX_DEFINITION_NODES
from sdr_visualizer.render import lineage_renderer
from sdr_visualizer.render.renderer import build_payload_with_options as build_payload

TESTS = Path(__file__).parent
ADAPTERS = {"cja": cja, "aa": aa}
SCHEMA = Draft202012Validator(
    json.loads((TESTS.parent / "docs" / "payload-schema.json").read_text(encoding="utf-8"))
)
SECRET = "Confidential-Name"
WRONG_VALUES: dict[str, Any] = {
    "null": None,
    "true": True,
    "zero": 0,
    "number": 7,
    "huge-number": 10**400,
    "nan": math.nan,
    "infinity": math.inf,
    "empty-text": "",
    "text": SECRET,
    "empty-list": [],
    "list": [SECRET, None, 7, False, math.nan, {"name": None}, [SECRET]],
    "empty-object": {},
    "object": {SECRET: [SECRET], "func": [SECRET], "id": {}, "name": 7},
    "json-list": json.dumps([SECRET, None, 7, False, {"name": [SECRET]}]),
    "json-object": json.dumps({SECRET: None, "func": {"id": 1}}),
    "json-duplicate-key": f'[{{"id": "{SECRET}", "id": "b"}}]',
    "json-deep": "[" * 200_000,
    "json-huge-number": "[" + "9" * 5_000 + "]",
    "half-character": "a\ud800b",
    "json-half-character": '["a\\ud800b"]',
}
# These cells become text with str(), also when they hold a list, an object, True or NaN.
# The adapters of sdr-grader do the same, so both must change together
# (docs/ADAPTER_GUIDE.md, "Vendoring parity"). The list can only get shorter: a path that
# is fixed and still here fails the test, and so does a new one.
KNOWN_GAP_KINDS = {"true", "nan", "infinity", "list", "object"}
KNOWN_GAPS = {
    "cja": {
        *("metadata.Data View ID", "metadata.Data View Name", "metadata.Tool Version"),
        *(
            f"{section}[].{name}"
            for section in ("metrics", "dimensions")
            for name in ("id", "name", "dataType", "owner", "owner.name")
        ),
        "derived_fields.fields[].component_id",
        "derived_fields.fields[].component_name",
        "derived_fields.fields[].inferred_output_type",
        *(f"calculated_metrics.metrics[].{name}" for name in ("metric_id", "metric_name", "owner")),
        *(f"segments.segments[].{name}" for name in ("segment_id", "segment_name", "owner")),
    },
    "aa": {
        *("report_suite.rsid", "report_suite.name", "tool_version"),
        *(
            f"{section}[].{name}"
            for section in ("dimensions", "metrics")
            for name in ("id", "name", "type")
        ),
        *(
            f"{section}[].{name}"
            for section in ("segments", "calculated_metrics")
            for name in ("id", "name", "owner_id")
        ),
    },
}
NAN_GAPS = re.compile(r"(?<!owner_)(id|ID|[Vv]ersion)$")
# These are never valid text in a report, wherever they come from.
PYTHON_TEXT = ("None", "nan", "inf", "True", "False", "[]", "{}")
PYTHON_TEXT_FOUND = "Python text in the report"
PYTHON_PARTS = (f"'{SECRET}'", "{'", "['", "[None", "': ")


def _one_of_each(contract: Any) -> Any:
    """Keep the first record of each shape, so a run is short and misses no path."""
    seen: set[str] = set()

    def shape(node: Any) -> str:
        if isinstance(node, dict):
            return "{" + ",".join(f"{key}:{shape(value)}" for key, value in node.items()) + "}"
        if isinstance(node, list):
            return "[" + ",".join(dict.fromkeys(shape(value) for value in node)) + "]"
        if isinstance(node, str) and node[:1] in ("{", "["):
            return shape(json.loads(node))
        return type(node).__name__

    def keep(node: Any, path: str) -> Any:
        if isinstance(node, dict):
            return {key: keep(value, f"{path}.{key}") for key, value in node.items()}
        if not isinstance(node, list):
            return node
        kept = []
        for value in node:
            mark = f"{path} {shape(value)}"
            if mark not in seen or not isinstance(value, dict):
                seen.add(mark)
                kept.append(value)
        return kept

    return keep(contract, "")


def _places(node: Any, path: str = "") -> Iterator[tuple[str, Callable[[Any], None]]]:
    """Yield each path once, with a function that sets the value there."""
    for key, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
        step = f"{path}.{key}".lstrip(".") if isinstance(node, dict) else f"{path}[]"
        yield step, lambda new, node=node, key=key: node.__setitem__(key, new)
        if isinstance(value, str) and value[:1] in ("{", "["):
            opened = json.loads(value)
            for inner, put in _places(opened, step):
                yield inner, _through_text(node, key, opened, put)
        elif isinstance(value, (dict, list)):
            yield from _places(value, step)


def _through_text(
    node: Any, key: Any, opened: Any, put: Callable[[Any], None]
) -> Callable[[Any], None]:
    def change(new: Any) -> None:
        put(new)
        node[key] = json.dumps(opened)

    return change


def _texts(node: Any) -> Iterator[str]:
    """Yield every text of the data but the `summary` of a criterion.

    docs/EMBEDDED_DATA_FORMAT.md publishes that text with a value in quotes, and no view
    shows it.
    """
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            if key != "summary":
                yield from _texts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _texts(value)


def _problem(platform: str, snapshot: Any, before: set[str]) -> str | None:
    """Return what breaks a rule, or None."""
    try:
        payload = build_payload(ADAPTERS[platform].adapt(snapshot, source="damaged"))
        text = json.dumps(payload, allow_nan=False)
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
    except InvalidSnapshotError as error:
        return f"the error repeats the content: {error}" if SECRET in str(error) else None
    except ValueError as error:
        # The renderer turns this into InvalidSnapshotError, because a report with NaN
        # cannot start in a browser.
        return None if "JSON compliant" in str(error) else f"ValueError: {error}"
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    invalid = next(SCHEMA.iter_errors(json.loads(text)), None)
    if invalid is not None:
        return f"the data breaks the schema at {invalid.json_path}"
    for value in _texts(payload):
        if value not in before and (
            value in PYTHON_TEXT or any(part in value for part in PYTHON_PARTS)
        ):
            return f"{PYTHON_TEXT_FOUND}: {value[:80]}"
    return None


@pytest.mark.parametrize("kind", WRONG_VALUES)
@pytest.mark.parametrize("platform", ADAPTERS)
def test_a_wrong_value_at_any_path_is_handled(platform: str, kind: str) -> None:
    source = json.dumps(
        _one_of_each(
            json.loads(
                (TESTS / "contracts" / f"{platform}_export.json").read_text(encoding="utf-8")
            )
        )
    )
    before = set(_texts(build_payload(ADAPTERS[platform].adapt(json.loads(source)))))
    problems: dict[str, str] = {}
    paths = [path for path, _ in _places(json.loads(source))]
    seen: set[str] = set()
    for position, path in enumerate(paths):
        if path in seen:
            continue
        seen.add(path)
        snapshot = json.loads(source)
        for index, (_, put) in enumerate(_places(snapshot)):
            if index == position:
                put(WRONG_VALUES[kind])
                break
        problem = _problem(platform, snapshot, before)
        if problem:
            problems[path] = problem
    if kind in KNOWN_GAP_KINDS:
        gaps = {path for path, problem in problems.items() if problem.startswith(PYTHON_TEXT_FOUND)}
        problems = {path: problem for path, problem in problems.items() if path not in gaps}
        known = KNOWN_GAPS[platform]
        if kind in ("nan", "infinity"):
            # A spreadsheet writes NaN for an empty cell, and only these cells still show it.
            known = {path for path in known if NAN_GAPS.search(path)}
        assert gaps - known == set(), "Python text in the report"
        if kind == "true":
            assert KNOWN_GAPS[platform] - gaps == set(), "take the fixed paths out of KNOWN_GAPS"
    assert problems == {}


@pytest.mark.parametrize("platform", ADAPTERS)
def test_an_empty_value_of_the_wrong_type_is_as_wrong_as_a_filled_one(platform: str) -> None:
    """`{}` and "" for a list were once read as "no components", and `{"a": 1}` was not."""
    source = (TESTS / "contracts" / f"{platform}_export.json").read_text(encoding="utf-8")

    def accepted(section: str, value: Any) -> bool:
        snapshot = json.loads(source)
        snapshot[section] = value
        try:
            ADAPTERS[platform].adapt(snapshot)
        except InvalidSnapshotError:
            return False
        return True

    pairs = ((0, 7), ("", "text"), (False, True))
    unequal = [
        (section, empty)
        for section, value in json.loads(source).items()
        for empty, filled in (*pairs, *([({}, {"a": 1})] if isinstance(value, list) else []))
        if accepted(section, empty) != accepted(section, filled)
    ]
    assert unequal == []


LINEAGE = (TESTS / "fixtures" / "cja_lineage_enriched.json").read_text(encoding="utf-8")


def _lineage_places() -> list[str]:
    return [path for path, _ in _places(json.loads(LINEAGE))]


def _lineage_with(position: int, value: Any) -> str:
    snapshot = json.loads(LINEAGE)
    list(_places(snapshot))[position][1](value)
    return lineage_renderer.render(cja_lineage.adapt(snapshot, scope_label="Damaged"))


@pytest.mark.parametrize("kind", WRONG_VALUES)
def test_a_wrong_value_anywhere_in_a_discovery_is_handled(kind: str) -> None:
    problems = {}
    for position, path in enumerate(_lineage_places()):
        try:
            html = _lineage_with(position, WRONG_VALUES[kind])
        except InvalidSnapshotError as error:
            if SECRET in str(error):
                problems[path] = "the error repeats the content"
        else:
            if any(part in html for part in (f"'{SECRET}'", "{&#39;", "[&#39;", "[None")):
                problems[path] = PYTHON_TEXT_FOUND
    assert problems == {}


@pytest.mark.parametrize(
    "name", ["NA", "a\u202eb", "two\nlines", "\x1b[31mred", "a\x85b", " padded ", "N/A"]
)
def test_an_odd_name_does_not_cost_the_lineage_report(name: str) -> None:
    """Names come from people. One of them must not hide all the others."""
    for position, path in enumerate(_lineage_places()):
        if path in (
            "dataViews[].name",
            "dataViews[].connection.name",
            "dataViews[].datasets[].name",
        ):
            html = _lineage_with(position, name)
            if name == "NA":
                assert '"NA"' in html, f"{path}: a real name is read as a missing one"


def test_a_dataset_without_an_id_does_not_cost_the_lineage_report() -> None:
    for position, path in enumerate(_lineage_places()):
        if path == "dataViews[].datasets[].id":
            assert _lineage_with(position, "N/A")


@pytest.mark.parametrize("platform", ADAPTERS)
def test_every_decoded_cell_has_the_limits_of_a_snapshot(platform: str) -> None:
    """Text that is JSON passes the checks of the file as one short text, so it needs its own."""
    export = _one_of_each(
        json.loads((TESTS / "contracts" / f"{platform}_export.json").read_text(encoding="utf-8"))
    )

    def adapted(position: int, value: Any) -> str:
        snapshot = json.loads(json.dumps(export))
        list(_places(snapshot))[position][1](value)
        try:
            payload = build_payload(ADAPTERS[platform].adapt(snapshot))
        except InvalidSnapshotError:
            return "refused"
        except Exception as error:
            return f"raised {type(error).__name__}"
        del payload["meta"]["generated_at"]
        return json.dumps(payload)

    decoded = 0
    unchecked = []
    for position, (path, _) in enumerate(list(_places(json.loads(json.dumps(export))))):
        # An owner that is not one readable object is shown as text (`adapters/owners.py`).
        if path.endswith(".owner"):
            continue
        # A decoded cell gives the same report as the value itself, and other text does not.
        plain = adapted(position, "one two")
        if not any(
            plain != adapted(position, json.dumps(value)) == adapted(position, value)
            for value in (["one", "two"], {"func": "metric", "name": "metrics/orders"})
        ):
            continue
        decoded += 1
        for kind, text in (
            ("size", json.dumps(["x"] * (MAX_DEFINITION_NODES + 1))),
            ("size of an object", json.dumps({"a": ["x"] * (MAX_DEFINITION_NODES + 1)})),
            ("half character", '["a\\ud800b"]'),
            ("half character in an object", '{"a": "\\ud800"}'),
        ):
            if adapted(position, text) != "refused":
                unchecked.append(f"{path}: {kind}")
    assert decoded
    assert unchecked == []
