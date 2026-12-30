"""Published Python-side performance gate.

Renders fixtures and asserts the build-time + HTML-size budgets across all
documented tiers. CI runs this after pytest (see .github/workflows/test.yml).

  - CJA small (100 components, `generate_large_fixture.py --scale 0.083`):
    100-component budgets (build < 1s, size < 0.5MB; size < 2MB with
    Workspace usage). Required.
  - CJA medium (~500 components, `--scale 0.417`): 500-component budgets
    (build < 3s, size < 2MB). Required.
  - CJA / AA large (~1,200 / ~900 components): 1,000-component budgets
    (build < 6s, size < 4MB)
  - CJA XL (~2,000 components, generated on demand via
    `generate_large_fixture.py --scale 1.67 --output tests/fixtures/cja_snapshot_xl.json`):
    10,000-component budgets (build < 12s, size < 8MB). Required.
  - CJA and AA snapshots of 20,000 components, built in memory:
    20,000-component budgets (build < 12s, size < 16MB)

Build time is the median of 3 runs per fixture.

Browser-side budgets (initial render, filter latency) are gated separately
by scripts/perf_browser_check.py.

Run via:

    uv run python scripts/perf_check.py
"""

from __future__ import annotations

import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path

from sdr_visualizer.adapters.aa import adapt as aa_adapt
from sdr_visualizer.adapters.cja import adapt as cja_adapt
from sdr_visualizer.analysis.diff import diff_implementations
from sdr_visualizer.analysis.trend import build_trend
from sdr_visualizer.render.renderer import build_payload_with_options, render, render_payload

REPO = Path(__file__).resolve().parent.parent
CJA_LARGE = REPO / "tests" / "fixtures" / "cja_snapshot_large.json"
AA_LARGE = REPO / "tests" / "fixtures" / "aa_snapshot_large.json"

BUILD_BUDGET_S = 6.0
SIZE_BUDGET_BYTES = 4_000_000

CJA_XL = REPO / "tests" / "fixtures" / "cja_snapshot_xl.json"
XL_BUILD_BUDGET_S = 12.0
XL_SIZE_BUDGET_BYTES = 8_000_000

# The same tier at its full size, with the same budgets. Its snapshot has 9,996 components and is built in memory, just inside the
# 8,000-edge envelope with the generator's ordinary edges.
TOP_SCALE = 8.33
TOP_DENSE_EDGES = 6_900
# Six snapshots that share no component ID give 99,960 changed IDs, just inside
# the 100,000 that the trend size target covers above 2,000 components.
TOP_COMPARE_BUILD_BUDGET_S = XL_BUILD_BUDGET_S * 1.5
TOP_COMPARE_SIZE_BUDGET_BYTES = XL_SIZE_BUDGET_BYTES + 500_000

# The largest published tier: 20,000 components, with the speed targets of the
# 10,000 tier and twice its size target. The synthetic records are light, with
# about 10 JSON values each. The exporter samples in tests/contracts have 37 to 45, so
# this gate does not show how close a snapshot of this size is to MAX_SNAPSHOT_NODES.
MAX_SCALE = 50 / 3
MAX_DENSE_EDGES = 5_700
MAX_AA_SCALE = 200 / 9
MAX_BUILD_BUDGET_S = 12.0
MAX_SIZE_BUDGET_BYTES = 16_000_000
MAX_COMPARE_BUILD_BUDGET_S = MAX_BUILD_BUDGET_S * 1.5
MAX_COMPARE_SIZE_BUDGET_BYTES = MAX_SIZE_BUDGET_BYTES + 500_000
# Three snapshots that share no component ID give 80,000 changed IDs.
MAX_TREND_SERIES_LEN = 3

# Small tiers. The CSS, the JavaScript and D3 make up most of a small report,
# so these tiers show when those files grow.
CJA_SMALL = REPO / "tests" / "fixtures" / "cja_snapshot_small.json"
SMALL_BUILD_BUDGET_S = 1.0
SMALL_SIZE_BUDGET_BYTES = 500_000
# A report with Workspace usage at the 100-component tier has its own
# 2,000,000-byte limit (render/workspace_usage.py::check_artifact_size), the
# same as the 500-component tier. The report without usage keeps the
# 500,000-byte budget above.
USAGE_SMALL_SIZE_BUDGET_BYTES = 2_000_000
# Added to each synthetic project name in the small usage case. Each "<" takes
# six bytes in the HTML, so the written file is about 1,860,000 bytes. The
# renderer's size check counts each "<" in the usage data as one byte.
USAGE_SMALL_NAME_SUFFIX = "<" * 19
CJA_MEDIUM = REPO / "tests" / "fixtures" / "cja_snapshot_medium.json"
MEDIUM_BUILD_BUDGET_S = 3.0
MEDIUM_SIZE_BUDGET_BYTES = 2_000_000

# Comparative case (0.4.0): large CJA fixture vs its mutated copy.
# Budgets per the 0.4.0 spec: 1.5x the tier's build budget; the tier's
# size budget + 0.5 MB.
COMPARE_BUILD_BUDGET_S = BUILD_BUDGET_S * 1.5
COMPARE_SIZE_BUDGET_BYTES = SIZE_BUDGET_BYTES + 500_000

# Trend case (0.5.0): a 6-snapshot series derived from the large CJA fixture
# by applying the deterministic mutation iteratively, built in memory.
TREND_SERIES_LEN = 6
TREND_BUILD_BUDGET_S = TREND_SERIES_LEN * 1.0
TREND_SIZE_BUDGET_BYTES = SIZE_BUDGET_BYTES + 500_000

# Non-failing early warning for deterministic HTML size growth.
HEADROOM_WARNING_RATIO = 0.9

GENERATE = "uv run python scripts/generate_large_fixture.py"
REQUIRED_FIXTURES = [
    ("CJA_SMALL", f"{GENERATE} --scale 0.083 --output tests/fixtures/cja_snapshot_small.json"),
    ("CJA_MEDIUM", f"{GENERATE} --scale 0.417 --output tests/fixtures/cja_snapshot_medium.json"),
    ("CJA_LARGE", GENERATE),
    ("AA_LARGE", "uv run python scripts/generate_aa_large_fixture.py"),
    ("CJA_XL", f"{GENERATE} --scale 1.67 --output tests/fixtures/cja_snapshot_xl.json"),
]


def _headroom_note(label: str, size_bytes: int, budget_bytes: int) -> str | None:
    if HEADROOM_WARNING_RATIO * budget_bytes <= size_bytes < budget_bytes:
        pct = size_bytes * 100 // budget_bytes
        return f"warning: [{label}] HTML size at {pct}% of budget"
    return None


def _load_usage_fixture():
    spec = importlib.util.spec_from_file_location(
        "workspace_usage_fixture", REPO / "scripts" / "workspace_usage_fixture.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_mutate_module():
    spec = importlib.util.spec_from_file_location(
        "mutate_fixture", REPO / "scripts" / "mutate_fixture.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_generator(name: str = "generate_large_fixture"):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_snapshot


def _measure_compare(
    old_snap: dict,
    new_snap: dict,
    label: str = "CJA-compare",
    build_budget_s: float = COMPARE_BUILD_BUDGET_S,
    size_budget_bytes: int = COMPARE_SIZE_BUDGET_BYTES,
) -> tuple[list[str], str]:
    times = []
    html = ""
    for _ in range(3):
        start = time.perf_counter()
        old_impl = cja_adapt(old_snap)
        new_impl = cja_adapt(new_snap)
        payload = build_payload_with_options(new_impl)
        payload["changes"] = diff_implementations(old_impl, new_impl)
        payload["meta"]["compared_to"] = payload["changes"]["baseline"]
        html = render_payload(payload)
        times.append(time.perf_counter() - start)
    elapsed = statistics.median(times)
    size_bytes = len(html.encode("utf-8"))
    size_mb = size_bytes / 1_000_000
    msgs = [
        f"[{label}] build time: {elapsed:.2f}s   (budget {build_budget_s}s, median of 3)",
        f"[{label}] HTML size : {size_mb:.2f}MB  (budget {size_budget_bytes / 1_000_000:g}MB)",
    ]
    if note := _headroom_note(label, size_bytes, size_budget_bytes):
        msgs.append(note)
    failures = []
    if elapsed >= build_budget_s:
        failures.append(f"{label} build time {elapsed:.2f}s over budget {build_budget_s}s")
    if size_bytes >= size_budget_bytes:
        failures.append(
            f"{label} HTML size {size_mb:.2f}MB over budget {size_budget_bytes / 1_000_000:g}MB"
        )
    return failures, "\n".join(msgs)


def _measure_trend(base_snap: dict, mutate) -> tuple[list[str], str]:
    series = [base_snap]
    for _ in range(TREND_SERIES_LEN - 1):
        series.append(mutate(series[-1]))
    return _measure_series(series, "CJA-trend", TREND_BUILD_BUDGET_S, TREND_SIZE_BUDGET_BYTES)


def _measure_series(
    series: list[dict], label: str, build_budget_s: float, size_budget_bytes: int
) -> tuple[list[str], str]:
    times = []
    html = ""
    for _ in range(3):
        start = time.perf_counter()
        impls = [cja_adapt(s) for s in series]
        trend = build_trend(impls, capped=False)
        payload = build_payload_with_options(impls[-1])
        payload["trend"] = trend
        html = render_payload(payload)
        times.append(time.perf_counter() - start)
    elapsed = statistics.median(times)
    size_bytes = len(html.encode("utf-8"))
    size_mb = size_bytes / 1_000_000
    msgs = [
        f"[{label}] build time: {elapsed:.2f}s   (budget {build_budget_s}s, "
        f"median of 3, {len(series)} snapshots)",
        f"[{label}] HTML size : {size_mb:.2f}MB  (budget {size_budget_bytes / 1_000_000:g}MB)",
    ]
    if note := _headroom_note(label, size_bytes, size_budget_bytes):
        msgs.append(note)
    failures = []
    if elapsed >= build_budget_s:
        failures.append(f"{label} build time {elapsed:.2f}s over budget {build_budget_s}s")
    if size_bytes >= size_budget_bytes:
        failures.append(
            f"{label} HTML size {size_mb:.2f}MB over budget {size_budget_bytes / 1_000_000:g}MB"
        )
    return failures, "\n".join(msgs)


def _measure(
    label: str,
    snap: dict,
    adapt,
    build_budget_s: float = BUILD_BUDGET_S,
    size_budget_bytes: int = SIZE_BUDGET_BYTES,
    usage: bytes | None = None,
) -> tuple[list[str], str]:
    times = []
    html = ""
    for _ in range(3):
        start = time.perf_counter()
        impl = adapt(snap)
        if usage is not None:
            _load_usage_fixture().attach_usage(impl, usage)
        html = render(impl)
        times.append(time.perf_counter() - start)
    elapsed = statistics.median(times)
    size_bytes = len(html.encode("utf-8"))
    size_mb = size_bytes / 1_000_000

    msgs = [
        f"[{label}] build time: {elapsed:.2f}s   (budget {build_budget_s}s, median of 3)",
        f"[{label}] HTML size : {size_mb:.2f}MB  (budget {size_budget_bytes / 1_000_000:g}MB)",
    ]
    if note := _headroom_note(label, size_bytes, size_budget_bytes):
        msgs.append(note)
    failures = []
    if elapsed >= build_budget_s:
        failures.append(f"[{label}] build time {elapsed:.2f}s >= {build_budget_s}s budget")
    if size_bytes >= size_budget_bytes:
        failures.append(
            f"[{label}] HTML size {size_mb:.2f}MB >= {size_budget_bytes / 1_000_000:g}MB budget"
        )
    return failures, "\n".join(msgs)


def main() -> int:
    missing = [
        (globals()[name], command)
        for name, command in REQUIRED_FIXTURES
        if not globals()[name].exists()
    ]
    for fixture, command in missing:
        print(
            f"sdr-visualizer: fixture {fixture} missing; run `{command}` first.",
            file=sys.stderr,
        )
    if missing:
        return 2

    cja_snap = json.loads(CJA_LARGE.read_text(encoding="utf-8"))
    aa_snap = json.loads(AA_LARGE.read_text(encoding="utf-8"))

    small_failures: list[str] = []
    for path, label, build_b, size_b in [
        (CJA_SMALL, "CJA-100", SMALL_BUILD_BUDGET_S, SMALL_SIZE_BUDGET_BYTES),
        (CJA_MEDIUM, "CJA-500", MEDIUM_BUILD_BUDGET_S, MEDIUM_SIZE_BUDGET_BYTES),
    ]:
        snap = json.loads(path.read_text(encoding="utf-8"))
        tier_failures, tier_report = _measure(label, snap, cja_adapt, build_b, size_b)
        small_failures += tier_failures
        print(tier_report)

    cja_failures, cja_report = _measure("CJA", cja_snap, cja_adapt)
    print(cja_report)
    aa_failures, aa_report = _measure("AA", aa_snap, aa_adapt)
    print(aa_report)

    # The generator also retains ~100 ordinary segment/calc edges; keep the
    # total just inside the documented 8,000-edge envelope.
    dense_snap = _load_generator()(scale=5 / 6, dense_graph_edges=7_800)
    dense_failures, dense_report = _measure("CJA-dense", dense_snap, cja_adapt)
    print(dense_report)

    mutate_module = _load_mutate_module()
    mutate = mutate_module.mutate

    compare_failures, compare_report = _measure_compare(mutate(cja_snap), cja_snap)
    print(compare_report)

    trend_failures, trend_report = _measure_trend(cja_snap, mutate)
    print(trend_report)

    xl_snap = json.loads(CJA_XL.read_text(encoding="utf-8"))
    xl_failures, xl_report = _measure(
        "CJA-XL", xl_snap, cja_adapt, XL_BUILD_BUDGET_S, XL_SIZE_BUDGET_BYTES
    )
    print(xl_report)

    top_snap = _load_generator()(scale=TOP_SCALE, dense_graph_edges=TOP_DENSE_EDGES)
    top_series = mutate_module.high_churn_series(top_snap, count=TREND_SERIES_LEN)
    top_failures = []
    for errors, report in (
        _measure("CJA-10000", top_snap, cja_adapt, XL_BUILD_BUDGET_S, XL_SIZE_BUDGET_BYTES),
        _measure_compare(
            top_series[0],
            top_series[1],
            "CJA-10000-compare",
            TOP_COMPARE_BUILD_BUDGET_S,
            TOP_COMPARE_SIZE_BUDGET_BYTES,
        ),
        _measure_series(
            top_series, "CJA-10000-trend", XL_BUILD_BUDGET_S, TOP_COMPARE_SIZE_BUDGET_BYTES
        ),
    ):
        top_failures += errors
        print(report)

    usage_fixture = _load_usage_fixture()
    max_snap = _load_generator()(scale=MAX_SCALE, dense_graph_edges=MAX_DENSE_EDGES)
    max_series = mutate_module.high_churn_series(max_snap, count=MAX_TREND_SERIES_LEN)
    max_aa_snap = _load_generator("generate_aa_large_fixture")(scale=MAX_AA_SCALE)
    max_usage = usage_fixture.usage_json(cja_adapt(max_snap), project_count=10_000, pad_input=True)
    max_failures = []
    for errors, report in (
        _measure("CJA-20000", max_snap, cja_adapt, MAX_BUILD_BUDGET_S, MAX_SIZE_BUDGET_BYTES),
        _measure("AA-20000", max_aa_snap, aa_adapt, MAX_BUILD_BUDGET_S, MAX_SIZE_BUDGET_BYTES),
        _measure(
            "CJA-20000-usage",
            max_snap,
            cja_adapt,
            MAX_BUILD_BUDGET_S,
            MAX_SIZE_BUDGET_BYTES,
            usage=max_usage,
        ),
        _measure_compare(
            max_series[0],
            max_series[1],
            "CJA-20000-compare",
            MAX_COMPARE_BUILD_BUDGET_S,
            MAX_COMPARE_SIZE_BUDGET_BYTES,
        ),
        _measure_series(
            max_series, "CJA-20000-trend", MAX_BUILD_BUDGET_S, MAX_COMPARE_SIZE_BUDGET_BYTES
        ),
    ):
        max_failures += errors
        print(report)

    # Preserve every original gate, then repeat its tier with bounded evidence.
    # The small file is written at about 1,860,000 bytes, close to 2,000,000.
    usage_failures = []
    for path, adapter, build_b, size_b, suffix in [
        (
            CJA_SMALL,
            cja_adapt,
            SMALL_BUILD_BUDGET_S,
            USAGE_SMALL_SIZE_BUDGET_BYTES,
            USAGE_SMALL_NAME_SUFFIX,
        ),
        (CJA_MEDIUM, cja_adapt, MEDIUM_BUILD_BUDGET_S, MEDIUM_SIZE_BUDGET_BYTES, ""),
        (CJA_LARGE, cja_adapt, BUILD_BUDGET_S, SIZE_BUDGET_BYTES, ""),
        (AA_LARGE, aa_adapt, BUILD_BUDGET_S, SIZE_BUDGET_BYTES, ""),
        (CJA_XL, cja_adapt, XL_BUILD_BUDGET_S, XL_SIZE_BUDGET_BYTES, ""),
    ]:
        snap = json.loads(path.read_text(encoding="utf-8"))
        encoded = usage_fixture.usage_json(
            adapter(snap), project_count=10_000, pad_input=True, name_suffix=suffix
        )
        errors, report = _measure(
            f"{path.stem}-usage", snap, adapter, build_b, size_b, usage=encoded
        )
        usage_failures += errors
        print(report)
    repeated = usage_fixture.usage_json(
        cja_adapt(cja_snap), project_count=20, component_count=500, pad_input=True
    )
    errors, report = _measure("CJA-usage-repeated", cja_snap, cja_adapt, usage=repeated)
    usage_failures += errors
    print(report)
    # 2,000 components with a result each bring the usage close to its 3 MiB cap.
    every = usage_fixture.every_component_json(cja_adapt(xl_snap))
    errors, report = _measure(
        "CJA-XL-usage-every-component",
        xl_snap,
        cja_adapt,
        XL_BUILD_BUDGET_S,
        XL_SIZE_BUDGET_BYTES,
        usage=every,
    )
    usage_failures += errors
    print(report)

    failed = [
        *usage_failures,
        *small_failures,
        *cja_failures,
        *aa_failures,
        *dense_failures,
        *compare_failures,
        *trend_failures,
        *xl_failures,
        *top_failures,
        *max_failures,
    ]
    if failed:
        for msg in failed:
            print(f"FAIL: {msg}", file=sys.stderr)
        return 1

    print("OK: all budgets met")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
