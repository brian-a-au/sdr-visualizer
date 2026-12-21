"""Segment definition -> renderable tree.

Both CJA and AA segment definitions share a common spine: a nested chain of
`container` nodes (each with a `context` like "event"/"session" or
"hits"/"visits"/"visitors") that bottoms out at a predicate. Predicates can
be logical combinators (`and`/`or`/`not`), comparison leaves (`streq`/`eq`/
`gt`/...), or references to other segments.

The output is a single root node, encoded as a plain dict so it serializes
directly into the HTML payload. Each node carries a `kind` discriminator the
client renderer switches on:

  - container : a nesting box scoped to a specific context
  - logical   : and / or / not over child nodes
  - criterion : a leaf comparison ("dimension X equals Y")
  - segment_ref : an inline reference to another segment
  - unknown   : fallback for shapes we don't understand yet, with the raw
                func name preserved so the renderer can show *something*
                instead of silently dropping the node
"""

from __future__ import annotations

from typing import Any

from sdr_visualizer.core.models import Segment
from sdr_visualizer.core.structure_limits import validate_definition_structure

LOGICAL_OPS = {"and", "or", "not", "without"}
COMPARISON_OPS = {
    "eq",
    "ne",
    "neq",
    "streq",
    "streq-in",
    "not-streq-in",
    "matches",
    "event-exists",
    "not-event-exists",
    "strne",
    "contains",
    "not-contains",
    "starts-with",
    "ends-with",
    "lt",
    "le",
    "lte",
    "gt",
    "ge",
    "gte",
    "between",
    "exists",
    "dne",
    "not-exists",
    "exists-attr",
}


def text_or_none(value: Any) -> str | None:
    """Return a snapshot string, or None for any other JSON value.

    Untrusted definitions can put lists, objects, or numbers where a func, id,
    context, or label belongs. Only strings may become tree identifiers or
    labels, so malformed values degrade instead of crashing or leaking a repr.
    """
    return value if isinstance(value, str) else None


def parse_segment_tree(segment: Segment) -> dict[str, Any]:
    """Return a tree dict suitable for embedding in the HTML payload."""
    definition = segment.definition or {}
    validate_definition_structure(definition, label=f"segment definition {segment.id!r}")
    return _walk(definition)


def parse_validated_segment_subtree(node: Any) -> dict[str, Any]:
    """Parse a segment subtree for internal callers in the analysis layer.

    The caller must already have validated the complete enclosing definition
    with validate_definition_structure. This includes this subtree and retains
    the enclosing definition's depth/node budgets and error label. Do not use
    this interface for unvalidated input: it deliberately skips validation so
    formula filters do not repeatedly validate portions of the same definition.
    """
    return _walk(node)


def _walk(node: Any) -> dict[str, Any]:
    if not isinstance(node, dict):
        return _unknown(node)

    func = text_or_none(node.get("func"))

    if func == "segment-ref":
        return {"kind": "segment_ref", "segment_id": text_or_none(node.get("id")) or ""}
    if func == "container":
        return _container(node)
    if func in LOGICAL_OPS:
        return _logical(node, func)
    if func == "exclude":
        # The older name for `without`, with its operand under `container`.
        return _logical(node, "without")
    if func == "segment" and not any(
        isinstance(node.get(k), dict) for k in ("container", "pred", "definition")
    ):
        return {
            "kind": "segment_ref",
            "segment_id": text_or_none(node.get("name"))
            or text_or_none(node.get("segment_id"))
            or text_or_none(node.get("id"))
            or "",
        }
    if func in COMPARISON_OPS:
        return _criterion(node, func)

    # Some definitions wrap the real tree in an extra layer (e.g. an AA
    # `definition` dict whose `container` key holds the actual root). Unwrap
    # if exactly one well-known child key is present.
    for wrapper_key in ("container", "pred", "definition"):
        if wrapper_key in node and isinstance(node[wrapper_key], dict):
            inner = _walk(node[wrapper_key])
            # Don't lose context info from the wrapper node itself if it had a
            # `context`. Wrap it in a container so the visual hierarchy stays.
            context = text_or_none(node.get("context"))
            if context and inner.get("kind") != "container":
                return {
                    "kind": "container",
                    "context": context,
                    "child": inner,
                }
            return inner

    return _unknown(node)


def _container(node: dict[str, Any]) -> dict[str, Any]:
    context = text_or_none(node.get("context")) or "unspecified"
    pred = node.get("pred")
    child = _walk(pred) if pred is not None else _unknown({})
    return {
        "kind": "container",
        "context": context,
        "child": child,
    }


def _logical(node: dict[str, Any], op: str) -> dict[str, Any]:
    raw_children = node.get("args") or node.get("preds") or []
    if not isinstance(raw_children, list):
        raw_children = [raw_children]
    # CJA's `not` shape often nests a single `pred` or `container` rather than `args`.
    if not raw_children:
        raw_children = [node[key] for key in ("pred", "container") if key in node][:1]
    children = [_walk(c) for c in raw_children]
    return {
        "kind": "logical",
        "op": op,
        "children": children,
    }


def _criterion(node: dict[str, Any], op: str) -> dict[str, Any]:
    """A leaf comparison. Tries both the CJA shape (`val` is a dict that
    points to an attr) and the AA shape (`val` is a literal string)."""
    target_id, target_label = _criterion_target(node)
    value = _criterion_value(node)
    refs = [target_id] if target_id else []
    val = node.get("val") or node.get("evt")
    scope = "dimension" if isinstance(val, dict) and val.get("func") == "attr" else "metric"
    return {
        "kind": "criterion",
        "reference_type": scope,
        "op": op,
        "target_id": target_id,
        "target_label": target_label,
        "value": value,
        "refs": refs,
        "summary": _criterion_summary(op, target_label, value),
    }


def _criterion_target(node: dict[str, Any]) -> tuple[str | None, str]:
    """Pull the dimension/metric reference out of a criterion node."""
    val = node.get("val") or node.get("evt")
    if isinstance(val, dict):
        if val.get("func") == "total":
            val = val.get("evt")
        if not isinstance(val, dict):
            return None, "value"
        name = text_or_none(val.get("name"))
        if val.get("func") == "attr":
            return name, name or "attribute"
        if val.get("func") in ("metric", "event"):
            return name, name or "metric"
    # AA criteria sometimes carry the dimension via the parent container's
    # context; if we get here we don't have a known target.
    return None, "value"


def _criterion_value(node: dict[str, Any]) -> Any:
    for key in ("str", "list", "glob"):
        if key in node:
            return node[key]
    if "num" in node:
        return node["num"]
    val = node.get("val")
    if not isinstance(val, dict):
        return val
    return None


def _criterion_summary(op: str, target_label: str, value: Any) -> str:
    op_label = {
        "eq": "equals",
        "neq": "≠",
        "ne": "≠",
        "streq": "equals",
        "strne": "≠",
        "lt": "<",
        "le": "≤",
        "lte": "≤",
        "gt": ">",
        "ge": "≥",
        "gte": "≥",
        "contains": "contains",
        "starts-with": "starts with",
        "ends-with": "ends with",
        "exists": "exists",
        "dne": "does not exist",
        "not-exists": "does not exist",
        "between": "between",
    }.get(op, op)
    if value is None:
        return f"{target_label} {op_label}"
    return f"{target_label} {op_label} {value!r}"


def _unknown(node: Any) -> dict[str, Any]:
    func = text_or_none(node.get("func")) if isinstance(node, dict) else None
    return {
        "kind": "unknown",
        "func": func or None,
        "raw_keys": sorted(node.keys()) if isinstance(node, dict) else [],
    }
