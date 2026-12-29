"""Iterative structure budgets for untrusted snapshot and definition JSON."""

from __future__ import annotations

import re

from sdr_visualizer.core.exceptions import InvalidSnapshotError

MAX_STRUCTURE_DEPTH = 100
MAX_STRUCTURE_NODES = 250_000
# A whole snapshot may hold more than one API response or project definition.
MAX_SNAPSHOT_NODES = 1_000_000
MAX_DEFINITION_NODES = 10_000
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def measure_structure(value: object) -> tuple[int, int]:
    """Return ``(node_count, maximum_depth)`` without recursive Python calls.

    Container keys are labels rather than child values and therefore do not
    consume nodes. The root is depth zero.
    """
    nodes = 0
    maximum_depth = 0
    stack: list[tuple[object, int]] = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        nodes += 1
        maximum_depth = max(maximum_depth, depth)
        if isinstance(node, dict):
            stack.extend((child, depth + 1) for child in node.values())
        elif isinstance(node, list):
            stack.extend((child, depth + 1) for child in node)
    return nodes, maximum_depth


def validate_snapshot_structure(value: object, *, label: str) -> None:
    """Reject a snapshot that exceeds the public input structure budget."""
    _validate_structure(
        value,
        label=label,
        max_depth=MAX_STRUCTURE_DEPTH,
        max_nodes=MAX_SNAPSHOT_NODES,
    )


def validate_structure(value: object, *, label: str, max_nodes: int = MAX_STRUCTURE_NODES) -> None:
    """Reject a value over the public depth budget or ``max_nodes``."""
    _validate_structure(value, label=label, max_depth=MAX_STRUCTURE_DEPTH, max_nodes=max_nodes)


def validate_decoded_structure(value: object, *, label: str) -> None:
    """Reject decoded embedded JSON outside the tighter structure budget."""
    _validate_structure(
        value,
        label=label,
        max_depth=MAX_STRUCTURE_DEPTH,
        max_nodes=MAX_DEFINITION_NODES,
    )


def validate_definition_structure(value: object, *, label: str) -> None:
    """Compatibility wrapper for decoded formula and segment definitions."""
    validate_decoded_structure(value, label=label)


def validate_unicode_scalars(value: object, *, label: str) -> None:
    """Reject surrogate code points in JSON-like string values and mapping keys.

    This walk intentionally adds no size or depth budget. It is used for
    embedded JSON that has already passed the outer snapshot budget and for
    defensive direct callers such as the renderer.
    """
    active_containers: set[int] = set()
    validated_containers: set[int] = set()
    stack: list[tuple[object, bool]] = [(value, False)]
    while stack:
        node, exiting = stack.pop()
        is_container = isinstance(node, (dict, list))
        if not is_container:
            _validate_string(node, label=label)
            continue

        identity = id(node)
        if exiting:
            active_containers.remove(identity)
            validated_containers.add(identity)
            continue
        if identity in validated_containers:
            continue
        if identity in active_containers:
            raise InvalidSnapshotError(f"{label} contains a circular container reference")

        active_containers.add(identity)
        stack.append((node, True))
        _validate_string(node, label=label)
        if isinstance(node, dict):
            for key in node:
                _validate_string(key, label=label)
            stack.extend((child, False) for child in node.values())
        elif isinstance(node, (list, tuple)):
            stack.extend((child, False) for child in node)


def _validate_string(value: object, *, label: str) -> None:
    # Surrogates are never ASCII, and isascii() is O(1) on CPython strings.
    if isinstance(value, str) and not value.isascii() and _SURROGATE_RE.search(value):
        raise InvalidSnapshotError(f"{label} contains a Unicode surrogate code point")


def _validate_structure(
    value: object,
    *,
    label: str,
    max_depth: int,
    max_nodes: int,
) -> None:
    # The same visit order and errors as in sdr-grader. This runs once per JSON
    # value, so the string check is written out here: a call per value, or a
    # generator that yields each node, is much slower.
    nodes = 0
    stack: list[tuple[object, int]] = [(value, 0)]
    pop, extend, has_surrogate = stack.pop, stack.extend, _SURROGATE_RE.search
    while stack:
        node, depth = pop()
        if depth > max_depth:
            raise InvalidSnapshotError(
                f"{label} exceeds the maximum structure depth of {max_depth}"
            )
        nodes += 1
        if nodes > max_nodes:
            raise InvalidSnapshotError(f"{label} exceeds the maximum of {max_nodes:,} nodes")
        if isinstance(node, str):
            if not node.isascii() and has_surrogate(node):
                raise InvalidSnapshotError(f"{label} contains a Unicode surrogate code point")
        elif isinstance(node, dict):
            for key in node:
                if isinstance(key, str) and not key.isascii() and has_surrogate(key):
                    raise InvalidSnapshotError(f"{label} contains a Unicode surrogate code point")
            child_depth = depth + 1
            extend([(child, child_depth) for child in node.values()])
        elif isinstance(node, list):
            child_depth = depth + 1
            extend([(child, child_depth) for child in node])
