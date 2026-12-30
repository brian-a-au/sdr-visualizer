"""The report uses, or names as unused, every value that the exporters write.

`tests/contracts/` holds snapshots that cja_auto_sdr and aa_auto_sdr serialized
themselves (`scripts/refresh_export_contract.py`). Each test changes one value at a
time and looks at the report data. A value that changes nothing is a value that the
report drops, so it must be in a list below with the reason.

This class of bug came back most often: capture times, owners, tags, attribution
settings and formula functions were in the export for months and never in a report.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import fields, replace
from functools import cache, partial
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from sdr_visualizer.adapters import aa, cja
from sdr_visualizer.analysis.diff import diff_implementations
from sdr_visualizer.cli.main import main
from sdr_visualizer.core.exceptions import InvalidSnapshotError, UnknownPlatformError
from sdr_visualizer.core.visualizer import build_implementation
from sdr_visualizer.render.renderer import build_payload_with_options as build_payload

CONTRACTS = Path(__file__).parent / "contracts"
ADAPTERS = {"cja": cja, "aa": aa}
PLATFORMS = tuple(ADAPTERS)

# Each value that the report leaves out, with the reason. A name covers the values under
# it. Add a line only for a value that a reader of the report does not miss.
_TOTALS = "totals that the exporter counts from the rows of the same file"
_DERIVED = "derived by the exporter from the definition, which the report reads itself"
_GOVERNANCE = "approval, sharing and quality, which belong to sdr-grader"
_FORMAT = "number format in Workspace"
_NOTE = "says nothing about the implementation"
_DERIVED_FIELD = "the report links a derived field, and has no tree of its steps"
NOT_IN_REPORT = {
    "cja": {
        **dict.fromkeys(
            ("derived_fields.summary", "calculated_metrics.summary", "segments.summary"), _TOTALS
        ),
        "collected_components": "lists the kinds that the file has",
        "coverage": "used only when a fetch failed",
        **{
            f"{section}[].{name}": reason
            for section in ("metrics", "dimensions")
            for name, reason in {
                "title": "used only when the row has no name",
                "type": "used only when the row has no dataType",
                "owner.id": "used only when the owner has no name",
                "tags[].id": "used only when the tag has no name",
                "sourceFieldType": _DERIVED_FIELD,
                "fieldDefinition": _DERIVED_FIELD,
            }.items()
        },
        **{
            f"derived_fields.fields[].{name}": _DERIVED_FIELD
            for name in (
                *("complexity_score", "functions_used", "functions_used_internal", "branch_count"),
                *("nesting_depth", "operator_count", "schema_field_count", "schema_fields"),
                *("logic_summary", "definition_json"),
            )
        },
        **{
            f"{section}[].{name}": _GOVERNANCE
            for section in ("calculated_metrics.metrics", "segments.segments")
            for name in ("approved", "favorite", "shared_to_count")
        },
        **{
            f"{section}[].{name}": reason
            for section in ("calculated_metrics.metrics", "segments.segments")
            for name, reason in {
                "owner_id": "the row also has the name of the owner",
                "data_view_id": "the same as in metadata",
                "site_title": _NOTE,
                "functions_used": _DERIVED,
                "functions_used_internal": _DERIVED,
                "definition_json.version": _NOTE,
            }.items()
        },
        **{
            f"calculated_metrics.metrics[].{name}": reason
            for name, reason in {
                "nesting_depth": _DERIVED,
                "operator_count": _DERIVED,
                "conditional_count": _DERIVED,
                "polarity": _FORMAT,
                "metric_type": _FORMAT,
                "precision": _FORMAT,
                "definition_json.func": "always calc-metric",
                "definition_json.formula<calc-metric>.func": "always calc-metric",
                "definition_json.formula<metric>.allocation-model<allocation-lastTouch>"
                ".expiration<allocation-container>.func": _NOTE,
                "definition_json.formula<metric>.allocation-model<allocation-lastTouch>"
                ".lookbackExpiration<allocation-lookback>.func": _NOTE,
            }.items()
        },
        **{
            f"segments.segments[].{name}": _DERIVED
            for name in (
                *("complexity_score", "container_type", "predicate_count"),
                *("logic_operator_count", "container_count", "definition_summary"),
            )
        },
        "segments.segments[].definition_json.container<container>.pred<datetime-within>"
        ".interval-value<datetime-interval-ref>.func": _NOTE,
    },
    "aa": {
        **dict.fromkeys(("references", "coverage", "collected_components"), _DERIVED),
        "quality": _GOVERNANCE,
        **dict.fromkeys(
            ("report_suite.timezone", "report_suite.currency", "report_suite.parent_rsid"),
            "settings of the report suite, not of a component",
        ),
        **dict.fromkeys(
            (
                *("dimensions[].category", "dimensions[].parent", "dimensions[].pathable"),
                *("metrics[].category", "metrics[].precision", "metrics[].segmentable"),
                "metrics[].data_group",
            ),
            "a group or a format that the catalog has no column for",
        ),
        **{
            f"{section}[].{name}": reason
            for section in ("segments", "calculated_metrics")
            for name, reason in {
                "rsid": "the same as in report_suite",
                "metric_references": _DERIVED,
                "segment_references": _DERIVED,
            }.items()
        },
        "segments[].definition_summary": _DERIVED,
        "segments[].dimension_references": _DERIVED,
        "segments[].definition<segment>.version": _NOTE,
        "calculated_metrics[].formula_summary": _DERIVED,
        "calculated_metrics[].polarity": _FORMAT,
        "calculated_metrics[].precision": _FORMAT,
        "calculated_metrics[].type": _FORMAT,
        "calculated_metrics[].definition<calc-metric>.version": _NOTE,
        "calculated_metrics[].definition<calc-metric>.func": "always calc-metric",
    },
}
# Each value that the report shows and that Changes and Trend do not compare.
# The module text of analysis/diff.py and docs/EMBEDDED_DATA_FORMAT.md state these rules.
_CAPTURE = "says which snapshot this is"
_VOLATILE = "a time or a score that changes with every edit"
_DEFINITION = "a definition is compared by its references, its summary and its settings"
_MADE = "made from the definition, so for CJA it is compared only when that is not the same"
NOT_IN_CHANGES = {
    "cja": {
        "metadata": _CAPTURE,
        **{
            f"{section}[].{name}": _VOLATILE
            for section in (
                *("metrics", "dimensions"),
                *("calculated_metrics.metrics", "segments.segments"),
            )
            for name in ("created", "modified")
        },
        "calculated_metrics.metrics[].complexity_score": _VOLATILE,
        "calculated_metrics.metrics[].formula_summary": _MADE,
        "segments.segments[].nesting_depth": _MADE,
        "calculated_metrics.metrics[].definition_json": _DEFINITION,
        "segments.segments[].definition_json": _DEFINITION,
        "derived_fields.fields[].component_references": _DEFINITION,
        "derived_fields.fields[].component_type": "its Metric or Dimension row is compared",
    },
    "aa": {
        **dict.fromkeys(("report_suite", "captured_at", "tool_version"), _CAPTURE),
        "segments[].created": _VOLATILE,
        "segments[].modified": _VOLATILE,
        "segments[].definition": _DEFINITION,
    },
}
NOT_COMPARED = {
    **dict.fromkeys(("created_at", "modified_at", "complexity_score"), _VOLATILE),
    **dict.fromkeys(("definition", "formula"), _DEFINITION),
    **dict.fromkeys(("formula_text", "nesting_depth"), _MADE),
    "component_type": "the list that holds the component gives its type",
    "platform_specific": "the values that have no field of their own",
}
# Each field of the model that no export of the platform fills, with the reason.
_ELSEWHERE = "not part of an export: extra inputs, and a fetch that failed"
_NO_SUCH_VALUE = "the exporter does not write this value for this kind of component"
EMPTY_FIELDS: dict[str, dict[str, str]] = {
    "cja": {
        **dict.fromkeys(("supplementary_data", "not_fetched"), _ELSEWHERE),
        **dict.fromkeys(("metrics.polarity", "dimensions.polarity"), _NO_SUCH_VALUE),
        **dict.fromkeys(
            [
                f"derived_fields.{n}"
                for n in ("polarity", "created_at", "modified_at", "owner", "tags")
            ],
            "its Metric or Dimension row has these",
        ),
    },
    "aa": {
        **dict.fromkeys(("supplementary_data", "not_fetched"), _ELSEWHERE),
        "derived_fields": "Adobe Analytics has none",
        **{
            f"{kind}.{name}": _NO_SUCH_VALUE
            for kind in ("metrics", "dimensions")
            for name in ("polarity", "created_at", "modified_at", "owner")
        },
        "calculated_metrics.created_at": _NO_SUCH_VALUE,
        "calculated_metrics.modified_at": _NO_SUCH_VALUE,
    },
}


def _load(platform: str, variant: str = "export") -> dict[str, Any]:
    return json.loads((CONTRACTS / f"{platform}_{variant}.json").read_text(encoding="utf-8"))


def _changed(value: Any) -> Any:
    """Return another valid value of the same type."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value + 1
    if value is None:
        return "filled"
    # An exporter time stays a time.
    return value.replace("2026-11-", "2026-10-") if "2026-11-" in value else f"{value}-changed"


def _leaves(node: Any, path: str = "") -> Iterator[tuple[str, Callable[[bool], None]]]:
    """Yield the path of each value, with a function that changes it in place or back.

    A list index is left out of the path, and a node of a definition is named by its
    function. So one path stands for the same value in every record. Text that is JSON
    is opened, because the exporters write definitions and owners that way.
    """
    for key, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
        step = f"{path}.{key}".lstrip(".") if isinstance(node, dict) else f"{path}[]"
        if isinstance(value, str) and value[:1] in ("{", "["):
            opened = json.loads(value)
            for inner, change in _leaves(opened, step):
                yield inner, _rewrite(node, key, value, opened, change)
        elif isinstance(value, (dict, list)):
            func = value.get("func") if isinstance(value, dict) else None
            yield from _leaves(value, f"{step}<{func}>" if isinstance(func, str) else step)
        else:
            yield step, partial(_replace, node, key, value)


def _replace(node: Any, key: Any, value: Any, change: bool) -> None:
    node[key] = _changed(value) if change else value


def _rewrite(
    node: Any, key: Any, text: str, opened: Any, inner: Callable[[bool], None]
) -> Callable[[bool], None]:
    def apply(change: bool) -> None:
        inner(change)
        node[key] = json.dumps(opened) if change else text

    return apply


def _report(implementation: Any) -> str:
    payload = build_payload(implementation)
    payload["meta"].pop("generated_at", None)
    return json.dumps(payload, sort_keys=True, default=str)


def _is_listed(path: str, listed: dict[str, str]) -> bool:
    return any(
        path == name or path.startswith((f"{name}.", f"{name}[", f"{name}<")) for name in listed
    )


def _unused(platform: str, seen: Callable[[Any], str]) -> list[str]:
    """Return each path where no change of a value changes what ``seen`` returns."""
    adapter = ADAPTERS[platform]
    snapshot = _load(platform)
    before = seen(adapter.adapt(snapshot, source="contract"))
    used: dict[str, bool] = {}
    tries: Counter[str] = Counter()
    for path, apply in _leaves(snapshot):
        # The rows of a section share their code, so a few of them speak for the others.
        if used.get(path) or tries[path] == 4:
            continue
        tries[path] += 1
        apply(True)
        used[path] = seen(adapter.adapt(snapshot, source="contract")) != before
        apply(False)
    return [path for path, is_used in used.items() if not is_used]


def test_an_export_of_two_platforms_is_refused() -> None:
    """Reading one half of it would drop the other half without a word."""
    with pytest.raises((InvalidSnapshotError, UnknownPlatformError)):
        build_implementation({**_load("aa"), **_load("cja")}, source="mixed")


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_repeated_record_is_reported(platform: str, tmp_path: Path, capsys) -> None:
    """The trees of a report have one place for each ID, so one of the two is lost."""
    sections = {
        "cja": (("segments", "segments"), ("calculated_metrics", "metrics"), ("metrics",)),
        "aa": (("segments",), ("calculated_metrics",), ("dimensions",)),
    }
    for keys in sections[platform]:
        snapshot = records = _load(platform)
        for key in keys:
            records = records[key]
        records.append(dict(records[0]))
        path = tmp_path / "twice.json"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        assert main([str(path), "--output", str(tmp_path / "r.html")]) == 0
        repeated = next(v for k, v in records[0].items() if k in ("id", "metric_id", "segment_id"))
        assert repeated in capsys.readouterr().err, keys


@cache
def _not_in_report(platform: str) -> list[str]:
    return _unused(platform, _report)


def _nodes(tree: Any) -> Iterator[dict[str, Any]]:
    if isinstance(tree, dict):
        yield tree
    for value in (
        tree.values() if isinstance(tree, dict) else tree if isinstance(tree, list) else ()
    ):
        yield from _nodes(value)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_the_contract_is_from_the_newest_tested_exporter(platform: str) -> None:
    """A new version marker needs a new contract, and so a look at what changed in it."""
    adapter = ADAPTERS[platform]
    version = adapter.adapt(_load(platform)).adapter_version
    assert version == adapter.TESTED_THROUGH_GENERATOR_VERSION, (
        f"run scripts/refresh_export_contract.py {platform} with the exporter of the marker"
    )


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_exported_function_and_reference_is_understood(platform: str) -> None:
    payload = build_payload(ADAPTERS[platform].adapt(_load(platform)))
    trees = [payload["segment_trees"], payload["formula_trees"]]
    assert [node for node in _nodes(trees) if node.get("kind") == "unknown"] == []
    assert payload["graph"].get("unresolved", []) == []


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_component_in_a_tree_is_a_reference(platform: str) -> None:
    """The tree of a segment named another segment, and the graph had no line to it."""
    payload = build_payload(ADAPTERS[platform].adapt(_load(platform)))
    entries = [*payload["components"], *payload["segments"], *payload["calculated_metrics"]]
    # A formula names a calculated metric with or without the prefix.
    known = {entry["id"]: entry["id"] for entry in entries}
    known |= {f"metrics/{entry['id']}": entry["id"] for entry in payload["calculated_metrics"]}
    edges = {(edge["source"], edge["target"]) for edge in payload["graph"]["edges"]}
    lines = edges | {(target, source) for source, target in edges}
    missing = {
        f"{owner} names {text}"
        for trees in (payload["segment_trees"], payload["formula_trees"])
        for owner, tree in trees.items()
        for node in _nodes(tree)
        for text in node.values()
        if isinstance(text, str) and text in known and (owner, known[text]) not in lines
    }
    # The report uses the reference lists of cja_auto_sdr, and this form is not in them.
    listed = {"s_segment names s_streq"} if platform == "cja" else set()
    assert missing == listed


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_field_of_the_model_is_filled(platform: str) -> None:
    """An empty field is a column of the report that never shows anything.

    The value can still be somewhere else, e.g., in a formula, so the next test does not
    see that its own column is empty.
    """
    implementation = ADAPTERS[platform].adapt(_load(platform), source="contract")
    kinds = ("metrics", "dimensions", "derived_fields", "segments", "calculated_metrics")
    records = {
        "": [implementation],
        **{f"{kind}.": getattr(implementation, kind) for kind in kinds},
    }
    empty = [
        f"{prefix}{field.name}"
        for prefix, rows in records.items()
        for field in (fields(rows[0]) if rows else [])
        if all(getattr(row, field.name) in (None, "", [], {}, ()) for row in rows)
    ]
    listed = EMPTY_FIELDS[platform]
    assert [name for name in empty if name not in listed] == []
    assert [name for name in listed if name not in empty] == [], "these are no longer empty"


@pytest.mark.parametrize("kind", ["metrics", "segments", "calculated_metrics"])
def test_every_field_of_the_model_is_compared(kind: str) -> None:
    """A new field that Changes and Trend do not know is an edit that nobody sees."""
    old = cja.adapt(_load("cja"))
    row = next(row for row in getattr(old, kind) if kind == "metrics" or row.references)
    missed = []
    for field in fields(row):
        value = getattr(row, field.name)
        if isinstance(value, dict):
            changed: Any = {key: [*_items(item), "x"] for key, item in value.items()}
        else:
            changed = [*value, "x"] if isinstance(value, list) else _changed(value)
        new = replace(old, **{kind: [replace(row, **{field.name: changed})]})
        diff = diff_implementations(replace(old, **{kind: [row]}), new)
        if not (diff["added"] or diff["modified"]):
            missed.append(field.name)
    assert [name for name in missed if name not in NOT_COMPARED] == []


def _items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


OPERANDS = ("col", "col1", "col2", "then", "else")


def _operands(node: Any) -> Iterator[tuple[str, dict[str, Any], str]]:
    for key, value in list(node.items()) if isinstance(node, dict) else ():
        if key in OPERANDS:
            yield f"{node.get('func')}.{key}", node, key
        yield from _operands(value)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_zero_is_a_value_in_a_formula(platform: str) -> None:
    """`value or default` reads 0 and False as missing, and the formula loses an operand."""
    snapshot = _load(platform)
    lost = set()
    rows = snapshot["calculated_metrics"]
    rows = rows["metrics"] if platform == "cja" else rows
    column = "definition_json" if platform == "cja" else "definition"
    for row in rows:
        text = row[column]
        definition = json.loads(text) if isinstance(text, str) else text

        def tree() -> str:
            row[column] = json.dumps(definition) if isinstance(text, str) else definition  # noqa: B023
            return _report(ADAPTERS[platform].adapt(snapshot))

        for name, node, key in _operands(definition):
            operand = node.pop(key)
            missing = tree()
            for zero in (0, False):
                node[key] = zero
                if tree() == missing:
                    lost.add(f"{name} = {zero}")
            node[key] = operand
        row[column] = text
    assert lost == set()


def test_text_cells_and_native_cells_give_the_same_report() -> None:
    """The export has nested cells as text, and with --json-typed as lists and objects."""
    assert _report(cja.adapt(_load("cja", "typed"))) == _report(cja.adapt(_load("cja")))


def test_a_failed_fetch_is_neither_an_error_nor_an_empty_result() -> None:
    """The exporter then writes one row with a status in place of the records."""
    payload = build_payload(cja.adapt(_load("cja", "failed")))
    kinds = ["derived_fields", "calculated_metrics", "segments"]
    assert payload["meta"]["not_fetched"] == kinds
    assert payload["segments"] == payload["calculated_metrics"] == []


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_exported_value_reaches_the_report(platform: str) -> None:
    listed = NOT_IN_REPORT[platform]
    dropped = [path for path in _not_in_report(platform) if not _is_listed(path, listed)]
    assert dropped == [], "the report drops these exported values"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_change_of_a_shown_value_is_in_changes(platform: str) -> None:
    baseline = ADAPTERS[platform].adapt(_load(platform))

    def changes(implementation: Any) -> str:
        return json.dumps(diff_implementations(baseline, implementation), sort_keys=True)

    listed = NOT_IN_REPORT[platform] | NOT_IN_CHANGES[platform]
    missed = [path for path in _unused(platform, changes) if not _is_listed(path, listed)]
    assert missed == [], "Changes and Trend do not report an edit of these values"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_new_exporter_version_alone_is_not_a_change(platform: str) -> None:
    """Both files have the same made-up components, so nobody changed anything."""
    adapter = ADAPTERS[platform]
    old, new = (adapter.adapt(_load(platform, variant)) for variant in ("previous", "export"))
    assert old.adapter_version != new.adapter_version
    changes = diff_implementations(old, new)
    # A new version can know more functions, and each one is a row of the contract.
    assert (changes["removed"], changes["modified"]) == ([], [])


@pytest.mark.parametrize("platform", PLATFORMS)
def test_an_inventory_in_one_export_only_is_not_a_change(platform: str) -> None:
    """The exporter writes a derived field twice: as a row, and in an optional inventory."""
    full = _load(platform)
    new = ADAPTERS[platform].adapt(_load(platform))
    changes = {}
    for section in full:
        export = _load(platform)
        del export[section]
        try:
            old = ADAPTERS[platform].adapt(export)
        except InvalidSnapshotError:
            continue
        for before, after in ((old, new), (new, old)):
            diff = diff_implementations(before, after)
            names = [
                entry["id"] for part in ("added", "removed", "modified") for entry in diff[part]
            ]
            if len(names) != len(set(names)):
                changes[section] = names
    assert changes == {}


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_listed_exception_is_still_needed(platform: str) -> None:
    """A stale line would hide the next value that is dropped under the same name."""
    listed = NOT_IN_REPORT[platform]
    unused = _not_in_report(platform)
    stale = [name for name in listed if not any(_is_listed(path, {name: ""}) for path in unused)]
    assert stale == []


@pytest.mark.parametrize("empty", [None, "", " ", "N/A", "nan", "null", "None"])
def test_an_empty_field_of_an_owner_is_a_missing_one(empty: str | None) -> None:
    """The owner has several fields that can name it, and an empty one hid the next one."""
    snapshot = _load("cja", "typed")
    owner = next(row["owner"] for row in snapshot["metrics"] if isinstance(row["owner"], dict))
    owner |= {"id": "id-1", "login": "login-1"}
    for field in list(owner):
        value = owner.pop(field)
        missing = _report(cja.adapt(snapshot))
        assert _report(cja.adapt(snapshot | {})) == missing
        # The first place is the place that wins, so put the empty field there.
        rest = dict(owner)
        owner.clear()
        owner.update({field: empty, **rest})
        assert _report(cja.adapt(snapshot)) == missing, field
        owner[field] = value


@pytest.mark.parametrize("name", ["aa_export", "cja_export", "cja_typed"])
def test_no_python_text_is_in_the_report(name: str) -> None:
    """str() of a list, an object or None looks like text to every other check."""
    platform = name.partition("_")[0]
    export = json.loads((CONTRACTS / f"{name}.json").read_text(encoding="utf-8"))
    if platform == "aa":
        # Older exports write the operands as `args`, with text and other formulas in it.
        row = export["calculated_metrics"][0]
        inner = {"func": "divide", "args": ["metrics/orders", {"func": "abs", "args": [2]}]}
        old = {"func": "add", "args": [inner, 1]}
        export["calculated_metrics"].append({**row, "id": "cm_old", "definition": {"formula": old}})
    payload = build_payload(ADAPTERS[platform].adapt(export))

    def texts(node: Any) -> Iterator[str]:
        if isinstance(node, str):
            yield node
        elif isinstance(node, list):
            for value in node:
                yield from texts(value)
        elif isinstance(node, dict):
            # No view shows a `summary`, and its published form has a value in quotes.
            for key, value in node.items():
                if key != "summary":
                    yield from texts(value)

    assert [
        text
        for text in texts(payload)
        if text in ("None", "nan", "True", "False", "")
        or any(p in text for p in ("{'", "['", "[None"))
    ] == []


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_field_of_the_model_fits_the_schema(platform: str) -> None:
    """No export fills every field, so fill the others here."""
    schema = json.loads((CONTRACTS.parents[1] / "docs" / "payload-schema.json").read_text("utf-8"))
    implementation = ADAPTERS[platform].adapt(_load(platform))
    for kind in ("metrics", "dimensions", "segments", "calculated_metrics", "derived_fields"):
        for row in getattr(implementation, kind)[:1]:
            for field in fields(row):
                if getattr(row, field.name) is None:
                    value = "positive" if field.name == "polarity" else "filled"
                    setattr(row, field.name, value)
    payload = json.loads(json.dumps(build_payload(implementation)))
    assert [e.message for e in Draft202012Validator(schema).iter_errors(payload)] == []


def test_the_nesting_depth_of_aa_counts_containers() -> None:
    """cja_auto_sdr writes the depth of a segment, and this project counts it for AA."""

    def depth(node: Any) -> int:
        children = node.values() if isinstance(node, dict) else node
        inside = max((depth(c) for c in children if isinstance(c, (dict, list))), default=0)
        return inside + (isinstance(node, dict) and node.get("func") == "container")

    segments = aa.adapt(_load("aa")).segments
    assert {row.id: row.nesting_depth for row in segments} == {
        row.id: depth(row.definition) for row in segments
    }
