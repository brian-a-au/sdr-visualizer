"""Compare the adapters of sdr-visualizer and sdr-grader at two exact commits.

Both adapters read the same snapshots: damaged copies of the made-up cases in
`tests/parity_cases/` and, with `--private`, real snapshots from a folder. For
real snapshots it prints totals only, never a name, an ID or a path.

A difference is known only when a cause in KNOWN_CAUSES explains it: the script
removes that cause from the snapshot, and then both tools must agree. A second,
new difference in the same snapshot still shows, unless it is in the part that the
cause takes out. The fixed answers of the cases cover those parts.

Exit codes: 0, no new difference; 1, a new difference, a crash of an adapter or
two different case files; 2, the comparison could not run.

    uv run python scripts/check_adapter_parity.py \\
      --visualizer-sha <sha> --grader-root ../sdr-grader --grader-sha <sha>
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import io
import json
import math
import random
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

from check_color_pack_parity import ContractCheckError, _validate_checkout_and_sha

REPO_ROOT = Path(__file__).resolve().parent.parent
CASE_FILES = ("tests/parity_cases/adapter-cases.json", "tests/parity_cases/loader.py")
OBSERVER = "tests/parity_observer.py"
PARTS = ("accepted", "links", "fields")
EXAMPLES = 5

Snapshot = dict[str, Any]
Observe = Callable[[Snapshot, str], dict[str, Any]]


# ---------------------------------------------------------------------------
# Known causes
# ---------------------------------------------------------------------------

_AA_SECTIONS = ("metrics", "dimensions", "segments", "calculated_metrics")
_CJA_SECTIONS = {
    "metrics": None,
    "dimensions": None,
    "derived_fields": "fields",
    "segments": "segments",
    "calculated_metrics": "metrics",
}
_CJA_LISTS = {
    "segments": {
        "dimension_references": "dimension",
        "metric_references": "metric",
        "other_segment_references": "segment",
    },
    "calculated_metrics": {
        "metric_references": "metric",
        "segment_references": "segment",
        "dimension_references": "dimension",
    },
}
_NODE_KINDS = {
    "metric": "metric",
    "event": "metric",
    "attr": "dimension",
    "segment": "segment",
    "segment-ref": "segment",
}
_OWNER_PLACEHOLDERS = {"", "-", "unknown", "unknown user", "n/a", "none", "null"}


def _records(snapshot: Snapshot, section: str) -> list[Snapshot]:
    """Return the records of a section that are objects, for either platform."""
    value = snapshot.get(section)
    if isinstance(value, dict):
        value = value.get(_CJA_SECTIONS[section])
    return [record for record in value if isinstance(record, dict)] if _is_list(value) else []


def _is_list(value: Any) -> bool:
    return isinstance(value, list)


def _nodes(value: Any, skip: tuple[str, ...] = ()) -> Iterator[Snapshot]:
    if isinstance(value, dict):
        yield value
        for key, child in value.items():
            if key not in skip:
                yield from _nodes(child, skip)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child, skip)


def _record_id(record: Snapshot, *keys: str) -> str:
    return str(next((record[key] for key in keys if record.get(key)), ""))


def _inventory(snapshot: Snapshot) -> dict[str, set[str]]:
    """Map each ID in the snapshot to the kinds of reference that can name it."""
    kinds: dict[str, set[str]] = defaultdict(set)
    for section, own in (
        ("metrics", ("metric",)),
        ("dimensions", ("dimension",)),
        ("derived_fields", ("metric", "dimension")),
        ("segments", ("segment",)),
        ("calculated_metrics", ("metric",)),
    ):
        for record in _records(snapshot, section):
            keys = ("segment_id", "metric_id", "component_id") if "metadata" in snapshot else ()
            record_id = _record_id(record, *keys, "id")
            for key in {record_id, _record_id(record, "id"), _swap_namespace(record_id)}:
                kinds[key].update(own)
    return kinds


def _swap_namespace(component_id: str) -> str:
    """CJA uses `dimensions/x` and `variables/x` for one dimension."""
    namespace, _, name = component_id.partition("/")
    other = {"dimensions": "variables", "variables": "dimensions"}.get(namespace)
    return f"{other}/{name}" if other else component_id


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _is_whole_number(value: Any) -> bool:
    try:
        return isinstance(value, str) and _finite(int(value))
    except ValueError:
        return False


def _numbers(snapshot: Snapshot) -> None:
    for section in ("segments", "calculated_metrics"):
        for record in _records(snapshot, section):
            for key in ("complexity_score", "nesting_depth"):
                if key in record and not (_finite(record[key]) or _is_whole_number(record[key])):
                    record[key] = 0


def _aa_required_lists(snapshot: Snapshot) -> None:
    for key in ("metrics", "dimensions"):
        if snapshot.get(key) is None:
            snapshot[key] = []


def _aa_attribution(snapshot: Snapshot) -> None:
    for record in _records(snapshot, "calculated_metrics"):
        for key in ("attribution", "attribution_model", "allocation"):
            if not isinstance(record.get(key), str):
                record.pop(key, None)


def _repeated_segments(snapshot: Snapshot) -> None:
    seen: set[str] = set()
    for record in _records(snapshot, "segments"):
        key = "segment_id" if "metadata" in snapshot and record.get("segment_id") else "id"
        while str(record.get(key)) in seen:
            record[key] = f"{record[key]}-again"
        seen.add(str(record.get(key)))


def _is_other_kind(ref: Any, kind: str, kinds: dict[str, set[str]]) -> bool:
    known = kinds.get(ref) if isinstance(ref, str) else None
    return bool(known) and kind not in known


def _is_wrong_argument(arg: Any, kinds: dict[str, set[str]]) -> bool:
    prefix = arg.partition("/")[0] if isinstance(arg, str) else ""
    kind = {"variables": "dimension", "segments": "segment"}.get(prefix, "metric")
    return _is_other_kind(arg, kind, kinds)


def _aa_wrong_kind(snapshot: Snapshot) -> None:
    kinds = _inventory(snapshot)
    for section in ("segments", "calculated_metrics"):
        for record in _records(snapshot, section):
            for node in _nodes(record.get("definition")):
                kind = _NODE_KINDS.get(_text(node.get("func")))
                for key in ("name", "id", "segment_id"):
                    if kind and _is_other_kind(node.get(key), kind, kinds):
                        del node[key]
                if isinstance(node.get("args"), list):
                    node["args"] = [
                        arg for arg in node["args"] if not _is_wrong_argument(arg, kinds)
                    ]


def _aa_other_spelling(snapshot: Snapshot) -> None:
    """Drop `metrics/x` for the calculated metric `x`, or the reverse, when two kinds have it.

    A link of the visualizer names only an ID, so a second spelling must not lead there.
    """
    kinds = _inventory(snapshot)

    def is_shared(ref: Any) -> bool:
        if not isinstance(ref, str) or ref in kinds:
            return False
        other = ref.removeprefix("metrics/") if ref.startswith("metrics/") else f"metrics/{ref}"
        return len(kinds.get(other, ())) > 1

    for section in ("segments", "calculated_metrics"):
        for record in _records(snapshot, section):
            for node in _nodes(record.get("definition")):
                if is_shared(node.get("name")):
                    del node["name"]
                if isinstance(node.get("args"), list):
                    node["args"] = [arg for arg in node["args"] if not is_shared(arg)]


def _aa_segment_node(snapshot: Snapshot) -> None:
    for section in ("segments", "calculated_metrics"):
        for record in _records(snapshot, section):
            for node in _nodes(record.get("definition")):
                if node.get("func") == "segment":
                    for key in ("name", "segment_id", "id"):
                        if key == "name" or not _text(node.get(key)):
                            node.pop(key, None)


def _aa_args(snapshot: Snapshot) -> None:
    for section in ("segments", "calculated_metrics"):
        for record in _records(snapshot, section):
            for node in _nodes(record.get("definition")):
                args = node.get("args")
                if not isinstance(args, list):
                    node.pop("args", None)
                elif section == "segments":
                    node["args"] = [arg for arg in args if not isinstance(arg, str)]


def _aa_container_context(snapshot: Snapshot) -> None:
    for record in _records(snapshot, "segments"):
        for node in _nodes(record.get("definition")):
            if node.get("func") == "container" and not _text(node.get("context")):
                del node["func"]


def _aa_owner(snapshot: Snapshot) -> None:
    for section in _AA_SECTIONS:
        for record in _records(snapshot, section):
            if not isinstance(record.get("owner_id"), (str, int)):
                record.pop("owner_id", None)


def _owner_name(value: Any) -> str | None:
    text = _text(value)
    return None if text.lower() in _OWNER_PLACEHOLDERS else text


def _cja_owner(snapshot: Snapshot) -> None:
    for section in _CJA_SECTIONS:
        for record in _records(snapshot, section):
            owner = record.get("owner")
            fields = _decoded(owner, dict)
            if fields is None:
                record["owner"] = _owner_name(owner)
                continue
            # Both tools skip an empty field, e.g., "N/A", so only these differ.
            fields = {
                key: value
                for key, value in fields.items()
                if not isinstance(value, bool)
                and _text(value).lower() not in ("-", "unknown", "unknown user")
            }
            # JSON text stays text, so a tool that cannot read it still differs.
            record["owner"] = json.dumps(fields) if isinstance(owner, str) else fields


def _cja_joined_rows(snapshot: Snapshot) -> None:
    """Give a derived field what only its second row has, as the grader does."""
    rows: dict[str, Snapshot] = {}
    for section in ("metrics", "dimensions"):
        for row in _records(snapshot, section):
            rows.setdefault(_record_id(row, "id", "component_id", "metric_id"), row)
    for record in _records(snapshot, "derived_fields"):
        row = rows.get(_record_id(record, "component_id", "id"), {})
        if not _has_tags(record.get("tags")):
            record["tags"] = row.get("tags")
        if not _names_an_owner(record.get("owner")):
            record["owner"] = row.get("owner")
        for key in ("created", "modified"):
            if not _date(record, key):
                record[key] = _date(row, key)


def _has_tags(value: Any) -> bool:
    return any(_text(tag) or isinstance(tag, dict) for tag in _decoded(value, list) or [])


def _names_an_owner(value: Any) -> bool:
    owner = _decoded(value, dict)
    return bool(_owner_name(value)) if owner is None else bool(owner)


def _date(record: Snapshot, key: str) -> str | None:
    value = record.get(key) or record.get(f"{key}_at")
    return value if isinstance(value, str) and value else None


def _cja_nesting_depth(snapshot: Snapshot) -> None:
    """Write the depth that the grader counts, and leave the definition as it is."""

    def depth(node: Any) -> int:
        children = node.values() if isinstance(node, dict) else node
        inner = max(map(depth, children), default=0) if isinstance(node, (dict, list)) else 0
        context = node.get("context") if isinstance(node, dict) else None
        is_container = (
            bool(context) and isinstance(context, str) and node.get("func") == "container"
        )
        return inner + is_container

    for record in _records(snapshot, "segments"):
        definition = _decoded(record.get("definition_json"), dict)
        if definition:
            record["nesting_depth"] = depth(definition)


def _cja_sources(snapshot: Snapshot) -> None:
    """Keep the references that both the lists and the definition give.

    A full ID in a list needs no definition: both tools read it. The form of a
    list, e.g., JSON text, stays, so a tool that cannot read it still differs.
    """
    inventory = _inventory(snapshot)
    for section, record in _cja_consumers(snapshot):
        # Take out unreadable places first, as they can hold a name that is listed.
        _keep_references(record, section, lambda *_: True, lambda *_: True)
        named, listed = _cja_named(record, section), _cja_listed(record, section)

        def in_lists(kind: str, ref: str, listed: Any = listed) -> bool:
            return bool({ref, _swap_namespace(ref), _short(ref)} & listed[kind])

        def in_both(kind: str, ref: str, section: str = section, named: Any = named) -> bool:
            if ref in named[kind] or ref in {_short(one) for one in named[kind]}:
                return True
            # The grader reads only full IDs of this one list, and it takes "-" as empty.
            unread = (section, kind) == ("calculated_metrics", "dimension") and (
                not ref.startswith(("variables/", "dimensions/"))
            )
            return ref != "-" and not unread and inventory.get(ref) is not None

        _keep_references(record, section, in_lists, in_both)


def _cja_short_name(snapshot: Snapshot) -> None:
    """Drop each short name that does not lead to one ID of one kind."""
    fits: dict[str, set[str]] = defaultdict(set)
    kinds: dict[str, set[str]] = defaultdict(set)
    for section in _CJA_SECTIONS:
        for record in _records(snapshot, section):
            component_id = _record_id(record, "segment_id", "metric_id", "component_id", "id")
            for name in (component_id, _short(component_id)):
                fits[name].add(component_id)
            kind = {
                "calculated_metrics": "metrics",
                "derived_fields": f"{_text(record.get('component_type')).lower()}s",
            }.get(section, section)
            if kind != "s":
                kinds[component_id].add(kind)

    def other_spelling(ref: str) -> bool:
        """`dimensions/x` for `variables/x`, or the reverse, when two kinds have that ID."""
        is_dimension = "dimensions" in kinds.get(ref, ())
        return not is_dimension and len(kinds.get(_swap_namespace(ref), ())) > 1

    for section, record in _cja_consumers(snapshot):
        listed = _cja_listed(record, section)
        unclear = set()
        for ref in set().union(*_cja_named(record, section).values()):
            found = fits[_short(ref)]
            if found - {ref, _swap_namespace(ref)} or any(len(kinds[one]) > 1 for one in found):
                unclear.add(_short(ref))

        def keep_named(kind: str, ref: str, unclear: Any = unclear, listed: Any = listed) -> bool:
            in_full = "/" in ref and {ref, _swap_namespace(ref)} & listed[kind]
            return _short(ref) not in unclear or (bool(in_full) and not other_spelling(ref))

        def keep_listed(kind: str, ref: str, unclear: Any = unclear) -> bool:
            return ref not in unclear and not other_spelling(ref)

        _keep_references(record, section, keep_named, keep_listed)


def _cja_untyped_derived_fields(snapshot: Snapshot) -> None:
    for record in _records(snapshot, "derived_fields"):
        if _text(record.get("component_type")).lower() not in ("metric", "dimension"):
            metric = _record_id(record, "component_id", "id").startswith("metrics/")
            record["component_type"] = "Metric" if metric else "Dimension"


def _cja_wrong_kind(snapshot: Snapshot) -> None:
    kinds = _inventory(snapshot)

    def keep(kind: str, ref: str) -> bool:
        return not _is_other_kind(ref, kind, kinds)

    for section, record in _cja_consumers(snapshot):
        _keep_references(record, section, keep, keep)


def _cja_consumers(snapshot: Snapshot) -> Iterator[tuple[str, Snapshot]]:
    for section in _CJA_LISTS:
        for record in _records(snapshot, section):
            yield section, record


def _decoded(value: Any, wanted: type) -> Any:
    """Return a list or an object that an export holds as it is or as JSON text."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, wanted) else None


def _cja_slots(definition: Any, section: str) -> Iterator[tuple[Snapshot, str, str]]:
    """Yield each place of a definition that can name a component, and the kind it names."""
    # Compared values and labels are data, even when damage puts a node there.
    for node in _nodes(definition, skip=("str", "list", "glob", "description", "name")):
        kind = _NODE_KINDS.get(_text(node.get("func")))
        if kind == "segment":
            yield node, "segment_id" if "segment_id" in node else "id", kind
        elif kind:
            yield node, "name", kind
        if section == "segments":
            for key in ("metric", "dimension", "segment"):
                yield node, key, key


def _cja_named(record: Snapshot, section: str) -> dict[str, set[str]]:
    """Return the full IDs that a CJA definition names, by kind."""
    named: dict[str, set[str]] = {"metric": set(), "dimension": set(), "segment": set()}
    for node, key, kind in _cja_slots(_decoded(record.get("definition_json"), dict), section):
        named[kind].add(_text(node.get(key)))
    return {kind: refs - {""} for kind, refs in named.items()}


def _cja_listed(record: Snapshot, section: str) -> dict[str, set[str]]:
    """Return the names in the lists of the exporter, by kind."""
    return {
        kind: {_text(ref) for ref in _decoded(record.get(key), list) or []} - {""}
        for key, kind in _CJA_LISTS[section].items()
    }


def _keep_references(
    record: Snapshot,
    section: str,
    keep_named: Callable[[str, str], bool],
    keep_listed: Callable[[str, str], bool],
) -> None:
    """Drop the other references, and plain text such as "a, b", which only the grader reads."""
    definition = _decoded(record.get("definition_json"), dict)
    if definition is not None:
        for node, key, kind in list(_cja_slots(definition, section)):
            # An ID inside a list or an object is not read as a name here, so drop it too.
            nested = kind == "segment" and isinstance(node.get(key), (list, dict))
            if nested or (_text(node.get(key)) and not keep_named(kind, _text(node[key]))):
                del node[key]
        as_text = isinstance(record["definition_json"], str)
        record["definition_json"] = json.dumps(definition) if as_text else definition
    for key, kind in _CJA_LISTS[section].items():
        refs = _decoded(record.get(key), list)
        if refs is not None:
            kept = [ref for ref in refs if not _text(ref) or keep_listed(kind, _text(ref))]
            record[key] = json.dumps(kept) if isinstance(record[key], str) else kept
        elif isinstance(record.get(key), str):
            record[key] = []


def _short(ref: str) -> str:
    ref = ref.strip()
    return ref.rsplit("/", 1)[-1] if "/" in ref else ref.rsplit(".", 1)[-1]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


class Cause(NamedTuple):
    """One difference that is on purpose. `remove` takes it out of a snapshot."""

    name: str
    platforms: tuple[str, ...]
    parts: tuple[str, ...]
    remove: Callable[[Snapshot], None]


# docs/ADAPTER_GUIDE.md or a case in tests/parity_cases gives the reason of each.
KNOWN_CAUSES = (
    Cause("a number field that is not a number", ("aa", "cja"), ("accepted", "fields"), _numbers),
    Cause("a required AA list that is missing", ("aa",), ("accepted",), _aa_required_lists),
    Cause("an AA attribution that is not text", ("aa",), ("accepted",), _aa_attribution),
    Cause("two segments with one ID", ("aa", "cja"), PARTS, _repeated_segments),
    Cause("an AA reference to the wrong kind", ("aa",), ("links",), _aa_wrong_kind),
    Cause("an AA ID of two kinds in another spelling", ("aa",), ("links",), _aa_other_spelling),
    Cause("an AA segment node with a name or a blank ID", ("aa",), ("links",), _aa_segment_node),
    Cause("AA args that are not a list, or in a segment", ("aa",), ("links",), _aa_args),
    Cause("an AA container without a context", ("aa",), ("fields",), _aa_container_context),
    Cause("an AA owner that is not an ID", ("aa",), ("fields",), _aa_owner),
    Cause("a CJA owner placeholder or number", ("cja",), ("fields",), _cja_owner),
    Cause("a CJA derived field with a second row", ("cja",), ("fields",), _cja_joined_rows),
    Cause("the CJA nesting depth", ("cja",), ("fields",), _cja_nesting_depth),
    Cause("CJA lists that differ from the definition", ("cja",), ("links",), _cja_sources),
    Cause("a CJA derived field without a type", ("cja",), ("links",), _cja_untyped_derived_fields),
    Cause("a CJA short name without one clear target", ("cja",), ("links",), _cja_short_name),
    Cause("a CJA reference to the wrong kind", ("cja",), ("links",), _cja_wrong_kind),
)


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


class Result(NamedTuple):
    known: list[str]
    new: list[tuple[str, str]]


def compare(snapshot: Snapshot, platform: str, observers: tuple[Observe, Observe]) -> Result:
    """Return the known causes and the new differences, each with its part."""
    known: list[str] = []
    new: list[tuple[str, str]] = []

    def look(candidate: Snapshot) -> tuple[dict[str, Any], dict[str, Any]]:
        first, second = (_observe(observe, candidate, platform) for observe in observers)
        return first, second

    def settle(part: str, start: Snapshot) -> Snapshot | None:
        """Remove known causes until `part` agrees, one cause alone if that is enough."""
        causes = [c for c in KNOWN_CAUSES if platform in c.platforms and part in c.parts]
        for cause in causes:
            alone = copy.deepcopy(start)
            cause.remove(alone)
            if not _same(alone, start) and _agree(look(alone), part):
                known.append(cause.name)
                return alone
        together = copy.deepcopy(start)
        used = []
        for cause in causes:
            before = copy.deepcopy(together)
            cause.remove(together)
            if not _same(before, together):
                used.append(cause.name)
        if _agree(look(together), part):
            known.extend(used)
            return together
        return None

    seen = look(snapshot)
    crashes = sorted({one["crash"] for one in seen if "crash" in one})
    if crashes:
        return Result([], [("crash", ", ".join(crashes))])
    if not _agree(seen, "accepted"):
        settled = settle("accepted", snapshot)
        if settled is None:
            return Result(known, [("accepted", _describe(seen, "accepted"))])
        snapshot, seen = settled, look(settled)
    for part in ("links", "fields"):
        if not _agree(seen, part) and settle(part, snapshot) is None:
            new.append((part, _describe(seen, part)))
    return Result(known, new)


def _observe(observe: Observe, snapshot: Snapshot, platform: str) -> dict[str, Any]:
    try:
        return observe(snapshot, platform)
    except Exception as exc:  # any other error of an adapter is a finding
        return {"crash": type(exc).__name__, "accepted": None, "links": {}, "fields": {}}


def _agree(seen: tuple[dict[str, Any], dict[str, Any]], part: str) -> bool:
    return not any("crash" in one for one in seen) and _same(seen[0][part], seen[1][part])


def _same(first: Any, second: Any) -> bool:
    # As text, so that NaN equals NaN and 1 does not equal True.
    return json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def _describe(seen: tuple[dict[str, Any], dict[str, Any]], part: str) -> str:
    def find(first: Any, second: Any, path: str) -> str | None:
        if _same(first, second):
            return None
        if isinstance(first, dict) and isinstance(second, dict):
            for key in sorted({*first, *second}, key=str):
                found = find(first.get(key), second.get(key), f"{path} > {key}")
                if found:
                    return found
        return f"{path}: visualizer {first!r}, grader {second!r}"

    return find(seen[0][part], seen[1][part], part) or part


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------

_ODD_VALUES = (
    *(None, "", " ", 0, 1, 7.5, float("nan"), True, False, [], {}, "x", "-", "NaN", "a, b"),
    *(["a"], {"id": "z"}, {"name": "n"}, ["metrics/orders", None, 3], '["metrics/orders"]'),
    *('{"id": "z"}', '{"name": "n/a", "login": "x"}', '{"name": "-"}', "{x}"),
)


def damage(snapshot: Snapshot, rng: random.Random) -> list[str]:
    """Change one to three places in the snapshot and say which."""
    changes = []
    for _ in range(rng.randint(1, 3)):
        definitions = [
            node for node in _nodes(snapshot) if _text(node.get("definition_json")).startswith("{")
        ]
        if definitions and rng.random() < 0.4:
            holder = rng.choice(definitions)
            try:
                definition = json.loads(holder["definition_json"])
            except ValueError:
                continue
            changes.append("definition_json: " + _damage_one(definition, rng))
            holder["definition_json"] = json.dumps(definition)
        else:
            changes.append(_damage_one(snapshot, rng))
    return changes


def _damage_one(root: Any, rng: random.Random) -> str:
    places = [(parent, key, path) for parent, key, path in _places(root, "") if parent is not None]
    if not places:
        return "nothing"
    parent, key, path = rng.choice(places)
    if rng.random() < 0.25:
        del parent[key]
        return f"{path} removed"
    source = _ODD_VALUES if rng.random() < 0.7 else [p[k] for p, k, _ in places]
    value = copy.deepcopy(rng.choice(source))
    parent[key] = value
    return f"{path} = {value!r}"


def _places(node: Any, path: str) -> Iterator[tuple[Any, Any, str]]:
    items = (
        list(node.items())
        if isinstance(node, dict)
        else list(enumerate(node))
        if isinstance(node, list)
        else []
    )
    for key, value in items:
        yield node, key, f"{path}/{key}"
        yield from _places(value, f"{path}/{key}")


def private_snapshots(folder: Path) -> Iterator[tuple[Snapshot | None, str]]:
    """Yield each snapshot with its platform, or None with the reason for another file."""
    for path in sorted(folder.rglob("*.json")):
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            yield None, "unreadable files"
            continue
        if isinstance(snapshot, dict) and {"report_suite", "reportSuite"} & set(snapshot):
            yield snapshot, "aa"
        elif isinstance(snapshot, dict) and {"metadata", "metrics", "dimensions"} <= set(snapshot):
            yield snapshot, "cja"
        else:
            yield None, "other files"


# ---------------------------------------------------------------------------
# Commits
# ---------------------------------------------------------------------------


def _extract(root: Path, revision: str, label: str, target: Path) -> None:
    """Write the package and the parity files of one commit, never the working tree."""
    _validate_checkout_and_sha(root, revision, label)
    completed = subprocess.run(
        ["git", "-C", str(root), "archive", "--format=tar", revision, "src", OBSERVER, *CASE_FILES],
        check=False,
        capture_output=True,
    )
    if completed.returncode:
        raise ContractCheckError(f"{label} commit {revision} has no parity cases or observer")
    with tarfile.open(fileobj=io.BytesIO(completed.stdout)) as archive:
        archive.extractall(target, filter="data")


def _import(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_observer(folder: Path, label: str) -> Observe:
    sys.path.insert(0, str(folder / "src"))
    try:
        observer = _import(folder / OBSERVER, f"parity_observer_{label}")
    except ImportError as exc:
        raise ContractCheckError(f"could not load the {label} adapters: {exc}") from exc
    package = sys.modules.get(f"sdr_{label}")
    if package is None:
        raise ContractCheckError(f"the {label} commit is not a commit of sdr-{label}")
    if not Path(package.__file__).resolve().is_relative_to(folder.resolve()):
        raise ContractCheckError(f"the {label} package was not loaded from its commit")
    return observer.observe


# ---------------------------------------------------------------------------
# Command
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare the adapters of two exact commits.")
    parser.add_argument("--visualizer-root", default=REPO_ROOT, type=Path)
    parser.add_argument("--visualizer-sha", required=True, help="Full commit SHA.")
    parser.add_argument("--grader-root", required=True, type=Path)
    parser.add_argument("--grader-sha", required=True, help="Full commit SHA.")
    parser.add_argument("--count", default=100_000, type=int, help="Damaged snapshots to compare.")
    parser.add_argument(
        "--seed", default=1, type=int, help="The same seed damages the same places."
    )
    parser.add_argument(
        "--private", type=Path, help="Folder of real snapshots. Only totals are printed."
    )
    return parser


def _run(args: argparse.Namespace, folder: Path) -> int:
    commits = (
        ("visualizer", args.visualizer_root, args.visualizer_sha),
        ("grader", args.grader_root, args.grader_sha),
    )
    for label, root, revision in commits:
        _extract(root.resolve(), revision, label, folder / label)
    for name in CASE_FILES:
        if (folder / "visualizer" / name).read_bytes() != (folder / "grader" / name).read_bytes():
            print(f"the two commits have different copies of {name}", file=sys.stderr)
            return 1
    observers = tuple(_load_observer(folder / label, label) for label, _, _ in commits)
    cases = _import(folder / "visualizer" / CASE_FILES[1], "parity_loader").load_cases()
    if args.private and not args.private.is_dir():
        raise ContractCheckError("the --private folder does not exist")

    known: dict[str, Counter[str]] = {"made-up": Counter(), "private": Counter()}
    new: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    rng = random.Random(args.seed)
    for index in range(len(cases) + max(args.count, 0)):
        case = cases[index] if index < len(cases) else rng.choice(cases)
        snapshot = copy.deepcopy(case["snapshot"])
        changes = damage(snapshot, rng) if index >= len(cases) else ["not damaged"]
        result = compare(snapshot, case["platform"], observers)
        known["made-up"].update(result.known)
        for part, detail in result.new:
            title = f"made-up {case['platform']}, {part}"
            new[title] += 1
            if len(examples[title]) < EXAMPLES:
                examples[title].append(f"{case['name']}; {'; '.join(changes)}\n      {detail}")
    print(f"made-up snapshots compared: {len(cases)} cases, {max(args.count, 0)} damaged")

    if args.private:
        read: Counter[str] = Counter()
        for snapshot, platform in private_snapshots(args.private):
            read[platform] += 1
            if snapshot is None:
                continue
            try:
                result = compare(snapshot, platform, observers)
            except Exception as exc:  # a traceback could show content of the snapshot
                result = Result([], [(f"not compared, {type(exc).__name__}", "")])
            known["private"].update(result.known)
            new.update(f"private {platform}, {part}" for part, _ in result.new)
        if not read["aa"] + read["cja"]:
            raise ContractCheckError("the --private folder has no snapshot")
        print(
            "private snapshots compared: "
            + ", ".join(f"{n} {k}" for k, n in sorted(read.items()) if n)
        )

    for cause in KNOWN_CAUSES:
        totals = ", ".join(f"{known[source][cause.name]} {source}" for source in known)
        print(f"  known: {cause.name} ({totals})")
    for title, number in sorted(new.items()):
        print(f"new difference, {number}: {title}", file=sys.stderr)
        for example in examples[title]:
            print(f"    {example}", file=sys.stderr)
    print("the adapters have a new difference" if new else "the adapters have no new difference")
    return 1 if new else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    sys.dont_write_bytecode = True
    with tempfile.TemporaryDirectory() as folder:
        try:
            return _run(args, Path(folder))
        except ContractCheckError as exc:
            print(str(exc), file=sys.stderr)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
