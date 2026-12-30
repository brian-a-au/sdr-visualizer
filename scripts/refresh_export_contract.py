"""Write the export contracts: made-up snapshots that the exporters themselves serialize.

Hand-written fixtures say what this project believes the exporters write. Many past
bugs were a difference between the two: a timestamp under another key, an owner as
JSON text, a formula function that nobody had seen. So the snapshots in
`tests/contracts/` come from the code of `cja_auto_sdr` and `aa_auto_sdr`. The input
below is made up; the keys, the value types and the list of functions are theirs.

Run it with the Python of each exporter when `TESTED_THROUGH_GENERATOR_VERSION`
changes. `tests/test_export_contract.py` fails until both have the same version.
The export of the version before stays as `<platform>_previous.json`, because a test
compares the two. After a change of the input below, run the script with the previous
exporter first and with the newest one after it, so that both files have the same input.

    uv run --project ../cja_auto_sdr python scripts/refresh_export_contract.py cja
    uv run --project ../aa_auto_sdr python scripts/refresh_export_contract.py aa
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

CONTRACTS = Path(__file__).resolve().parent.parent / "tests" / "contracts"
Node = dict[str, Any]
STAMP = "2026-11-03T04:05:06Z"
CHANGED = "2026-11-07T08:09:10Z"


def _metric(name: str, **extra: Any) -> Node:
    return {"func": "metric", "name": f"metrics/{name}", **extra}


def _attr(name: str) -> Node:
    return {"func": "attr", "name": f"variables/{name}"}


def _streq(name: str, text: str) -> Node:
    return {"func": "streq", "val": _attr(name), "str": text}


# Functions whose operands are not one plain `col`.
_BINARY = {"divide", "multiply", "add", "subtract", "pow", "correlation", "regression"}
_BINARY |= {"eq", "ne", "gt", "gte", "ge", "lt", "lte", "le", "and", "or"}


def _formula(func: str) -> Node:
    """One formula for each function name that the exporter knows."""
    if func in _BINARY:
        return {"func": func, "col1": _metric("orders"), "col2": _metric("revenue")}
    if func == "metric":
        window = {"func": "allocation-container", "context": "sessions"}
        lookback = {"func": "allocation-lookback", "numPeriods": 30, "granularity": "day"}
        model = {"func": "allocation-lastTouch", "expiration": window}
        model["lookbackExpiration"] = lookback
        return _metric("orders", **{"allocation-model": model})
    if func == "number":
        return {"func": "add", "col1": _metric("orders"), "col2": {"func": "number", "val": 0}}
    if func == "segment":
        return {"func": func, "segment_id": "s_container", "metric": _metric("orders")}
    if func == "segment-ref":
        return _metric("orders", filters=[{"func": func, "id": "s_container"}])
    if func == "if":
        return {
            "func": "if",
            "cond": {"func": "gt", "col1": _metric("orders"), "col2": 0},
            "then": _metric("revenue"),
            "else": 0,
        }
    if func in ("distinct-count", "approximate-count-distinct"):
        return {"func": func, "field": _attr("page")}
    if func == "count-rows":
        return {"func": func}
    if func == "calc-metric":
        return {"func": func, "formula": _metric("orders")}
    return {"func": func, "col": _metric("orders")}


# A formula names another calculated metric by its ID, with or without `metrics/`.
_NESTED = {
    "nested": {"func": "metric", "name": "cm_add"},
    "nested_prefixed": {"func": "metric", "name": "metrics/cm_add"},
}
# A number can stand in a formula without a node of its own. Versions of cja_auto_sdr
# word these formulas differently.
_NUMBERS = {
    "plain_number": {"func": "multiply", "col1": _metric("orders"), "col2": 100},
    "percentile_95": {"func": "percentile", "col": _metric("orders"), "n": 95},
}


def _predicate(func: str) -> Node:
    """One segment predicate for each function name that the exporter knows."""
    first, second = _streq("page", "home"), _streq("channel", "email")
    if func in ("and", "or"):
        return {"func": func, "preds": [first, second]}
    if func == "not":
        return {"func": func, "pred": first}
    if func == "container":
        return {"func": func, "context": "sessions", "pred": first}
    if func == "exclude":
        return {"func": func, "container": first}
    if func.startswith("sequence"):
        steps = [{"func": "container", "context": "hits", "pred": step} for step in (first, second)]
        return {"func": func, "context": "visitors", "stream": steps}
    if func == "segment":
        return {"func": func, "segment_id": "s_streq"}
    if func in ("gt", "gte", "lt", "lte", "eq", "ne"):
        return {"func": func, "val": {"func": "event", "name": "metrics/orders"}, "num": 0}
    if func in ("streq-in", "strne-in"):
        return {"func": func, "val": _attr("page"), "list": ["home", "cart"]}
    if func in ("exists", "not-exists"):
        return {"func": func, "val": _attr("page")}
    return {"func": func, "val": _attr("page"), "str": "home"}


# Names in the table of the exporter that are no predicate of their own.
_NOT_PREDICATES = {"attribution", "attribution-instance", "dimension", "metric", "event"}
_NOT_PREDICATES |= {"hit", "visit", "visitor", "within", "after", "before"}


# A segment with a date range. Its value is under a key of its own, and versions of
# cja_auto_sdr count the levels of it differently.
_DATE = {
    "func": "datetime-within",
    "val": _attr("daterangeday"),
    "interval-value": {"func": "datetime-interval-ref", "id": "thisMonth"},
}


def _component(kind: str, name: str, **extra: Any) -> Node:
    return {
        "id": f"{kind}/{name}",
        "name": name.title(),
        "title": f"{name.title()} title",
        "description": f"About {name}",
        "type": "string" if kind == "variables" else "decimal",
        "dataType": "string" if kind == "variables" else "double",
        "owner": {"id": 7, "name": f"Owner of {name}"},
        "tags": [{"id": 3, "name": f"tag-{name}"}],
        "created": STAMP,
        "modified": CHANGED,
        "sourceFieldType": "standard",
        **extra,
    }


def _inventory_row(row_id: str, definition: Node) -> Node:
    return {
        "id": row_id,
        "name": f"Name of {row_id}",
        "description": f"About {row_id}",
        "owner": {"id": 9, "name": f"Owner of {row_id}"},
        "tags": [{"id": 4, "name": f"tag-{row_id}"}],
        "created": STAMP,
        "modified": CHANGED,
        "polarity": "negative",
        "type": "decimal",
        "precision": 2,
        "definition": definition,
    }


def cja_contracts() -> dict[str, Node]:
    import pandas as pd
    from cja_auto_sdr import __version__
    from cja_auto_sdr.generator import _inventory_unavailable_frame
    from cja_auto_sdr.inventory import calculated_metrics as calc
    from cja_auto_sdr.inventory import derived_fields as derived
    from cja_auto_sdr.inventory import segments as segs
    from cja_auto_sdr.output.sdr import build_json_payload, build_typed_json_payload
    from cja_auto_sdr.output.sdr.coverage import build_sdr_coverage

    logger = logging.getLogger("contract")
    logger.setLevel(logging.CRITICAL)
    field = [
        {"func": "raw-field", "id": "web.page", "label": "a"},
        {"func": "field-def-reference", "id": "variables/page", "namespace": "", "label": "b"},
        {"func": "concatenate", "args": ["a", "b"], "delimiter": "-"},
    ]
    derived_row = {"sourceFieldType": "derived", "fieldDefinition": json.dumps(field)}
    metrics = pd.DataFrame(
        [
            _component("metrics", "orders"),
            _component("metrics", "revenue"),
            _component("metrics", "margin", **derived_row),
        ]
    )
    dimensions = pd.DataFrame(
        [
            _component("variables", "page"),
            _component("variables", "channel"),
            _component("variables", "daterangeday"),
            _component("variables", "joined", **derived_row),
        ]
    )
    segment_rows = [
        _inventory_row(
            f"s_{func}",
            {
                "func": "segment",
                "version": [1, 0, 0],
                "container": _predicate(func)
                if func == "container"
                else {"func": "container", "context": "hits", "pred": _predicate(func)},
            },
        )
        for func in segs.SEGMENT_FUNCTION_DISPLAY_NAMES
        if func not in _NOT_PREDICATES
    ] + [
        _inventory_row(
            "s_date",
            {
                "func": "segment",
                "version": [1, 0, 0],
                "container": {"func": "container", "context": "hits", "pred": _DATE},
            },
        )
    ]
    calc_rows = [
        _inventory_row(
            f"cm_{func}", {"func": "calc-metric", "version": [1, 0, 0], "formula": _formula(func)}
        )
        for func in calc.CALC_METRIC_FUNCTION_DISPLAY_NAMES
    ] + [
        _inventory_row(f"cm_{name}", {"func": "calc-metric", "version": [1, 0, 0], "formula": node})
        for name, node in (_NESTED | _NUMBERS).items()
    ]
    cja = SimpleNamespace(
        getSegments=lambda **_: segment_rows,
        getFilters=lambda **_: segment_rows,
        getCalculatedMetrics=lambda **_: calc_rows,
    )
    view = ("dv_contract", "Contract view")
    inventories = {
        "derived": derived.DerivedFieldInventoryBuilder(logger).build(metrics, dimensions, *view),
        "calculated": calc.CalculatedMetricsInventoryBuilder(logger).build(cja, *view),
        "segments": segs.SegmentsInventoryBuilder(logger).build(cja, *view),
    }
    # The generator writes each nested cell of these two as text, unless it runs with
    # --json-typed. The function that does so is local to it, so this repeats the step.
    encode = json.JSONEncoder(indent=2).encode

    def cell(value):
        return encode(value) if isinstance(value, (dict, list)) else value

    frames = {
        "Metrics": metrics.map(cell),
        "Dimensions": dimensions.map(cell),
        "Derived Fields": inventories["derived"].get_dataframe(),
        "Calculated Metrics": inventories["calculated"].get_dataframe(),
        "Segments": inventories["segments"].get_dataframe(),
    }
    metadata = {
        "Generated Date & timestamp and timezone": "2026-11-08 09:10:11 UTC",
        "Data View ID": view[0],
        "Data View Name": view[1],
        "Tool Version": __version__,
    }

    def coverage(status: str):
        return build_sdr_coverage(
            metrics_count=len(metrics),
            dimensions_count=len(dimensions),
            inventory_statuses=dict.fromkeys(inventories, status),
            inventory_counts={
                key: len(value.get_dataframe()) for key, value in inventories.items()
            },
        )

    # An inventory that could not be fetched has a row with a status in place of records.
    failed = dict(frames)
    for key, sheet in zip(inventories, list(frames)[2:], strict=True):
        failed[sheet] = _inventory_unavailable_frame(key, view[0])
    return {
        "cja_export": build_json_payload(frames, metadata, inventories, coverage("completed")),
        "cja_typed": build_typed_json_payload(
            data_dict=frames,
            native_frames={"Metrics": metrics, "Dimensions": dimensions},
            data_view={"id": view[0], "name": view[1]},
            metadata_dict=metadata,
            inventory_objects=inventories,
            coverage=coverage("completed"),
        ),
        "cja_failed": build_json_payload(failed, metadata, {}, coverage("failed")),
    }


def aa_contracts() -> dict[str, Node]:
    from datetime import UTC, datetime

    from aa_auto_sdr.api import models
    from aa_auto_sdr.core.version import __version__
    from aa_auto_sdr.sdr.definitions import enrich_payload
    from aa_auto_sdr.sdr.document import SdrDocument

    # aa_auto_sdr has no table of functions, so these are the ones its docs name.
    formulas = ["metric", "number", "add", "subtract", "multiply", "divide", "negate", "abs"]
    formulas += ["round", "ceil", "floor", "segment", "eq", "ne", "gt", "lt", "ge", "le", "if"]
    predicates = ["container", "and", "or", "not", "streq", "contains", "starts-with", "eq", "gt"]
    predicates += ["ends-with", "exists", "not-exists", "streq-in", "segment", "sequence"]
    document = SdrDocument(
        report_suite=models.ReportSuite("contractrsid", "Contract suite", "UTC", "USD", None),
        dimensions=[
            models.Dimension(
                id=f"variables/{name}",
                name=name.title(),
                type="string",
                category="Content",
                parent="",
                pathable=True,
                description=f"About {name}",
                tags=[f"tag-{name}"],
            )
            for name in ("page", "channel")
        ],
        metrics=[
            models.Metric(
                id=f"metrics/{name}",
                name=name.title(),
                type="int",
                category="Commerce",
                precision=0,
                segmentable=True,
                description=f"About {name}",
                tags=[f"tag-{name}"],
                data_group="Commerce",
            )
            for name in ("orders", "revenue")
        ],
        segments=[
            models.Segment(
                id=f"s_{func}",
                name=f"Name of s_{func}",
                description=f"About s_{func}",
                rsid="contractrsid",
                owner_id=9,
                definition={
                    "func": "segment",
                    "version": [1, 0, 0],
                    "container": {"func": "container", "context": "hits", "pred": _predicate(func)},
                },
                tags=[f"tag-s_{func}"],
                created=STAMP,
                modified=CHANGED,
            )
            for func in predicates
        ],
        calculated_metrics=[
            models.CalculatedMetric(
                id=f"cm_{func}",
                name=f"Name of cm_{func}",
                description=f"About cm_{func}",
                rsid="contractrsid",
                owner_id=9,
                polarity="negative",
                precision=2,
                type="decimal",
                definition={"func": "calc-metric", "version": [1, 0, 0], "formula": formula},
                tags=[f"tag-cm_{func}"],
            )
            for func, formula in [*((name, _formula(name)) for name in formulas), *_NESTED.items()]
        ],
        virtual_report_suites=[],
        classifications=[],
        captured_at=datetime(2026, 11, 8, 9, 10, 11, tzinfo=UTC),
        tool_version=__version__,
    )
    return {"aa_export": enrich_payload(document, document.to_dict())}


def _version(contract: Node) -> str:
    return str(contract.get("tool_version") or contract["metadata"]["Tool Version"])


def _write(name: str, contract: Node) -> None:
    target = CONTRACTS / f"{name}.json"
    platform, _, variant = name.partition("_")
    if variant == "export" and target.is_file():
        before = target.read_text(encoding="utf-8")
        if _version(json.loads(before)) != _version(contract):
            (CONTRACTS / f"{platform}_previous.json").write_text(before, encoding="utf-8")
            print(f"kept the export of the version before as {platform}_previous.json")
    text = json.dumps(contract, indent=1, ensure_ascii=False, allow_nan=False, default=str)
    target.write_text(text + "\n", encoding="utf-8")
    print(f"wrote {target.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("platform", choices=("cja", "aa"))
    platform = parser.parse_args().platform
    for name, contract in (cja_contracts() if platform == "cja" else aa_contracts()).items():
        _write(name, contract)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
