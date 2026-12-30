"""Browser-side performance gate for the published budgets.

Measures the budgets Python can't: initial render time, cold/warm
filter/search latency, and the main-thread block when entering the graph
view, in real Chromium via Playwright. All declared tier fixtures are
required. The gate also exercises a disjoint-ID comparison, a 60-snapshot
high-churn trend, and a ~1,000-node/~8,000-edge graph.

Setup + run:

    uv sync --group browser
    uv run playwright install chromium
    uv run python scripts/perf_browser_check.py

Generate the small, medium, and XL fixtures with the commands in
``docs/RELEASING.md`` before running the gate locally.
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parent.parent


class BrowserFixture(NamedTuple):
    path: Path
    adapter: str
    expected_components: int
    render_budget_ms: float
    filter_budget_ms: float
    expect_opt_in: bool


# The 1,200/900-component fixtures are asserted against the published
# 1,000-component budgets (like the Python gate); the 2,004-component fixture
# generated at scale 1.67 is asserted against the 10,000-component budgets, as is a
# snapshot of 9,996 components that main() builds in memory. main() also builds the
# CJA and AA snapshots of the 20,000-component tier.
FIXTURES = [
    BrowserFixture(
        REPO / "tests" / "fixtures" / "cja_snapshot_small.json",
        "cja",
        100,
        200.0,
        50.0,
        False,
    ),
    BrowserFixture(
        REPO / "tests" / "fixtures" / "cja_snapshot_medium.json",
        "cja",
        500,
        500.0,
        100.0,
        False,
    ),
    BrowserFixture(
        REPO / "tests" / "fixtures" / "cja_snapshot_large.json",
        "cja",
        1200,
        1000.0,
        150.0,
        True,
    ),
    BrowserFixture(
        REPO / "tests" / "fixtures" / "aa_snapshot_large.json",
        "aa",
        900,
        1000.0,
        150.0,
        False,
    ),
    BrowserFixture(
        REPO / "tests" / "fixtures" / "cja_snapshot_xl.json",
        "cja",
        2004,
        2000.0,
        300.0,
        True,
    ),
]

# Main-thread block when entering the graph view: DOM build + time-boxed
# warm-up (self-limits at ~150ms) + a forced style/layout flush of the
# inserted SVG subtree, so the budget covers the full freeze a user feels,
# not just script time. Both large fixtures exceed the 1,000-node threshold,
# so this times the opt-in "Render anyway" path — the worst case (the gate
# fails if that assumption ever stops holding). Generous against CI noise;
# the failure mode it guards (unbounded synchronous warm-up) measured
# 800ms+ at 2k nodes locally. Above 5,000 nodes there is no warm-up: the layout
# starts after the first paint, so its steps are timed on their own. The median of
# the next frames has the same limit on a pause. The slowest one, which can hold the
# first paint of the whole graph, has twice that.
GRAPH_INIT_BUDGET_MS = 700.0
GRAPH_LAYOUT_FRAMES = 5
GRAPH_SLOWEST_FRAME_MS = 2 * GRAPH_INIT_BUDGET_MS
# The largest graph that still has a warm-up (WARM_MAX_NODES in visualizer.js).
WARM_GRAPH_SCALE = 25 / 6
WARM_GRAPH_NODES = 5_000
# Alternate queries so every sample changes the result set and invalidates
# the rendered rows. The first sample is reported separately as cold work.
FILTER_QUERIES = ("dimension 00", "metric 00")
FILTER_WARM_RUNS = 5
# FILTER_QUERIES match at most 198 rows. These match thousands and share none of the rows
# they show, so each search draws a full page of new rows. "dimension" comes first:
# none of its rows is on the first page, so the browser has no HTML for them yet and
# the search also pays to build it. That is the slowest search there is.
BROAD_FILTER_QUERIES = ("dimension", "metric")
BROAD_FILTER_NEW_ROWS = 1_000


class LargestCase(NamedTuple):
    label: str
    adapter: str
    scale: float
    dense_graph_edges: int
    expected_components: int
    minimum_graph_edges: int
    render_budget_ms: float
    filter_budget_ms: float


# The largest published tier, built in memory on each platform.
LARGEST_CASES = [
    LargestCase("cja-20000", "cja", 50 / 3, 5_700, 20_000, 7_700, 2000.0, 300.0),
    LargestCase("aa-20000", "aa", 200 / 9, 0, 20_000, 2_000, 2000.0, 300.0),
]


def _missing_required_fixtures(fixtures: list[BrowserFixture]) -> list[Path]:
    return [case.path for case in fixtures if not case.path.is_file()]


def _component_count(implementation) -> int:
    return sum(
        len(items)
        for items in (
            implementation.metrics,
            implementation.dimensions,
            implementation.derived_fields,
            implementation.segments,
            implementation.calculated_metrics,
        )
    )


def _component_count_mismatch(case: BrowserFixture, implementation) -> str | None:
    component_count = _component_count(implementation)
    if component_count == case.expected_components:
        return None
    return (
        f"[{case.path.stem}] fixture has {component_count} components; "
        f"expected exactly {case.expected_components}"
    )


def _check(
    page,
    html_path: Path,
    label: str,
    render_budget_ms: float,
    filter_budget_ms: float,
    expect_opt_in: bool,
    minimum_graph_edges: int = 0,
) -> list[str]:
    start = time.perf_counter()
    page.goto(html_path.as_uri())
    page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    render_ms = (time.perf_counter() - start) * 1000.0

    if not page.evaluate("typeof window.__sdrPerf !== 'undefined'"):
        return [f"[{label}] __sdrPerf missing - client JS failed to initialize"]

    cold_filter_ms = page.evaluate(
        "(query) => window.__sdrPerf.timeFilter(query)", FILTER_QUERIES[0]
    )
    warm_samples = [
        page.evaluate(
            "(query) => window.__sdrPerf.timeFilter(query)",
            FILTER_QUERIES[(index + 1) % len(FILTER_QUERIES)],
        )
        for index in range(FILTER_WARM_RUNS)
    ]
    warm_filter_ms = statistics.median(warm_samples)

    graph = page.evaluate(
        """async (count) => {
          const t0 = performance.now();
          document.querySelector('.view-button[data-view="graph"]').click();
          // No null guard: the template always emits #graph-degraded, and a
          // missing element should throw here (the real cause) rather than
          // surface as a misleading wrong-path failure.
          const degraded = document.getElementById('graph-degraded');
          const optIn = !degraded.hidden;
          if (optIn) document.getElementById('graph-render-anyway').click();
          // Force style/layout of the freshly inserted SVG subtree — without
          // this the measurement stops at script time and misses the deferred
          // layout block (still excludes paint/raster).
          document.getElementById('graph-canvas').getBoundingClientRect();
          const drawn = performance.now();
          // Watch the next frames from here, so that no work falls between two
          // measurements. The layout of a large graph starts after the first one.
          const node = document.querySelector('#graph-canvas g.graph-node');
          const place = () => node && node.getAttribute('transform');
          // The time at which the next frame starts, and where the node is at its end: a
          // resize observer reports after all frame callbacks and before the paint.
          const frame = () => new Promise((resolve, reject) => {
            const late = setTimeout(() => reject(new Error('no frame for 30 seconds')), 30000);
            requestAnimationFrame(start => {
              new ResizeObserver((_, observer) => {
                observer.disconnect();
                clearTimeout(late);
                resolve({start, at: place()});
              }).observe(document.body);
            });
          });
          let before = place();
          let current = await frame();
          // The browser can date the first frame before the end of the work above, which
          // is in "ms" already.
          current.start = Math.max(current.start, drawn);
          let slowest = current.start - drawn;
          const steps = [];
          // Only a frame that moves the nodes ran a layout step. Wait for the first
          // one, and then take each frame, so that a layout that stops is found.
          for (let waited = 0; steps.length < count && waited < 20;) {
            const next = await frame();
            const took = next.start - current.start;
            slowest = Math.max(slowest, took);
            if (current.at !== before) steps.push(took);
            else if (steps.length) break;
            else waited++;
            before = current.at;
            current = next;
          }
          const typical = steps.slice().sort((a, b) => a - b)[Math.floor(steps.length / 2)] || 0;
          return {ms: drawn - t0, optIn, typical, slowest, steps: steps.length};
        }""",
        GRAPH_LAYOUT_FRAMES,
    )
    graph_init_ms = graph["ms"]
    layout_ms = graph["typical"]
    nodes_drawn = page.evaluate("document.querySelectorAll('#graph-canvas g.graph-node').length")
    edges_drawn = page.evaluate("document.querySelectorAll('#graph-canvas line.graph-edge').length")

    print(f"[{label}] initial render: {render_ms:.0f}ms  (budget {render_budget_ms:.0f}ms)")
    print(
        f"[{label}] cold/warm filter: {cold_filter_ms:.1f}ms / {warm_filter_ms:.1f}ms "
        f"(budget {filter_budget_ms:.0f}ms, warm median of {FILTER_WARM_RUNS})"
    )
    print(
        f"[{label}] graph init block: {graph_init_ms:.0f}ms "
        f"(budget {GRAPH_INIT_BUDGET_MS:.0f}ms, {nodes_drawn} nodes, {edges_drawn} edges)"
    )
    print(
        f"[{label}] graph layout step: {layout_ms:.0f}ms "
        f"(budget {GRAPH_INIT_BUDGET_MS:.0f}ms, median of {graph['steps']} frames), "
        f"slowest {graph['slowest']:.0f}ms (budget {GRAPH_SLOWEST_FRAME_MS:.0f}ms)"
    )
    failures = []
    if render_ms >= render_budget_ms:
        failures.append(f"[{label}] initial render {render_ms:.0f}ms >= {render_budget_ms:.0f}ms")
    if cold_filter_ms >= filter_budget_ms:
        failures.append(
            f"[{label}] cold filter latency {cold_filter_ms:.1f}ms >= {filter_budget_ms:.0f}ms"
        )
    if warm_filter_ms >= filter_budget_ms:
        failures.append(
            f"[{label}] warm filter latency {warm_filter_ms:.1f}ms >= {filter_budget_ms:.0f}ms"
        )
    if graph_init_ms > GRAPH_INIT_BUDGET_MS:
        failures.append(
            f"[{label}] graph init block {graph_init_ms:.0f}ms > {GRAPH_INIT_BUDGET_MS:.0f}ms"
        )
    if layout_ms > GRAPH_INIT_BUDGET_MS:
        failures.append(
            f"[{label}] graph layout step {layout_ms:.0f}ms > {GRAPH_INIT_BUDGET_MS:.0f}ms"
        )
    if graph["slowest"] > GRAPH_SLOWEST_FRAME_MS:
        failures.append(
            f"[{label}] slowest graph frame {graph['slowest']:.0f}ms > {GRAPH_SLOWEST_FRAME_MS:.0f}ms"
        )
    if nodes_drawn > WARM_GRAPH_NODES and graph["steps"] < GRAPH_LAYOUT_FRAMES:
        failures.append(
            f"[{label}] the graph layout ran {graph['steps']} of {GRAPH_LAYOUT_FRAMES} "
            "steps after the first paint"
        )
    if graph["optIn"] != expect_opt_in:
        if expect_opt_in:
            failures.append(
                f"[{label}] graph rendered without the Render-anyway gate - the fixture no "
                f"longer exceeds the node threshold, so the budget measured the wrong (cheap) path"
            )
        else:
            failures.append(
                f"[{label}] graph unexpectedly hit the Render-anyway gate - the fixture grew "
                f"past the node threshold; its budgets no longer measure the intended tier"
            )
    if nodes_drawn == 0:
        failures.append(f"[{label}] graph view drew 0 nodes - graph init failed")
    if edges_drawn < minimum_graph_edges:
        failures.append(
            f"[{label}] graph drew {edges_drawn} edges; expected at least {minimum_graph_edges}"
        )
    return failures


def _check_broad_filter(page, html_path: Path, label: str, budget_ms: float) -> list[str]:
    """Time searches that replace every catalog row on screen."""
    page.goto(html_path.as_uri())
    page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    samples = page.evaluate(
        """async (queries) => {
          const shown = () => new Set(Array.from(
            document.querySelectorAll('#catalog-body tr[data-id]'),
            (row) => JSON.stringify([row.dataset.type, row.dataset.id])
          ));
          const samples = [];
          for (const query of queries) {
            const before = shown();
            const ms = await window.__sdrPerf.timeFilter(query);
            const newRows = Array.from(shown()).filter((row) => !before.has(row)).length;
            samples.push({query, ms, newRows});
          }
          return samples;
        }""",
        list(BROAD_FILTER_QUERIES),
    )
    slowest = max(sample["ms"] for sample in samples)
    fewest = min(sample["newRows"] for sample in samples)
    print(
        f"[{label}] broad filter: {slowest:.1f}ms "
        f"(budget {budget_ms:.0f}ms, slowest of {len(samples)}, at least {fewest} new rows)"
    )
    failures = []
    if slowest >= budget_ms:
        failures.append(f"[{label}] broad filter latency {slowest:.1f}ms >= {budget_ms:.0f}ms")
    if fewest < BROAD_FILTER_NEW_ROWS:
        failures.append(
            f"[{label}] a broad search drew {fewest} new rows; expected at least "
            f"{BROAD_FILTER_NEW_ROWS}, so it measured a cheaper search"
        )
    return failures


def _check_compare(
    page, html_path: Path, label: str = "cja-compare", budget_ms: float = 1000.0
) -> list[str]:
    """Comparative report: initial render within the budget of its tier,
    while the high-churn Changes DOM stays lazy and batch-bounded."""
    start = time.perf_counter()
    page.goto(html_path.as_uri())
    page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    render_ms = (time.perf_counter() - start) * 1000
    eager_rows = page.evaluate("document.querySelectorAll('#changes-body .change-row').length")
    page.click('.view-button[data-view="changes"]')
    page.evaluate("document.getElementById('changes-body').getBoundingClientRect()")
    first_rows = page.evaluate("document.querySelectorAll('#changes-body .change-row').length")
    if page.locator("#changes-show-next").count():
        page.click("#changes-show-next")
    second_rows = page.evaluate("document.querySelectorAll('#changes-body .change-row').length")
    print(
        f"[{label}] initial render: {render_ms:.0f}ms  "
        f"(budget {budget_ms:.0f}ms, eager/first/second rows {eager_rows}/{first_rows}/{second_rows})"
    )
    failures = []
    if render_ms >= budget_ms:
        failures.append(f"[{label}] initial render {render_ms:.0f}ms >= {budget_ms:.0f}ms")
    if eager_rows != 0:
        failures.append(f"[{label}] eagerly rendered {eager_rows} Changes rows")
    if not 0 < first_rows <= 250:
        failures.append(f"[{label}] first Changes batch has {first_rows} rows; expected 1..250")
    if not first_rows <= second_rows <= 500:
        failures.append(f"[{label}] second Changes batch has {second_rows} rows; expected <=500")
    return failures


def _check_trend(
    page,
    html_path: Path,
    label: str = "cja-trend",
    budget_ms: float = 1000.0,
    intervals: int = 59,
) -> list[str]:
    """Trend report: initial render within the budget of its tier, with
    lazy interval summaries and batched IDs after expansion."""
    start = time.perf_counter()
    page.goto(html_path.as_uri())
    page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    render_ms = (time.perf_counter() - start) * 1000
    charts = page.evaluate("document.querySelectorAll('#trend-view svg.sparkline').length")
    eager_rows = page.evaluate(
        "document.querySelectorAll('#trend-log details.trend-interval').length"
    )
    page.click('.view-button[data-view="trend"]')
    rows = page.evaluate("document.querySelectorAll('#trend-log details.trend-interval').length")
    eager_ids = page.evaluate("document.querySelectorAll('#trend-log .trend-id').length")
    page.click("#trend-log details.trend-interval:first-child summary")
    first_ids = page.evaluate(
        "document.querySelectorAll('#trend-log details.trend-interval:first-child .trend-id').length"
    )
    print(
        f"[{label}] initial render: {render_ms:.0f}ms  "
        f"(budget {budget_ms:.0f}ms, {charts} charts, {eager_rows}/{rows} eager/lazy intervals, "
        f"{first_ids} first-expansion IDs)"
    )
    failures = []
    if render_ms >= budget_ms:
        failures.append(f"[{label}] initial render {render_ms:.0f}ms >= {budget_ms:.0f}ms")
    if charts == 0:
        failures.append(f"[{label}] no sparkline charts rendered - trend path is dead")
    if eager_rows != 0:
        failures.append(f"[{label}] eagerly rendered {eager_rows} interval rows")
    if rows != intervals:
        failures.append(f"[{label}] rendered {rows} interval summaries; expected {intervals}")
    if eager_ids != 0:
        failures.append(f"[{label}] eagerly rendered {eager_ids} identifier chips")
    if not 0 < first_ids <= 300:
        failures.append(
            f"[{label}] first expansion rendered {first_ids} IDs; expected a bounded batch"
        )
    return failures


WORKSPACE_INTERACTION_BUDGET_MS = 100.0


def _workspace_failures(label: str, measured: dict, project_count: int) -> list[str]:
    failures = []
    if measured["eager"] != 0:
        failures.append(f"[{label}] eagerly rendered Workspace project rows")
    if measured["total"] != project_count:
        failures.append(f"[{label}] embedded project evidence was truncated")
    for phase in ("first", "second"):
        if measured[phase] != 50:
            failures.append(
                f"[{label}] {phase} project page has {measured[phase]} rows; expected 50"
            )
    if (
        measured["firstRange"] != f"Showing 1–50 of {project_count}"
        or measured["secondRange"] != f"Showing 51–100 of {project_count}"
    ):
        failures.append(f"[{label}] page replacement did not advance the project range")
    for field, action in (("openMs", "first open"), ("pageMs", "page replacement")):
        if measured[field] >= WORKSPACE_INTERACTION_BUDGET_MS:
            failures.append(f"[{label}] Workspace {action} {measured[field]:.1f}ms >= 100ms")
    return failures


def _check_workspace(page, html_path: Path, label: str, project_count: int) -> list[str]:
    """Measure synchronous open and replacement including forced style/layout."""
    page.goto(html_path.as_uri())
    page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    measured = page.evaluate(
        """async () => {
          const evidence = JSON.parse(document.getElementById('sdr-data').textContent)
            .workspace_usage.evidence;
          const record = evidence.results[0];
          const eager = document.querySelectorAll('.workspace-project').length;
          // Filtering settles on animation frames. Await it before locating
          // entries beyond the initial 1,000 rows; opening remains cold.
          await window.__sdrPerf.timeFilter(record.component.id);
          const row = Array.from(document.querySelectorAll('#catalog-body tr'))
            .find(item => item.dataset.id === record.component.id);
          if (!row) throw new Error('Workspace fixture component is not in catalog');
          const start = performance.now();
          row.click();
          document.getElementById('detail-body').getBoundingClientRect();
          const openMs = performance.now() - start;
          const first = document.querySelectorAll('.workspace-project').length;
          const firstRange = document.querySelector('.workspace-page-status').textContent;
          const pageStart = performance.now();
          document.querySelector('[data-workspace-page="next"]').click();
          document.getElementById('detail-body').getBoundingClientRect();
          const pageMs = performance.now() - pageStart;
          return {eager, total: record.projects.length, first, openMs, pageMs,
            second: document.querySelectorAll('.workspace-project').length,
            firstRange, secondRange: document.querySelector('.workspace-page-status').textContent};
        }"""
    )
    print(
        f"[{label}] Workspace open/page: {measured['openMs']:.1f}/{measured['pageMs']:.1f}ms "
        f"(budget 100ms each, {measured['total']} embedded projects, "
        f"{measured['first']}/{measured['second']} DOM rows)"
    )
    return _workspace_failures(label, measured, project_count)


def main() -> int:
    missing = _missing_required_fixtures(FIXTURES)
    if missing:
        for path in missing:
            print(
                f"FAIL: required browser performance fixture is missing: {path.name}",
                file=sys.stderr,
            )
        return 1

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "playwright not installed; run `uv sync --group browser` "
            "and `uv run playwright install chromium`",
            file=sys.stderr,
        )
        return 2

    import importlib.util

    from sdr_visualizer.adapters.aa import adapt as aa_adapt
    from sdr_visualizer.adapters.cja import adapt as cja_adapt
    from sdr_visualizer.analysis.diff import diff_implementations
    from sdr_visualizer.analysis.trend import build_trend
    from sdr_visualizer.render.renderer import build_payload_with_options, render, render_payload

    spec = importlib.util.spec_from_file_location(
        "mutate_fixture", REPO / "scripts" / "mutate_fixture.py"
    )
    mutate_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mutate_module)
    disjoint_ids = mutate_module.disjoint_ids
    high_churn_series = mutate_module.high_churn_series

    generator_spec = importlib.util.spec_from_file_location(
        "generate_large_fixture", REPO / "scripts" / "generate_large_fixture.py"
    )
    generator_module = importlib.util.module_from_spec(generator_spec)
    generator_spec.loader.exec_module(generator_module)

    aa_generator_spec = importlib.util.spec_from_file_location(
        "generate_aa_large_fixture", REPO / "scripts" / "generate_aa_large_fixture.py"
    )
    aa_generator_module = importlib.util.module_from_spec(aa_generator_spec)
    aa_generator_spec.loader.exec_module(aa_generator_module)

    usage_spec = importlib.util.spec_from_file_location(
        "workspace_usage_fixture", REPO / "scripts" / "workspace_usage_fixture.py"
    )
    usage_fixture = importlib.util.module_from_spec(usage_spec)
    usage_spec.loader.exec_module(usage_fixture)

    adapters = {"cja": cja_adapt, "aa": aa_adapt}

    failures: list[str] = []
    checked = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(f"{Path(page.url).name}: {error}"))
        with tempfile.TemporaryDirectory() as tmp:
            warmed_up = False
            for case in FIXTURES:
                snap = json.loads(case.path.read_text(encoding="utf-8"))
                implementation = adapters[case.adapter](snap)
                mismatch = _component_count_mismatch(case, implementation)
                if mismatch:
                    failures.append(mismatch)
                html_path = Path(tmp) / f"{case.path.stem}.html"
                html_path.write_text(render(implementation), encoding="utf-8")
                if not warmed_up:
                    # Untimed warm-up load. Every report embeds the same
                    # JavaScript and D3, so V8 reuses its compiled code from
                    # the second report on. Without this, only the first
                    # fixture pays that one-time compile (~60-80ms on CI)
                    # and its budget measures a different thing from the rest.
                    page.goto(html_path.as_uri())
                    page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
                    warmed_up = True
                failures += _check(
                    page,
                    html_path,
                    case.path.stem,
                    case.render_budget_ms,
                    case.filter_budget_ms,
                    case.expect_opt_in,
                )
                checked += 1

                project_count = 10_000
                # Each "<" takes six bytes in the HTML, so the 100-component
                # file is written at about 1,860,000 bytes.
                suffix = "<" * 19 if case.expected_components == 100 else ""
                encoded = usage_fixture.usage_json(
                    implementation, project_count=project_count, name_suffix=suffix
                )
                usage_fixture.attach_usage(implementation, encoded)
                usage_path = Path(tmp) / f"{case.path.stem}-usage.html"
                usage_path.write_text(render(implementation), encoding="utf-8")
                failures += _check(
                    page,
                    usage_path,
                    f"{case.path.stem}-usage",
                    case.render_budget_ms,
                    case.filter_budget_ms,
                    case.expect_opt_in,
                )
                failures += _check_workspace(
                    page, usage_path, f"{case.path.stem}-usage", project_count
                )
                checked += 1

                if case.expected_components >= 2_000:
                    # A result for every component, close to the usage cap.
                    encoded = usage_fixture.every_component_json(implementation)
                    usage_fixture.attach_usage(implementation, encoded)
                    usage_path.write_text(render(implementation), encoding="utf-8")
                    failures += _check(
                        page,
                        usage_path,
                        f"{case.path.stem}-usage-every-component",
                        case.render_budget_ms,
                        case.filter_budget_ms,
                        case.expect_opt_in,
                    )
                    checked += 1

            large = REPO / "tests" / "fixtures" / "cja_snapshot_large.json"
            xl = REPO / "tests" / "fixtures" / "cja_snapshot_xl.json"
            compare_fixture = xl if xl.exists() else large
            if compare_fixture.exists():
                compare_snap = json.loads(compare_fixture.read_text(encoding="utf-8"))
                old_impl = adapters["cja"](disjoint_ids(compare_snap, namespace="compare-old"))
                new_impl = adapters["cja"](compare_snap)
                payload = build_payload_with_options(new_impl)
                payload["changes"] = diff_implementations(old_impl, new_impl)
                payload["meta"]["compared_to"] = payload["changes"]["baseline"]
                compare_path = Path(tmp) / "cja_compare.html"
                compare_path.write_text(render_payload(payload), encoding="utf-8")
                failures += _check_compare(page, compare_path)
                checked += 1

            if large.exists():
                large_snap = json.loads(large.read_text(encoding="utf-8"))
                series = high_churn_series(large_snap, count=60)
                impls = [
                    adapters["cja"](snapshot, source=f"high_churn_{index:02d}.json")
                    for index, snapshot in enumerate(series)
                ]
                trend_payload = build_payload_with_options(impls[-1])
                trend_payload["trend"] = build_trend(impls, capped=False)
                trend_path = Path(tmp) / "cja_trend.html"
                trend_path.write_text(render_payload(trend_payload), encoding="utf-8")
                failures += _check_trend(page, trend_path)
                checked += 1

            dense_snap = generator_module.build_snapshot(
                scale=5 / 6,
                # The generator also retains ~100 ordinary segment/calc edges;
                # keep the total just inside the documented 8,000-edge envelope.
                dense_graph_edges=7_800,
            )
            dense_path = Path(tmp) / "cja_dense_graph.html"
            dense_path.write_text(render(adapters["cja"](dense_snap)), encoding="utf-8")
            failures += _check(
                page,
                dense_path,
                "cja-dense-graph",
                1000.0,
                150.0,
                False,
                minimum_graph_edges=7_800,
            )
            checked += 1

            # The largest graph with a warm-up, which runs before the first paint.
            warm_path = Path(tmp) / "cja_warm.html"
            warm_snap = generator_module.build_snapshot(
                scale=WARM_GRAPH_SCALE, dense_graph_edges=7_200
            )
            warm_path.write_text(render(adapters["cja"](warm_snap)), encoding="utf-8")
            failures += _check(
                page, warm_path, "cja-5000", 2000.0, 300.0, True, minimum_graph_edges=7_500
            )
            warm_nodes = page.evaluate("document.querySelectorAll('g.graph-node').length")
            if warm_nodes != WARM_GRAPH_NODES:
                failures.append(f"[cja-5000] drew {warm_nodes} nodes, not {WARM_GRAPH_NODES}")
            checked += 1

            # The 10,000-component tier at its full size: 9,996 components, close to the edge
            # envelope, with a comparison and a trend that share no component ID.
            top_snap = generator_module.build_snapshot(scale=8.33, dense_graph_edges=6_900)
            top_path = Path(tmp) / "cja_top.html"
            top_path.write_text(render(adapters["cja"](top_snap)), encoding="utf-8")
            failures += _check(
                page,
                top_path,
                "cja-10000",
                2000.0,
                300.0,
                True,
                minimum_graph_edges=7_800,
            )
            failures += _check_broad_filter(page, top_path, "cja-10000", 300.0)
            checked += 1
            top_impls = [
                adapters["cja"](snapshot, source=f"top_{index}.json")
                for index, snapshot in enumerate(high_churn_series(top_snap, count=6))
            ]
            payload = build_payload_with_options(top_impls[1])
            payload["changes"] = diff_implementations(top_impls[0], top_impls[1])
            payload["meta"]["compared_to"] = payload["changes"]["baseline"]
            top_path.write_text(render_payload(payload), encoding="utf-8")
            failures += _check_compare(page, top_path, "cja-10000-compare", 2000.0)
            checked += 1
            payload = build_payload_with_options(top_impls[-1])
            payload["trend"] = build_trend(top_impls, capped=False)
            top_path.write_text(render_payload(payload), encoding="utf-8")
            failures += _check_trend(page, top_path, "cja-10000-trend", 2000.0, 5)
            checked += 1
            del top_impls, payload

            # The largest published tier: 20,000 components on each platform.
            max_path = Path(tmp) / "max.html"
            for case in LARGEST_CASES:
                if case.adapter == "cja":
                    snap = max_snap = generator_module.build_snapshot(
                        scale=case.scale, dense_graph_edges=case.dense_graph_edges
                    )
                else:
                    snap = aa_generator_module.build_snapshot(scale=case.scale)
                impl = adapters[case.adapter](snap)
                if case.adapter == "cja":
                    max_impl = impl
                if _component_count(impl) != case.expected_components:
                    failures.append(
                        f"[{case.label}] snapshot has {_component_count(impl)} components; "
                        f"expected exactly {case.expected_components}"
                    )
                max_path.write_text(render(impl), encoding="utf-8")
                failures += _check(
                    page,
                    max_path,
                    case.label,
                    case.render_budget_ms,
                    case.filter_budget_ms,
                    True,
                    minimum_graph_edges=case.minimum_graph_edges,
                )
                failures += _check_broad_filter(page, max_path, case.label, case.filter_budget_ms)
                checked += 1
            encoded = usage_fixture.usage_json(max_impl, project_count=10_000)
            usage_fixture.attach_usage(max_impl, encoded)
            max_path.write_text(render(max_impl), encoding="utf-8")
            failures += _check(page, max_path, "cja-20000-usage", 2000.0, 300.0, True)
            failures += _check_workspace(page, max_path, "cja-20000-usage", 10_000)
            checked += 1
            max_impls = [
                adapters["cja"](snapshot, source=f"max_{index}.json")
                for index, snapshot in enumerate(high_churn_series(max_snap, count=3))
            ]
            payload = build_payload_with_options(max_impls[1])
            payload["changes"] = diff_implementations(max_impls[0], max_impls[1])
            payload["meta"]["compared_to"] = payload["changes"]["baseline"]
            max_path.write_text(render_payload(payload), encoding="utf-8")
            failures += _check_compare(page, max_path, "cja-20000-compare", 2000.0)
            checked += 1
            payload = build_payload_with_options(max_impls[-1])
            payload["trend"] = build_trend(max_impls, capped=False)
            max_path.write_text(render_payload(payload), encoding="utf-8")
            failures += _check_trend(page, max_path, "cja-20000-trend", 2000.0, 2)
            checked += 1
        browser.close()
    failures += [f"error in the page: {error}" for error in dict.fromkeys(page_errors)]

    if checked == 0:
        print("no fixtures available; run tests once to materialize them", file=sys.stderr)
        return 2
    if failures:
        for msg in failures:
            print(f"FAIL: {msg}", file=sys.stderr)
        return 1
    print("OK: browser budgets met")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
