"""Calculated-metric formula -> renderable tree.

Both platforms can use named operands; legacy AA exports also use args:

  Named: {"func": "divide", "col1": {...}, "col2": {...}}
  Legacy: {"func": "divide", "args": ["metrics/orders", "metrics/visits"]}

Operands can be:
  - metric refs   ({"func": "metric", "name": "metrics/x"} or a bare
                   "metrics/x" string in the AA shape)
  - constants     (numeric or string literals)
  - sub-formulas  (another binary op)
  - segment scopes ({"func": "segment", "name": "segments/x", "col": {...}})
"""

from __future__ import annotations

from typing import Any

from sdr_visualizer.analysis.segment_tree import parse_validated_segment_subtree, text_or_none
from sdr_visualizer.core.models import CalculatedMetric
from sdr_visualizer.core.structure_limits import validate_definition_structure

BINARY_OPS = {"divide", "multiply", "subtract", "add"}
NARY_OPS = {"sum", "product", "min", "max", "mean", "median"}


def parse_formula_tree(metric: CalculatedMetric) -> dict[str, Any]:
    formula = metric.formula or {}
    validate_definition_structure(formula, label=f"calculated metric formula {metric.id!r}")
    return _walk(formula)


def _walk(node: Any) -> dict[str, Any]:
    if isinstance(node, str):
        if node.startswith("segments/"):
            return {"kind": "segment_ref", "segment_id": node}
        if node.startswith("variables/"):
            return {**_metric_ref(node, node), "reference_type": "dimension"}
        if node.startswith(("metrics/", "calculatedMetrics/")):
            return _metric_ref(node, node)
        return {"kind": "constant", "value": node}

    if isinstance(node, (int, float)):
        return {"kind": "constant", "value": node}

    if not isinstance(node, dict):
        return _unknown(node)

    func = text_or_none(node.get("func"))
    if isinstance(node.get("filters"), list) and node["filters"]:
        return {
            "kind": "filtered_formula",
            "child": _walk({key: value for key, value in node.items() if key != "filters"}),
            "filters": [parse_validated_segment_subtree(value) for value in node["filters"]],
        }
    if func == "visualization-group":
        return {"kind": "operation", "op": func, "args": [_walk(node.get("col"))]}
    if func in ("attr", "event"):
        name = text_or_none(node.get("name")) or ""
        return {
            **_metric_ref(name, name),
            "reference_type": "dimension" if func == "attr" else "metric",
        }
    if func == "segment-ref":
        return {"kind": "segment_ref", "segment_id": text_or_none(node.get("id")) or ""}

    if func == "metric":
        name = text_or_none(node.get("name")) or ""
        return _metric_ref(name, name)

    if func == "segment":
        return {
            "kind": "segment_scope",
            "segment_id": next(
                (
                    value
                    for key in ("name", "segment_id", "id")
                    if (value := text_or_none(node.get(key)))
                ),
                "",
            ),
            "child": _walk(_single_operand(node, ("col", "metric", "formula"))),
        }

    if func in BINARY_OPS:
        col1 = node.get("col1")
        col2 = node.get("col2")
        if col1 is not None or col2 is not None:
            return {
                "kind": "operation",
                "op": func,
                "args": [_walk(col1), _walk(col2)],
            }
        return _operation(func, node.get("args") or [])

    if func in NARY_OPS:
        if not node.get("args"):
            # cja_auto_sdr reads a single operand from `col`, or else `metric`.
            operand = _single_operand(node, ("col", "metric"))
            if operand is not None:
                return _operation(func, [operand])
        return _operation(func, node.get("args") or [])

    if "formula" in node and isinstance(node["formula"], dict):
        return _walk(node["formula"])

    return _unknown(node)


def _single_operand(node: dict[str, Any], keys: tuple[str, ...]) -> Any:
    """Return the first operand present under ``keys``, or None."""
    for key in keys:
        value = node.get(key)
        # Falsy constants are operands; an empty object or list is not.
        if isinstance(value, (str, int, float)) or value:
            return value
    return None


def _operation(op: str, args: Any) -> dict[str, Any]:
    if not isinstance(args, list):
        # A malformed formula can carry a scalar here; degrade rather than
        # crash — _walk never raises on unknown shapes.
        args = []
    return {
        "kind": "operation",
        "op": op,
        "args": [_walk(a) for a in args],
    }


def _metric_ref(metric_id: str, label: str) -> dict[str, Any]:
    return {"kind": "metric_ref", "metric_id": metric_id, "label": label}


def _unknown(node: Any) -> dict[str, Any]:
    func = text_or_none(node.get("func")) if isinstance(node, dict) else None
    return {
        "kind": "unknown",
        "func": func or None,
        "raw_keys": sorted(node.keys()) if isinstance(node, dict) else [],
    }


def collect_metric_refs(tree: dict[str, Any]) -> list[str]:
    """Flatten a formula tree to the list of metric ids it references."""
    refs: list[str] = []
    seen: set[str] = set()

    def visit(node: dict[str, Any]) -> None:
        kind = node.get("kind")
        if kind == "metric_ref":
            mid = node.get("metric_id")
            if mid and mid not in seen:
                seen.add(mid)
                refs.append(mid)
        elif kind == "operation":
            for arg in node.get("args", []):
                if isinstance(arg, dict):
                    visit(arg)
        elif kind in ("segment_scope", "filtered_formula"):
            child = node.get("child")
            if isinstance(child, dict):
                visit(child)

    visit(tree)
    return refs
