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

from sdr_visualizer.analysis.segment_tree import parse_validated_segment_subtree, text_or_none
from sdr_visualizer.core.attribution import allocation_model
from sdr_visualizer.core.models import CalculatedMetric
from sdr_visualizer.core.structure_limits import validate_definition_structure

BINARY_OPS = {"divide", "multiply", "subtract", "add"}
NARY_OPS = {"sum", "product", "min", "max", "mean", "median"}
# Functions that take no operand at all.
NULLARY_OPS = {"count-rows"}
# Operand keys that say nothing about the role of the operand.
_PLAIN_KEYS = {"args", "col", "cols", "col1", "col2", "metric", "field"}
# Shown in this order, wherever the export puts them in the node.
_ORDERED_KEYS = ("cond", "then", "else", "col1", "col2")
# Keys that describe a node instead of changing its result.
_NOTE_KEYS = {"func", "description", "version"}


def parse_formula_tree(metric: CalculatedMetric) -> dict[str, object]:
    formula = metric.formula or {}
    validate_definition_structure(formula, label=f"calculated metric formula {metric.id!r}")
    return _walk(formula)


def _walk(node: object) -> dict[str, object]:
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

    if func == "number" and isinstance(node.get("val"), (str, int, float)):
        return {"kind": "constant", "value": node["val"]}

    if func == "metric":
        name = text_or_none(node.get("name")) or ""
        ref = _metric_ref(name, name)
        model, scope = allocation_model(node)
        if model:
            ref["attribution"] = f"{model} ({scope})" if scope else model
        return ref

    if func == "segment":
        return {
            "kind": "segment_scope",
            "segment_id": next(
                (
                    value
                    for key in ("segment_id", "name", "id")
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
            return _with_options(_operation(func, [col1, col2]), node)
        return _operation(func, node.get("args") or [])

    if func in NARY_OPS:
        if not node.get("args"):
            # cja_auto_sdr reads a single operand from `col`, or else `metric`.
            operand = _single_operand(node, ("col", "metric"))
            if operand is not None:
                return _with_options(_operation(func, [operand]), node)
        return _operation(func, node.get("args") or [])

    if isinstance(node.get("formula"), (dict, str, int, float)):
        return _walk(node["formula"])

    return _function(node, func)


def _function(node: dict[str, object], func: str | None) -> dict[str, object]:
    """Show any other function by its name, its operands and its settings.

    Adobe has many functions and adds more, so this reads every operand that a
    node holds, whatever its key. Without one there is nothing to show.
    """
    args: list[object] = []
    names: list[str] = []
    ordered = [key for key in _ORDERED_KEYS if key in node]
    for key in [*ordered, *(key for key in node if key not in ordered)]:
        value = node[key]
        operands = value if isinstance(value, list) else [value]
        # `then` and `else` of a condition are often plain numbers.
        if key not in ordered and (
            key in _NOTE_KEYS or not any(isinstance(item, dict) and item for item in operands)
        ):
            continue
        args.extend(operands)
        names.extend([key.replace("-", " ")] * len(operands))
    if func is None or (not args and func not in NULLARY_OPS):
        return _unknown(node)
    tree = _operation(func, args)
    if any(name not in _PLAIN_KEYS for name in names):
        tree["arg_names"] = names
    return _with_options(tree, node)


def _with_options(tree: dict[str, object], node: dict[str, object]) -> dict[str, object]:
    """Add the plain settings of a function, such as the period of a running total."""
    options = {
        key: value
        for key, value in node.items()
        if key not in _NOTE_KEYS | _PLAIN_KEYS | set(_ORDERED_KEYS)
        and isinstance(value, (str, int, float))
    }
    return {**tree, "options": options} if options else tree


def _single_operand(node: dict[str, object], keys: tuple[str, ...]) -> object:
    """Return the first operand present under ``keys``, or None."""
    for key in keys:
        value = node.get(key)
        # Falsy constants are operands; an empty object or list is not.
        if isinstance(value, (str, int, float)) or value:
            return value
    return None


def _operation(op: str, args: object) -> dict[str, object]:
    if not isinstance(args, list):
        # A malformed formula can carry a scalar here; degrade rather than
        # crash — _walk never raises on unknown shapes.
        args = []
    return {
        "kind": "operation",
        "op": op,
        "args": [_walk(a) for a in args],
    }


def _metric_ref(metric_id: str, label: str) -> dict[str, object]:
    return {"kind": "metric_ref", "metric_id": metric_id, "label": label}


def _unknown(node: object) -> dict[str, object]:
    func = text_or_none(node.get("func")) if isinstance(node, dict) else None
    return {
        "kind": "unknown",
        "func": func or None,
        "raw_keys": sorted(node.keys()) if isinstance(node, dict) else [],
    }


def collect_metric_refs(tree: dict[str, object]) -> list[str]:
    """Flatten a formula tree to the list of metric ids it references."""
    refs: list[str] = []
    seen: set[str] = set()

    def visit(node: dict[str, object]) -> None:
        kind = node.get("kind")
        if kind == "metric_ref":
            mid = node.get("metric_id")
            if isinstance(mid, str) and mid and mid not in seen:
                seen.add(mid)
                refs.append(mid)
        elif kind == "operation":
            args = node.get("args")
            for arg in args if isinstance(args, list) else ():
                if isinstance(arg, dict):
                    visit(arg)
        elif kind in ("segment_scope", "filtered_formula"):
            child = node.get("child")
            if isinstance(child, dict):
                visit(child)

    visit(tree)
    return refs
