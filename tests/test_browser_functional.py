"""Browser-level functional tests (Playwright + headless Chromium).

These verify behavior pytest can't see from the Python side: script
injection actually not executing, URL state restoring, and the radial
layout positioning nodes. Skipped automatically when playwright isn't
installed (`uv sync --group browser` + `uv run playwright install chromium webkit`).
CI runs them in the browser-perf job.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from urllib.parse import quote

import pytest
from browser_support import PageKeeper, launch_browser
from conftest import extract_payload

playwright_sync = pytest.importorskip("playwright.sync_api")

from sdr_visualizer.adapters.cja import adapt as cja_adapt  # noqa: E402
from sdr_visualizer.analysis.diff import diff_implementations  # noqa: E402
from sdr_visualizer.analysis.trend import build_trend  # noqa: E402
from sdr_visualizer.render.color_packs import COLOR_PACK_CODES  # noqa: E402
from sdr_visualizer.render.renderer import (  # noqa: E402
    build_payload_with_options,
    render,
    render_payload,
)

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parent.parent


def _wait_for_change_rows(page, count: int) -> None:
    """Wait for the debounced Changes filter to settle on ``count`` visible rows."""
    page.wait_for_function(
        """count => Array.from(document.querySelectorAll('#changes-body .change-row'))
            .filter(function (row) { return !row.hidden; }).length === count""",
        arg=count,
        timeout=5_000,
    )


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def pages(request):
    """One browser per engine; every test in this module runs on both.

    The perf budgets (scripts/perf_browser_check.py) stay chromium-only —
    §6 numbers were set against Chromium. This fixture is about functional
    parity: the Safari date bug (0.3.0 audit M5) was caught by review, not
    CI, and webkit coverage closes that gap.
    """
    with playwright_sync.sync_playwright() as pw:
        browser = launch_browser(pw, request.param)
        try:
            yield PageKeeper(browser)
        finally:
            browser.close()


@pytest.fixture
def browser_page(pages, request):
    yield from pages.for_test(request)


def _render_to(tmp_path: Path, fixture_name: str, name: str = "out.html") -> Path:
    snap = json.loads((FIXTURES / fixture_name).read_text(encoding="utf-8"))
    out = tmp_path / name
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    return out


def test_hostile_snapshot_does_not_execute(browser_page, tmp_path):
    """XSS probes in snapshot text must render as text, never execute."""
    out = _render_to(tmp_path, "cja_snapshot_hostile.json")
    dialogs = []

    def _dialog_handler(d):
        dialogs.append(d.message)
        d.dismiss()

    # browser_page is module-scoped — detach the listener so it can't leak
    # into (and silently auto-dismiss dialogs for) later tests.
    browser_page.on("dialog", _dialog_handler)
    try:
        browser_page.goto(out.as_uri())
        browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)

        for flag in ["__xssEscape", "__xssFired", "__xssOwner", "__xssSeg", "__xssCrit"]:
            assert browser_page.evaluate(f"window.{flag}") is None, f"{flag} executed"
        assert dialogs == []
    finally:
        browser_page.remove_listener("dialog", _dialog_handler)
    # The hostile strings render as visible text, not as elements.
    assert browser_page.evaluate("document.querySelectorAll('img[src=x]').length") == 0
    body_text = browser_page.evaluate("document.body.innerText")
    assert "window.__xssEscape=true" in body_text  # description shown as text


def test_tampered_numeric_payload_fields_do_not_execute(browser_page, tmp_path):
    """Payload fields remain inert even if their expected numeric shape is tampered."""
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    payload = build_payload_with_options(cja_adapt(snap))
    probe = '<img src=x onerror="window.__xssNumeric=true">'
    payload["components"][0]["in_degree"] = probe
    payload["components"][0]["out_degree"] = probe
    segment = payload["segments"][0]
    segment["in_degree"] = probe
    segment["out_degree"] = probe
    segment["nesting_depth"] = probe
    out = tmp_path / "tampered-numeric.html"
    out.write_text(render_payload(payload), encoding="utf-8")

    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    assert browser_page.evaluate("window.__xssNumeric") is None
    assert browser_page.evaluate("document.querySelectorAll('img[src=x]').length") == 0

    browser_page.click(f'#catalog-body tr[data-id="{segment["id"]}"]')
    browser_page.wait_for_selector("#detail-panel.is-open", state="attached", timeout=10_000)
    assert browser_page.evaluate("window.__xssNumeric") is None
    assert browser_page.evaluate("document.querySelectorAll('img[src=x]').length") == 0


def test_report_loads_without_subresource_requests(browser_page, tmp_path):
    """The self-contained report must not load any resource beyond itself."""
    out = _render_to(tmp_path, "cja_snapshot_clean.json", "offline.html")
    requested_urls = []

    def _request_handler(request):
        requested_urls.append(request.url)

    browser_page.on("request", _request_handler)
    try:
        browser_page.goto(out.as_uri())
        browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    finally:
        browser_page.remove_listener("request", _request_handler)

    assert requested_urls == [out.as_uri()]


def test_url_hash_restores_catalog_state(browser_page, tmp_path):
    # q=metric matches "Metric 001"..".Metric 038" (all have missing descriptions).
    # types=metric + desc=missing + sort=name + dir=desc exercises all restore paths
    # and yields 38 rows (empirically verified against cja_snapshot_messy.json).
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "state.html")
    browser_page.goto(out.as_uri() + "#q=metric&types=metric&desc=missing&sort=name&dir=desc")
    browser_page.wait_for_selector("#search-input", state="attached", timeout=10_000)
    assert browser_page.evaluate("document.getElementById('search-input').value") == "metric"
    checked = browser_page.evaluate(
        "Array.from(document.querySelectorAll('#type-filter input:checked')).map(i => i.value)"
    )
    assert checked == ["metric"]
    assert browser_page.evaluate("document.getElementById('description-filter').value") == "missing"
    assert (
        browser_page.evaluate("document.querySelector('th.is-sorted').getAttribute('data-sort')")
        == "name"
    )
    assert "dir=desc" in browser_page.evaluate("location.hash")
    assert browser_page.evaluate("window.__sdrPerf.rowCount()") > 0


def test_url_hash_written_on_filter_change(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "write.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.fill("#search-input", "revenue")
    browser_page.wait_for_function("location.hash.includes('q=revenue')", timeout=5_000)
    browser_page.fill("#search-input", "")
    browser_page.wait_for_function("!location.hash.includes('q=')", timeout=5_000)


def test_perf_filter_hook_waits_for_frame_and_layout(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "perf_hook.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    assert browser_page.evaluate("() => window.__sdrPerf.timeFilter('revenue') instanceof Promise")
    elapsed = browser_page.evaluate("window.__sdrPerf.timeFilter('metric')")
    assert isinstance(elapsed, (int, float))
    assert elapsed >= 0


def test_url_hash_restores_open_detail(browser_page, tmp_path):
    snap = json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8"))
    known_id = snap["metrics"][0]["id"]
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "detail.html")
    # Navigate directly with a known fixture id encoded in the hash so the
    # deferred restore runs on initial load (not a fragment-only navigation).
    browser_page.goto(out.as_uri() + "#detail=" + quote(known_id, safe=""))
    browser_page.wait_for_selector("#detail-panel.is-open", state="attached", timeout=10_000)
    assert "detail=" in browser_page.evaluate("location.hash")
    assert known_id in browser_page.evaluate("document.getElementById('detail-body').innerText")


def test_url_hash_ignores_bogus_params(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "bogus.html")
    browser_page.goto(out.as_uri() + "#types=bogus&sort=__proto__&detail=nope&mod=bogus&desc=nope")
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    # Unknown type tokens are ignored — all boxes stay checked, rows render.
    checked = browser_page.evaluate(
        "document.querySelectorAll('#type-filter input:checked').length"
    )
    assert checked == 5
    # Bogus sort key rejected — default type sort indicator remains.
    assert (
        browser_page.evaluate("document.querySelector('th.is-sorted').getAttribute('data-sort')")
        == "type"
    )
    # Unknown detail id — panel stays closed.
    assert browser_page.evaluate("document.querySelector('#detail-panel.is-open')") is None
    # Invalid select params ignored — catalog still renders rows.
    assert browser_page.evaluate("window.__sdrPerf.rowCount()") > 0
    assert browser_page.evaluate("document.getElementById('modified-filter').value") == "all"


def test_dimension_chip_matches_derived_dimensions(browser_page, tmp_path):
    """A derived field declared as a Dimension must appear when only the
    Dimension type chip is active (union semantics), labelled
    'Derived dimension'."""
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "derived_kind.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    # deactivate every type chip except Dimension (checkbox inputs are
    # visually hidden — `.chip input { display: none; }` — so toggle via
    # the visible label, which is native HTML's own checkbox-toggle target).
    for value in ["metric", "derived_field", "segment", "calculated_metric"]:
        browser_page.click(f'#type-filter label.chip:has(input[value="{value}"])')
    browser_page.wait_for_timeout(100)
    rows = browser_page.locator("#catalog-body tr")
    assert rows.count() > 0
    assert browser_page.locator("text=Derived dimension").count() >= 1


def test_metric_chip_matches_derived_metrics(browser_page, tmp_path):
    """A derived field declared as a Metric appears with only Metric active."""
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "derived_metric.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    for value in ["dimension", "derived_field", "segment", "calculated_metric"]:
        browser_page.click(f'#type-filter label.chip:has(input[value="{value}"])')
    browser_page.wait_for_timeout(100)
    rows = browser_page.locator("#catalog-body tr")
    assert rows.count() > 0
    assert (
        browser_page.locator("#catalog-body").get_by_text("Derived metric", exact=True).count() >= 1
    )


def _tiny_snapshot() -> dict:
    """9 components with edges — under the 20-node radial threshold."""
    return {
        "metadata": {
            "Data View ID": "dv_tiny",
            "Data View Name": "Tiny",
            "Generation Timestamp": "2026-06-01 00:00:00",
            "Tool Version": "3.5.17",
        },
        "data_view": {"id": "dv_tiny"},
        "metrics": [
            {"id": f"metrics/m{i}", "name": f"Metric {i}", "description": "d", "type": "integer"}
            for i in range(1, 4)
        ],
        "dimensions": [
            {"id": f"variables/evar{i}", "name": f"Dim {i}", "description": "d", "type": "string"}
            for i in range(1, 4)
        ],
        "derived_fields": {
            "fields": [
                {
                    "component_id": "derived/df1",
                    "component_name": "Derived 1",
                    "description": "d",
                    "component_references": ["metrics/m1"],
                    "inferred_output_type": "string",
                }
            ]
        },
        "segments": {
            "segments": [
                {
                    "segment_id": "segments/s1",
                    "segment_name": "Seg 1",
                    "description": "d",
                    "container_type": "event",
                    "nesting_depth": 1,
                    "definition_json": "{}",
                    "dimension_references": ["variables/evar1"],
                    "metric_references": ["metrics/m1"],
                    "other_segment_references": [],
                }
            ]
        },
        "calculated_metrics": {
            "metrics": [
                {
                    "metric_id": "calculatedMetrics/c1",
                    "metric_name": "Calc 1",
                    "description": "d",
                    "formula_summary": "m1 / m2",
                    "definition_json": "{}",
                    "metric_references": ["metrics/m1", "metrics/m2"],
                    "segment_references": [],
                    "complexity_score": 1.0,
                }
            ]
        },
    }


def _open_tiny_graph(browser_page, tmp_path, name: str, *, color_pack: str = "default"):
    out = tmp_path / name
    out.write_text(render(cja_adapt(_tiny_snapshot()), color_pack=color_pack), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('[data-view="graph"]')
    browser_page.wait_for_selector(".graph-node", state="attached", timeout=10_000)


def _hover_node(browser_page, label: str):
    """Dispatch mouseover on the graph node with the given label and wait
    for the (rAF-coalesced) hover paint to land."""
    found = browser_page.evaluate(
        """(label) => {
          for (const n of document.querySelectorAll('#graph-canvas g.graph-node')) {
            if (n.textContent === label) {
              n.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
              return true;
            }
          }
          return false;
        }""",
        label,
    )
    assert found, f"no graph node labeled {label!r} to hover"
    browser_page.wait_for_selector(".graph-node.is-hover", state="attached", timeout=2_000)


def _node_labels(browser_page, css_class: str) -> list[str]:
    """Sorted labels of the graph nodes carrying the given class."""
    return browser_page.evaluate(
        f"""Array.from(document.querySelectorAll('#graph-canvas g.graph-node.{css_class}'))
             .map(n => n.textContent).sort()"""
    )


def test_graph_hover_highlights_neighbors(browser_page, tmp_path):
    """Hovering a node fades non-neighbors; mouseout restores the filter state.

    Paint is coalesced to animation frames, so assertions wait for the class
    to appear rather than checking synchronously after the event.
    """
    _open_tiny_graph(browser_page, tmp_path, "hover.html")
    # Metric 1 is referenced by Seg 1, Calc 1, and Derived 1 — its only neighbors.
    _hover_node(browser_page, "Metric 1")
    unfaded = browser_page.evaluate(
        """Array.from(document.querySelectorAll('#graph-canvas g.graph-node'))
             .filter(n => !n.classList.contains('is-faded'))
             .map(n => n.textContent).sort()"""
    )
    assert unfaded == ["Calc 1", "Derived 1", "Metric 1", "Seg 1"]
    # Hovered node's edges highlight; unrelated edges fade.
    assert (
        browser_page.evaluate(
            "document.querySelectorAll('#graph-canvas line.is-highlighted').length"
        )
        == 3
    )
    browser_page.evaluate(
        """document.querySelector('.graph-node.is-hover')
             .dispatchEvent(new MouseEvent('mouseout', {bubbles: true}))"""
    )
    browser_page.wait_for_selector(".graph-node.is-hover", state="detached", timeout=2_000)
    # Back to the default filter view: connected-only fades the 3 orphans.
    assert _node_labels(browser_page, "is-faded") == ["Dim 2", "Dim 3", "Metric 3"]


@pytest.mark.parametrize("width", [1280, 360])
def test_graph_zooms_out_until_every_node_shows(browser_page, tmp_path, width):
    """A layout grows with the number of nodes, so one fixed smallest zoom cuts it off."""
    page = browser_page.context.browser.new_page(viewport={"width": width, "height": 900})
    try:
        page.goto(_render_many_metrics(tmp_path, 1500, "zoom.html").as_uri() + "#view=graph")
        page.click("#graph-render-anyway")
        # The layout has settled when no node moves between two frames.
        page.wait_for_function(
            """() => {
              const now = Array.from(document.querySelectorAll('g.graph-node'))
                .map(n => n.getAttribute('transform')).join();
              const same = now === window.__layout;
              window.__layout = now;
              return same;
            }""",
            polling=200,
            timeout=20_000,
        )
        page.locator("#graph-canvas").scroll_into_view_if_needed()
        box = page.locator("#graph-canvas").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for _ in range(20):
            page.mouse.wheel(0, 200)
        cut_off = page.evaluate(
            """() => {
              const canvas = document.getElementById('graph-canvas').getBoundingClientRect();
              return Array.from(document.querySelectorAll('.graph-node-symbol')).filter(n => {
                const box = n.getBoundingClientRect();
                return box.left < canvas.left || box.right > canvas.right ||
                  box.top < canvas.top || box.bottom > canvas.bottom;
              }).length;
            }"""
        )
        assert cut_off == 0
        # A symbol or a line far below one pixel is in the view but cannot be seen.
        smallest = page.evaluate(
            """() => Math.min(...Array.from(document.querySelectorAll('.graph-node-symbol'))
              .map(n => n.getBoundingClientRect().width))"""
        )
        assert smallest >= 1.5
    finally:
        page.close()


def test_graph_search_highlights_matches(browser_page, tmp_path):
    """The graph search (debounced) highlights matches and fades the rest."""
    _open_tiny_graph(browser_page, tmp_path, "graphsearch.html")
    browser_page.fill("#graph-search", "metric 1")
    browser_page.wait_for_selector(".graph-node.is-highlighted", state="attached", timeout=2_000)
    assert _node_labels(browser_page, "is-highlighted") == ["Metric 1"]
    # Non-matching connected nodes fade alongside the orphans.
    assert (
        browser_page.evaluate(
            """document.querySelectorAll('#graph-canvas g.graph-node.is-faded').length"""
        )
        == 8
    )


def test_graph_filter_change_cancels_hover(browser_page, tmp_path):
    """A filter/search change cancels an active hover and repaints on the
    next frame; search-match highlights then persist through later hovers."""
    _open_tiny_graph(browser_page, tmp_path, "hovercancel.html")
    _hover_node(browser_page, "Metric 1")
    # The debounced search lands while the hover is active — it must win:
    # hover cleared, matches highlighted, without waiting for a mouseout.
    browser_page.fill("#graph-search", "dim")
    browser_page.wait_for_selector(".graph-node.is-highlighted", state="attached", timeout=2_000)
    assert browser_page.evaluate("document.querySelector('.graph-node.is-hover')") is None
    # Dim 2/3 match but are orphans (connected-only default).
    assert _node_labels(browser_page, "is-highlighted") == ["Dim 1"]
    # Hovering another node keeps the search-match highlight visible.
    _hover_node(browser_page, "Seg 1")
    assert _node_labels(browser_page, "is-highlighted") == ["Dim 1"]


def test_graph_edge_density_requires_explicit_opt_in(browser_page, tmp_path):
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    payload = build_payload_with_options(cja_adapt(snap))
    ids = [component["id"] for component in payload["components"]]
    edge = {"source": ids[0], "target": ids[1], "kind": "references"}
    payload["graph"]["edges"] = [edge] * 8_001
    out = tmp_path / "dense-edge-gate.html"
    out.write_text(render_payload(payload), encoding="utf-8")

    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="graph"]')

    assert browser_page.locator("#graph-degraded").is_visible()
    assert browser_page.locator("#graph-canvas line.graph-edge").count() == 0


def test_graph_draws_a_derived_field_once(browser_page, tmp_path):
    """cja_auto_sdr lists a derived field twice with one ID. It is one component."""
    snapshot = json.loads(
        (FIXTURES / "cja_snapshot_derived_shared_ids.json").read_text(encoding="utf-8")
    )
    derived = "metrics/example_derived_flag"
    snapshot["calculated_metrics"]["metrics"] = [
        {
            "metric_id": "cm_flag",
            "metric_name": "Flag rate",
            "metric_references": [derived],
            "definition_json": json.dumps({"func": "metric", "name": derived}),
        }
    ]
    implementation = cja_adapt(snapshot)
    out = tmp_path / "derived-pair.html"
    # 5 components, listed as 7 entries: the limit counts what the graph draws.
    out.write_text(render(implementation, max_graph_nodes=5), encoding="utf-8")
    browser_page.goto(out.as_uri())
    assert browser_page.locator("#catalog-body tr").count() == 7
    browser_page.click('[data-view="graph"]')
    browser_page.wait_for_selector(".graph-node", state="attached", timeout=10_000)
    labels = _node_labels(browser_page, "graph-node")
    assert labels.count("Example Derived Flag") == 1
    assert labels.count("Example Derived Channel") == 1
    assert len(labels) == 5
    assert browser_page.locator("#graph-stats").text_content() == "5 nodes · 1 edges"
    assert "Example Derived Flag" not in _node_labels(browser_page, "is-faded")
    _hover_node(browser_page, "Flag rate")
    assert "Example Derived Flag" not in _node_labels(browser_page, "is-faded")


def test_small_graph_uses_radial_layout(browser_page, tmp_path):
    _open_tiny_graph(browser_page, tmp_path, "tiny.html")
    positions = browser_page.evaluate(
        """Array.from(document.querySelectorAll('.graph-node')).map(g => {
             const m = /translate\\(([-\\d.]+),([-\\d.]+)\\)/.exec(g.getAttribute('transform'));
             return [parseFloat(m[1]), parseFloat(m[2])];
           })"""
    )
    assert len(positions) == 9
    cx = sum(p[0] for p in positions) / len(positions)
    cy = sum(p[1] for p in positions) / len(positions)
    radii = [((p[0] - cx) ** 2 + (p[1] - cy) ** 2) ** 0.5 for p in positions]
    # Radial layout: every node equidistant from the centroid (loose tolerance).
    assert max(radii) - min(radii) < 1.0, f"not a circle: {radii}"


@pytest.mark.parametrize("color_pack", COLOR_PACK_CODES)
def test_graph_uses_pack_colors_distinct_shapes_and_accessible_type_labels(
    browser_page, tmp_path, color_pack
):
    _open_tiny_graph(browser_page, tmp_path, f"graph-{color_pack}.html", color_pack=color_pack)

    observed = browser_page.evaluate(
        """() => {
          const rgb = name => {
            const probe = document.body.appendChild(document.createElement('i'));
            probe.style.color = 'var(' + name + ')';
            const color = getComputedStyle(probe).color;
            probe.remove();
            return color;
          };
          const roleByType = {
            metric: 'component-metric',
            dimension: 'component-dimension',
            derived_field: 'component-derived-field',
            segment: 'component-segment',
            calculated_metric: 'visualizer-calculated-metric',
          };
          const nodes = Array.from(document.querySelectorAll('.graph-node'));
          const byType = {};
          for (const node of nodes) {
            const symbol = node.querySelector('.graph-node-symbol');
            const type = Array.from(symbol.classList)
              .find(name => name.startsWith('graph-node-symbol-'))
              .slice('graph-node-symbol-'.length);
            byType[type] = {
              fill: getComputedStyle(symbol).fill,
              expected: rgb('--sdr-' + roleByType[type]),
              path: symbol.getAttribute('d'),
              label: node.getAttribute('aria-label'),
            };
          }
          const edge = document.querySelector('.graph-edge');
          return {
            pack: document.documentElement.dataset.colorPack,
            byType,
            edgeStroke: getComputedStyle(edge).stroke,
            expectedEdge: rgb('--sdr-visualizer-graph-link'),
          };
        }"""
    )

    assert observed["pack"] == color_pack
    assert set(observed["byType"]) == {
        "metric",
        "dimension",
        "derived_field",
        "segment",
        "calculated_metric",
    }
    assert len({entry["path"] for entry in observed["byType"].values()}) == 5
    for component_type, entry in observed["byType"].items():
        assert entry["fill"] == entry["expected"]
        assert entry["label"]
        assert component_type.replace("_", " ").split()[0].title() in entry["label"]
    assert observed["edgeStroke"] == observed["expectedEdge"]


@pytest.mark.parametrize("color_pack", COLOR_PACK_CODES)
def test_graph_control_boundaries_meet_non_text_contrast(browser_page, tmp_path, color_pack):
    _open_tiny_graph(
        browser_page,
        tmp_path,
        f"graph-controls-{color_pack}.html",
        color_pack=color_pack,
    )

    ratios = browser_page.evaluate(
        r"""() => {
          function luminance(rgb) {
            const channels = rgb.match(/[\d.]+/g).slice(0, 3).map(value => {
              const channel = Number(value) / 255;
              return channel <= 0.04045
                ? channel / 12.92
                : Math.pow((channel + 0.055) / 1.055, 2.4);
            });
            return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
          }
          function contrast(first, second) {
            const values = [luminance(first), luminance(second)].sort((a, b) => b - a);
            return (values[0] + 0.05) / (values[1] + 0.05);
          }
          return ['#graph-search', '.ghost-button'].map(selector => {
            const style = getComputedStyle(document.querySelector(selector));
            return {
              selector,
              ratio: contrast(style.borderTopColor, style.backgroundColor),
            };
          });
        }"""
    )

    assert {item["selector"] for item in ratios} == {"#graph-search", ".ghost-button"}
    assert all(item["ratio"] >= 3.0 for item in ratios), (color_pack, ratios)


def test_print_media_keeps_only_active_view_on_white_pack_surface(browser_page, tmp_path):
    _open_tiny_graph(browser_page, tmp_path, "print-ADBE.html", color_pack="ADBE")

    browser_page.emulate_media(media="print")
    try:
        observed = browser_page.evaluate(
            """() => ({
              nav: getComputedStyle(document.querySelector('.view-nav')).display,
              catalog: getComputedStyle(document.querySelector('#catalog-view')).display,
              graph: getComputedStyle(document.querySelector('#graph-view')).display,
              overlay: getComputedStyle(document.querySelector('#detail-overlay')).display,
              bodyBackground: getComputedStyle(document.body).backgroundColor,
              graphBackground: getComputedStyle(document.querySelector('.graph-stage')).backgroundColor,
              symbols: document.querySelectorAll('.graph-node-symbol').length,
            })"""
        )
    finally:
        browser_page.emulate_media(media="screen")

    assert observed == {
        "nav": "none",
        "catalog": "none",
        "graph": "block",
        "overlay": "none",
        "bodyBackground": "rgb(255, 255, 255)",
        "graphBackground": "rgb(255, 255, 255)",
        "symbols": 9,
    }


def test_naive_space_timestamp_renders_date_prefix(browser_page, tmp_path):
    snapshot = {
        "metadata": {"Data View ID": "dv_dates", "Data View Name": "Dates"},
        "data_view": {"id": "dv_dates"},
        "metrics": [
            {
                "id": "metrics/m1",
                "name": "Metric One",
                "description": "d",
                "modified_at": "2026-01-15 18:00:00",
            }
        ],
        "dimensions": [],
    }
    out = tmp_path / "dates.html"
    out.write_text(render(cja_adapt(snapshot)), encoding="utf-8")
    # Reuse the module browser (a second sync_playwright() in one thread
    # conflicts) but a fresh context pinned to UTC-8: pre-fix, Chrome parses
    # the naive string as local time and getUTCDate() lands on Jan 16 — a day
    # off from modified_ts (UTC).
    context = browser_page.context.browser.new_context(timezone_id="America/Los_Angeles")
    try:
        page = context.new_page()
        page.goto(out.as_uri())
        page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
        cell = page.evaluate("document.querySelector('#catalog-body td.col-modified').innerText")
    finally:
        context.close()
    assert cell.strip() == "2026-01-15"


def test_url_hash_zero_types_round_trips(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "zerotypes.html")
    # Writing side already emits "#...types=" when nothing is checked;
    # the restore side must honor it instead of showing everything.
    browser_page.goto(out.as_uri() + "#types=")
    browser_page.wait_for_selector("#search-input", state="attached", timeout=10_000)
    checked = browser_page.evaluate(
        "document.querySelectorAll('#type-filter input:checked').length"
    )
    assert checked == 0
    assert browser_page.evaluate("window.__sdrPerf.rowCount()") == 0


def _compare_pair():
    def snap(metrics):
        return {
            "metadata": {"Data View ID": "dv_cmp", "Data View Name": "Compare"},
            "data_view": {"id": "dv_cmp"},
            "metrics": metrics,
            "dimensions": [],
            "segments": {"segments": []},
            "calculated_metrics": {"metrics": []},
        }

    old = snap(
        [
            {"id": "metrics/m1", "name": "Metric One", "description": "d"},
            {"id": "metrics/m3", "name": "Metric Three", "description": "d"},
        ]
    )
    new = snap(
        [
            {"id": "metrics/m1", "name": "Metric One (renamed)", "description": "d"},
            {"id": "metrics/m2", "name": "Metric Two", "description": "d"},
        ]
    )
    return old, new


def _render_compare(tmp_path, name, old_snapshot, new_snapshot):
    old_impl = cja_adapt(old_snapshot)
    new_impl = cja_adapt(new_snapshot)
    payload = build_payload_with_options(new_impl)
    payload["changes"] = diff_implementations(old_impl, new_impl)
    payload["meta"]["compared_to"] = payload["changes"]["baseline"]
    out = tmp_path / name
    out.write_text(render_payload(payload), encoding="utf-8")
    return out


def _render_many_changes(tmp_path: Path, name: str) -> Path:
    _, new = _compare_pair()
    new_impl = cja_adapt(new)
    payload = build_payload_with_options(new_impl)
    added = []
    for i in range(1_205):
        if i < 620:
            entry_name = f"Batch Match {i:04d}"
        elif i == 1_100:
            entry_name = "Offpage Needle"
        else:
            entry_name = f"Other Change {i:04d}"
        added.append(
            {
                "id": f"metrics/synthetic_{i:04d}",
                "type": "metric",
                "name": entry_name,
            }
        )
    payload["changes"] = {
        "baseline": {"source": "synthetic-baseline.json", "taken_at": None},
        "added": added,
        "removed": [],
        "modified": [],
    }
    payload["meta"]["compared_to"] = payload["changes"]["baseline"]
    out = tmp_path / name
    out.write_text(render_payload(payload), encoding="utf-8")
    return out


def test_changes_view_renders_counts_and_field_detail(browser_page, tmp_path):
    old, new = _compare_pair()
    out = _render_compare(tmp_path, "compare.html", old, new)
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    assert browser_page.locator("#changes-body .change-row").count() == 0
    browser_page.click('.view-button[data-view="changes"]')
    summary = browser_page.inner_text("#changes-summary")
    assert "+1 added" in summary
    assert "(1 metric)" in summary  # per-type breakdown: 1 added metric
    assert "−1 removed" in summary
    assert "~1 modified" in summary
    rows = browser_page.evaluate("document.querySelectorAll('#changes-body .change-row').length")
    assert rows == 3
    browser_page.click("#changes-body details.change-modified summary")
    field_text = browser_page.inner_text("#changes-body .change-fields")
    assert "Metric One" in field_text
    assert "Metric One (renamed)" in field_text

    # Close the <details> again before exercising the ref-link inside its
    # <summary> — the link must open the detail panel without toggling the
    # enclosing <details> back open.
    browser_page.click("#changes-body details.change-modified summary")
    assert (
        browser_page.evaluate(
            "document.querySelector('#changes-body details.change-modified').open"
        )
        is False
    )
    browser_page.click("#changes-body details.change-modified summary button.ref-link")
    assert browser_page.inner_text("#detail-body .detail-name") == "Metric One (renamed)"
    assert (
        browser_page.evaluate(
            "document.querySelector('#changes-body details.change-modified').open"
        )
        is False
    )


@pytest.mark.parametrize(
    "source_id",
    ["url", '<img data-scope-probe src=x onerror="window.__scopeXss=true">'],
    ids=["alias", "hostile-id"],
)
def test_typed_reference_changes_and_trend_render(browser_page, tmp_path, source_id):
    """Generated typed-only deltas retain source text and consumer navigation."""
    from copy import deepcopy

    from adapter_cases import cja_case

    old = cja_case()
    old["dimensions"] = [{"id": "variables/url"}]
    old["metrics"] = [{"id": "metrics/url"}]
    segment = old["segments"]["segments"][0]
    segment["dimension_references"] = [source_id]
    new = deepcopy(old)
    new_segment = new["segments"]["segments"][0]
    new_segment["dimension_references"] = []
    new_segment["metric_references"] = [source_id]
    impls = [cja_adapt(old), cja_adapt(new)]
    payload = build_payload_with_options(impls[-1])
    payload["changes"] = diff_implementations(*impls)
    payload["meta"]["compared_to"] = payload["changes"]["baseline"]
    payload["trend"] = build_trend(impls, capped=False)
    out = tmp_path / "typed-reference.html"
    out.write_text(render_payload(payload), encoding="utf-8")

    browser_page.goto(out.as_uri() + "#view=changes")
    rows = browser_page.locator("#changes-body .change-row")
    assert rows.count() == 1
    rows.locator("summary").click()
    fields = rows.locator(".change-field")
    assert fields.count() == 2
    assert fields.locator(".change-field-name").all_text_contents() == [
        "reference_types.dimension",
        "reference_types.metric",
    ]
    assert fields.locator(".change-list-removed").all_text_contents() == ["− " + source_id]
    assert fields.locator(".change-list-added").all_text_contents() == ["+ " + source_id]
    assert browser_page.locator("img[data-scope-probe]").count() == 0
    assert browser_page.evaluate("window.__scopeXss") is None
    rows.locator("summary button.ref-link").click()
    assert browser_page.locator("#detail-body .detail-name").inner_text() == "segments/channel"
    assert "segments%2Fchannel" in browser_page.url
    browser_page.click("#detail-close")
    browser_page.click('.view-button[data-view="trend"]')
    interval = browser_page.locator("#trend-log details.trend-interval")
    assert interval.count() == 1
    interval.locator("summary").click()
    assert interval.locator(".trend-id").all_text_contents() == ["segments/channel"]
    assert "~1" in interval.inner_text()


def test_historical_list_change_renders(browser_page, tmp_path):
    """The existing flat list record needs no typed metadata to render."""
    _, new = _compare_pair()
    payload = build_payload_with_options(cja_adapt(new))
    payload["changes"] = {
        "baseline": {"source": "historical.json", "taken_at": None},
        "added": [],
        "removed": [],
        "modified": [
            {
                "id": "metrics/m1",
                "name": "Metric One (renamed)",
                "type": "metric",
                "fields": [{"field": "references", "added": ["raw/new"], "removed": ["raw/old"]}],
            }
        ],
    }
    out = tmp_path / "historical-list.html"
    out.write_text(render_payload(payload), encoding="utf-8")
    browser_page.goto(out.as_uri() + "#view=changes")
    browser_page.locator("#changes-body summary").click()
    field = browser_page.locator("#changes-body .change-field")
    assert field.locator(".change-field-name").inner_text() == "references"
    assert field.locator(".change-list-added").inner_text() == "+ raw/new"
    assert field.locator(".change-list-removed").inner_text() == "− raw/old"


def test_changes_view_shows_no_description_chip(browser_page, tmp_path):
    old = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    new = json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8"))
    out = _render_compare(tmp_path, "compare_no_desc.html", old, new)
    payload = extract_payload(out.read_text(encoding="utf-8"))
    catalog_by_id = {
        entry["id"]: entry
        for key in ("components", "segments", "calculated_metrics")
        for entry in payload[key]
    }
    added_without_description = next(
        entry
        for entry in payload["changes"]["added"]
        if not catalog_by_id[entry["id"]].get("description")
    )

    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="changes"]')
    added_id = added_without_description["id"]
    browser_page.fill("#changes-search", added_id)
    chip = browser_page.locator(
        f'.change-added:has(button.ref-link[data-id="{added_id}"]) .change-no-desc'
    )
    chip.wait_for(state="attached", timeout=5_000)
    assert chip.count() == 1
    assert chip.is_visible()


def test_detail_panel_marks_missing_description(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "detail_no_desc.html")
    payload = extract_payload(out.read_text(encoding="utf-8"))
    component = next(
        entry
        for entry in payload["components"]
        if not entry.get("description") and not entry.get("formula_text")
    )

    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.fill("#search-input", component["name"])
    browser_page.wait_for_function(
        "location.hash.includes('q=')", timeout=5_000
    )  # the debounced filter has run
    row = browser_page.locator(f'#catalog-body tr[data-id="{component["id"]}"]')
    assert row.locator(".is-missing-marker").inner_text() == "(no description)"
    row.click()
    browser_page.wait_for_selector("#detail-panel.is-open", state="attached", timeout=2_000)
    missing = browser_page.locator("#detail-panel .detail-description.is-missing")
    assert missing.inner_text() == "No description."


def test_changes_added_entry_links_to_detail_panel(browser_page, tmp_path):
    old, new = _compare_pair()
    out = _render_compare(tmp_path, "compare_link.html", old, new)
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="changes"]')
    browser_page.click("#changes-body .change-added button.ref-link")
    name = browser_page.inner_text("#detail-body .detail-name")
    assert name == "Metric Two"


def test_changes_view_url_state_restores(browser_page, tmp_path):
    old, new = _compare_pair()
    out = _render_compare(tmp_path, "compare_url.html", old, new)
    browser_page.goto(out.as_uri() + "#view=changes")
    browser_page.wait_for_selector("#search-input", state="attached", timeout=10_000)
    hidden = browser_page.evaluate("document.getElementById('changes-view').hidden")
    assert hidden is False
    assert browser_page.locator("#changes-body .change-row").count() == 3


def test_changes_empty_state(browser_page, tmp_path):
    old, _ = _compare_pair()
    out = _render_compare(tmp_path, "compare_empty.html", old, old)
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="changes"]')
    assert "No changes" in browser_page.inner_text("#changes-body")


def test_changes_search_filters_rows(browser_page, tmp_path):
    old, new = _compare_pair()
    out = _render_compare(tmp_path, "compare_search.html", old, new)
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="changes"]')
    browser_page.fill("#changes-search", "metric two")
    _wait_for_change_rows(browser_page, 1)
    visible = browser_page.evaluate(
        "Array.from(document.querySelectorAll('#changes-body .change-row'))"
        ".filter(function (r) { return !r.hidden; }).length"
    )
    assert visible == 1


def test_changes_filter_and_progressive_batches_are_bounded(browser_page, tmp_path):
    out = _render_many_changes(tmp_path, "compare_many.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    assert browser_page.locator("#changes-body .change-row").count() == 0

    browser_page.click('.view-button[data-view="changes"]')
    assert browser_page.locator("#changes-body .change-row").count() == 250

    # Filtering operates on the complete change arrays, not just the
    # currently materialized DOM batch.
    browser_page.fill("#changes-search", "offpage needle")
    _wait_for_change_rows(browser_page, 1)
    rows = browser_page.locator("#changes-body .change-row")
    assert rows.count() == 1
    assert "Offpage Needle" in rows.first.inner_text()

    # A result set below the hard cap can be disclosed in fixed-size batches.
    browser_page.fill("#changes-search", "batch match")
    _wait_for_change_rows(browser_page, 250)
    assert rows.count() == 250
    while browser_page.locator("#changes-show-next").count():
        browser_page.click("#changes-show-next")
    assert rows.count() == 620

    # An unfiltered result set never creates more than 1,000 rows and offers
    # refinement rather than an unbounded "show all" escape hatch.
    browser_page.fill("#changes-search", "")
    _wait_for_change_rows(browser_page, 250)
    while browser_page.locator("#changes-show-next").count():
        browser_page.click("#changes-show-next")
    assert rows.count() == 1_000
    assert "refine" in browser_page.inner_text("#changes-status").lower()
    assert browser_page.locator("#changes-show-all").count() == 0


def test_changes_reentry_does_not_duplicate_state_or_listeners(browser_page, tmp_path):
    out = _render_many_changes(tmp_path, "compare_reentry.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)

    browser_page.click('.view-button[data-view="changes"]')
    rows = browser_page.locator("#changes-body .change-row")
    assert rows.count() == 250
    browser_page.click('.view-button[data-view="catalog"]')
    browser_page.click('.view-button[data-view="changes"]')
    assert rows.count() == 250
    browser_page.click("#changes-show-next")
    assert rows.count() == 500


def test_lazy_changes_and_trend_escape_hostile_text(browser_page, tmp_path):
    _, new = _compare_pair()
    payload = build_payload_with_options(cja_adapt(new))
    change_probe = '"><img data-change-probe src=x onerror="window.__changeXss=true">'
    payload["changes"] = {
        "baseline": {"source": "hostile-baseline.json", "taken_at": None},
        "added": [{"id": change_probe, "type": "metric", "name": change_probe}],
        "removed": [],
        "modified": [],
    }
    trend_impls = [
        cja_adapt(snapshot, source=f"hostile_trend_{index}.json")
        for index, snapshot in enumerate(_trend_series_snapshots())
    ]
    payload["trend"] = build_trend(trend_impls, capped=False)
    trend_probe = '"><img data-trend-probe src=x onerror="window.__trendXss=true">'
    payload["trend"]["intervals"][0]["added"] = [trend_probe]
    out = tmp_path / "lazy_hostile.html"
    out.write_text(render_payload(payload), encoding="utf-8")

    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="changes"]')
    assert browser_page.locator("img[data-change-probe]").count() == 0
    assert change_probe in browser_page.inner_text("#changes-body")
    assert browser_page.evaluate("window.__changeXss") is None

    browser_page.click('.view-button[data-view="trend"]')
    browser_page.click("#trend-log details.trend-interval:first-child summary")
    assert browser_page.locator("img[data-trend-probe]").count() == 0
    assert trend_probe in browser_page.inner_text("#trend-log")
    assert browser_page.evaluate("window.__trendXss") is None


def _trend_series_snapshots():
    def snap(metrics):
        return {
            "metadata": {"Data View ID": "dv_trend", "Data View Name": "Trend"},
            "data_view": {"id": "dv_trend"},
            "metrics": metrics,
            "dimensions": [],
            "segments": {"segments": []},
            "calculated_metrics": {"metrics": []},
        }

    return [
        snap([{"id": "metrics/m1", "name": "One", "description": "d"}]),
        snap(
            [
                {"id": "metrics/m1", "name": "One", "description": "d"},
                {"id": "metrics/m2", "name": "Two", "description": "d"},
            ]
        ),
        snap([{"id": "metrics/m2", "name": "Two", "description": "d"}]),
    ]


def _render_trend(tmp_path, name, *, added_ids=None, intervals=None, color_pack="default"):
    # Distinct sources per snapshot (rather than the adapter's shared
    # "<unknown>" default): with no snapshot_taken_at, interval "from"/"to"
    # fall back to snapshot_source, and identical sources would make every
    # interval label an equal pair regardless of the from_source/to_source
    # fallback under test.
    impls = [
        cja_adapt(s, source=f"trend_{i}.json") for i, s in enumerate(_trend_series_snapshots())
    ]
    payload = build_payload_with_options(impls[-1])
    payload["trend"] = build_trend(impls, capped=False)
    if added_ids is not None:
        payload["trend"]["intervals"][0]["added"] = added_ids
    if intervals is not None:
        payload["trend"]["intervals"] = intervals
    out = tmp_path / name
    out.write_text(render_payload(payload, color_pack=color_pack), encoding="utf-8")
    return out


def test_trend_view_renders_charts_and_log(browser_page, tmp_path):
    out = _render_trend(tmp_path, "trend.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    assert browser_page.locator("#trend-log details.trend-interval").count() == 0
    browser_page.click('.view-button[data-view="trend"]')
    charts = browser_page.evaluate("document.querySelectorAll('#trend-view svg.sparkline').length")
    assert charts >= 5
    rows = browser_page.evaluate(
        "document.querySelectorAll('#trend-log details.trend-interval').length"
    )
    assert rows == 2
    assert browser_page.locator("#trend-log .trend-id").count() == 0
    summary = browser_page.inner_text("#trend-log details.trend-interval >> nth=0")
    assert "+1" in summary
    # Interval labels must stay navigable when dates are equal or missing:
    # the two sides of the range must never collapse to the same label.
    range_text = browser_page.inner_text(
        "#trend-log details.trend-interval >> nth=0 >> .trend-range"
    )
    sides = range_text.split(" → ")
    assert len(sides) == 2 and sides[0] != sides[1]
    # Second interval (m1 removed) exercises the removed-count glyph (U+2212).
    summary_second = browser_page.inner_text("#trend-log details.trend-interval >> nth=1")
    assert "−1" in summary_second


def test_trend_interval_expands_to_id_lists(browser_page, tmp_path):
    out = _render_trend(tmp_path, "trend_expand.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="trend"]')
    browser_page.click("#trend-log details.trend-interval >> nth=1 >> summary")
    body = browser_page.inner_text("#trend-log details.trend-interval >> nth=1")
    assert "metrics/m1" in body  # removed in the second interval


def test_trend_ids_materialize_in_fixed_batches(browser_page, tmp_path):
    ids = [f"metrics/high_churn_{i:04d}" for i in range(250)]
    out = _render_trend(tmp_path, "trend_many_ids.html", added_ids=ids)
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    browser_page.click('.view-button[data-view="trend"]')
    assert browser_page.locator("#trend-log .trend-id").count() == 0

    interval = browser_page.locator("#trend-log details.trend-interval").first
    interval.locator("summary").click()
    assert interval.locator(".trend-id").count() == 100
    while interval.locator(".trend-show-next").count():
        interval.locator(".trend-show-next").click()
    assert interval.locator(".trend-id").count() == 250


def test_trend_reentry_does_not_duplicate_state_or_listeners(browser_page, tmp_path):
    ids = [f"metrics/high_churn_{i:04d}" for i in range(250)]
    out = _render_trend(tmp_path, "trend_reentry.html", added_ids=ids)
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)

    browser_page.click('.view-button[data-view="trend"]')
    interval = browser_page.locator("#trend-log details.trend-interval").first
    interval.locator("summary").click()
    assert interval.locator(".trend-id").count() == 100
    browser_page.click('.view-button[data-view="catalog"]')
    browser_page.click('.view-button[data-view="trend"]')
    interval.locator(".trend-show-next").click()
    assert interval.locator(".trend-id").count() == 200


def test_trend_view_url_state_restores(browser_page, tmp_path):
    out = _render_trend(tmp_path, "trend_url.html")
    browser_page.goto(out.as_uri() + "#view=trend")
    browser_page.wait_for_selector("#search-input", state="attached", timeout=10_000)
    assert browser_page.evaluate("document.getElementById('trend-view').hidden") is False
    assert browser_page.locator("#trend-log details.trend-interval").count() == 2


@pytest.mark.parametrize(
    "intervals",
    [[], [{"from": "before", "to": "after", "added": [], "removed": [], "modified": []}]],
)
def test_trend_empty_intervals_and_unchanged_ids(browser_page, tmp_path, intervals):
    out = _render_trend(tmp_path, "trend_empty.html", intervals=intervals)
    browser_page.goto(out.as_uri() + "#view=trend")
    assert browser_page.locator("#trend-log details").count() == len(intervals)
    if intervals:
        browser_page.locator("#trend-log summary").click()
        assert browser_page.locator("#trend-log .trend-interval-body").inner_text() == ""
    assert browser_page.locator("#trend-log .trend-id, #trend-log button").count() == 0
    browser_page.click('.view-button[data-view="catalog"]')
    browser_page.click('.view-button[data-view="trend"]')
    assert browser_page.locator("#trend-log details").count() == len(intervals)


@pytest.mark.parametrize("color_pack", COLOR_PACK_CODES)
def test_trend_keyboard_offline_and_print(browser_page, tmp_path, color_pack):
    out = _render_trend(
        tmp_path,
        "trend_keyboard.html",
        color_pack=color_pack,
        added_ids=[f"metrics/{i}" for i in range(250)],
    )
    errors, requests = [], []

    def on_error(error):
        errors.append(str(error))

    def on_console(message):
        if message.type == "error":
            errors.append(message.text)

    def on_request(request):
        if request.resource_type != "document":
            requests.append(request.url)

    browser_page.on("pageerror", on_error)
    browser_page.on("console", on_console)
    browser_page.on("request", on_request)
    try:
        browser_page.emulate_media(reduced_motion="reduce")
        browser_page.goto(out.as_uri() + "#view=trend")
        interval = browser_page.locator("#trend-log details").first
        assert interval.locator(".trend-id").count() == 0
        interval.locator("summary").focus()
        browser_page.keyboard.press("Enter")
        browser_page.wait_for_function(
            "document.querySelectorAll('#trend-log .trend-id').length === 100"
        )
        browser_page.click('.view-button[data-view="catalog"]')
        browser_page.locator('.view-button[data-view="trend"]').press("Enter")
        interval.locator(".trend-show-next").press("Enter")
        assert interval.locator(".trend-id").count() == 200
        assert browser_page.locator("#trend-log details").count() == 2
        assert "view=trend" in browser_page.evaluate("location.hash")
        browser_page.emulate_media(media="print")
        assert browser_page.locator("#trend-view").is_visible()
        assert not browser_page.locator("#catalog-view").is_visible()
        assert not browser_page.locator("#graph-view").is_visible()
        assert errors == []
        assert requests == []
    finally:
        browser_page.emulate_media(media="screen", reduced_motion="no-preference")
        browser_page.remove_listener("pageerror", on_error)
        browser_page.remove_listener("console", on_console)
        browser_page.remove_listener("request", on_request)


def test_trend_absent_without_flag(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "notrend.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    assert (
        browser_page.evaluate("document.querySelector('.view-button[data-view=\\'trend\\']')")
        is None
    )


@pytest.mark.parametrize("with_workspace", [False, True])
def test_reference_labels_counts_links_and_connectivity(browser_page, tmp_path, with_workspace):
    snapshot = {
        "metadata": {"Data View ID": "dv-reference-labels"},
        "metrics": [],
        "dimensions": [
            {"id": "variables/url", "name": "URL"},
            {"id": "xdm.a.collision"},
            {"id": "xdm.b.collision"},
        ],
        "segments": {
            "segments": [
                {
                    "segment_id": "s",
                    "segment_name": "Consumer",
                    "dimension_references": ["url", "variables/url", "collision", "missing"],
                }
            ]
        },
    }
    out = tmp_path / "references.html"
    payload = build_payload_with_options(cja_adapt(snapshot))
    if with_workspace:
        usage_out, _ = _workspace_panel_report(tmp_path, count=101)
        usage = extract_payload(usage_out.read_text())["workspace_usage"]
        usage["display"][0]["component"] = {"type": "segment", "id": "s"}
        usage["evidence"]["target"]["data_view_id"] = "dv-reference-labels"
        payload["workspace_usage"] = usage
    out.write_text(render_payload(payload), encoding="utf-8")
    browser_page.goto(out.as_uri())
    note = (
        "References reflect dependencies discovered in this snapshot. Workspace project "
        "usage and indirect dependencies are not included."
    )
    assert browser_page.locator("#catalog-view").inner_text().count(note) == 1
    assert browser_page.locator('th[data-sort="in_degree"]').text_content() == "Used by"
    browser_page.locator("#catalog-view details summary").click()
    used_by = "Number of components in this snapshot that directly reference this component."
    uses = "Number of components in this snapshot directly referenced by this component."
    assert used_by in browser_page.locator("#catalog-used-by-help").inner_text()
    browser_page.click('#catalog-body tr[data-id="s"]')
    detail = browser_page.locator("#detail-body")
    assert detail.locator('dt:has-text("Used by") + dd').inner_text() == "0"
    assert detail.locator('dt:text-is("Uses") + dd').inner_text() == "1"
    assert detail.locator("#detail-used-by-help").inner_text() == "Used by: " + used_by
    assert detail.locator("#detail-uses-help").inner_text() == "Uses: " + uses
    assert (
        detail.locator('dt:text-is("Uses")').get_attribute("aria-describedby") == "detail-uses-help"
    )
    resolved = detail.locator(
        ".detail-section",
        has=browser_page.get_by_role("heading", name="Uses these components", exact=True),
    )
    assert resolved.locator("li").count() == 1
    unresolved = detail.locator(
        ".detail-section",
        has=browser_page.get_by_role("heading", name="Unresolved outgoing references", exact=True),
    )
    assert unresolved.locator("li").count() == 2
    assert "ambiguous in inventory" in unresolved.inner_text()
    assert "not in inventory; availability unverified" in unresolved.inner_text()
    assert "Inventory absence leaves availability unverified." in unresolved.inner_text()
    assert unresolved.locator("button").count() == 0
    resolved.locator('button[data-id="variables/url"]').click()
    assert detail.locator(".detail-name").inner_text() == "URL"
    assert detail.locator('dt:text-is("Used by") + dd').inner_text() == "1"
    browser_page.click("#detail-close")
    browser_page.select_option("#references-filter", "orphaned")
    assert (
        browser_page.locator("#references-filter option:checked").inner_text()
        == "No incoming references"
    )
    assert browser_page.locator('#catalog-body tr[data-id="s"]').count() == 1
    browser_page.click('[data-view="graph"]')
    assert note in browser_page.locator("#graph-view").inner_text()
    browser_page.wait_for_selector(".graph-node", state="attached")
    visible = browser_page.locator(".graph-node").evaluate_all(
        '(nodes) => nodes.filter(n => !n.classList.contains("is-faded")).map(n => n.__data__.id)'
    )
    assert "s" in visible  # outgoing-only is connected
    browser_page.select_option("#graph-orphan-filter", "orphans")
    browser_page.wait_for_function("""() => Array.from(document.querySelectorAll('.graph-node'))
        .find(n => n.__data__.id === 's').classList.contains('is-faded')""")
    visible = browser_page.locator(".graph-node").evaluate_all(
        '(nodes) => nodes.filter(n => !n.classList.contains("is-faded")).map(n => n.__data__.id)'
    )
    assert "s" not in visible
    assert "variables/url" not in visible


@pytest.mark.parametrize("platform", ["aa-formula", "aa-segment", "cja-alias"])
def test_adapter_correctness_browser_path(browser_page, tmp_path, platform):
    from adapter_cases import aa_case, cja_case

    from sdr_visualizer.adapters.aa import adapt as aa_adapt

    if platform == "cja-alias":
        impl = cja_adapt(cja_case())
        source, target = "segments/channel", "variables/channel"
    else:
        impl = aa_adapt(aa_case())
        source, target = (
            ("calc/ratio", "metrics/revenue")
            if platform == "aa-formula"
            else ("segments/page", "variables/page")
        )
    out = tmp_path / "adapter.html"
    out.write_text(render(impl), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.locator(f'#catalog-body tr[data-id="{source}"]').click()
    panel = browser_page.locator("#detail-panel")
    assert panel.locator(f'.detail-references .ref-link[data-id="{target}"]').count() == 1
    if platform == "aa-formula":
        assert "divide()" not in panel.inner_text()
        assert panel.locator(f'.formula-metric-ref .ref-link[data-id="{target}"]').count() == 1
    assert "not in inventory" not in panel.inner_text()


@pytest.mark.parametrize("platform", ["aa", "cja"])
@pytest.mark.parametrize("present", [True, False])
def test_adapter_filter_anatomy_links_and_missing_inventory(
    browser_page, tmp_path, present, platform
):
    from adapter_cases import aa_case

    from sdr_visualizer.adapters.aa import adapt as aa_adapt

    snap = aa_case()
    snap["calculated_metrics"][0]["definition"]["filters"] = [
        {"func": "segment-ref", "id": "segments/page"}
    ]
    if not present:
        snap["segments"] = []
        snap["metrics"] = []
    if platform == "cja":
        snap = {
            "metadata": {"Data View ID": "synthetic"},
            "metrics": snap["metrics"],
            "dimensions": snap["dimensions"],
            "segments": {"segments": [{"segment_id": "segments/page"}] if present else []},
            "calculated_metrics": {
                "metrics": [
                    {
                        "metric_id": "calc/ratio",
                        "definition_json": snap["calculated_metrics"][0]["definition"],
                        "segment_references": ["segments/page"],
                    }
                ]
            },
        }
    impl = aa_adapt(snap) if platform == "aa" else cja_adapt(snap)
    out = tmp_path / "filters.html"
    out.write_text(render(impl), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.locator('#catalog-body tr[data-id="calc/ratio"]').click()
    panel = browser_page.locator("#detail-panel")
    assert panel.locator('.anatomy-segment-ref .ref-link[data-id="segments/page"]').count() == int(
        present
    )
    assert panel.locator('.detail-references .ref-link[data-id="segments/page"]').count() == int(
        present
    )
    assert ("not in inventory; availability unverified" in panel.inner_text()) is not present
    assert (
        "Inventory absence leaves availability unverified." in panel.inner_text()
    ) is not present
    if not present:
        assert "availability unverified" in panel.locator(".anatomy-segment-ref").inner_text()
        assert "availability unverified" in panel.locator(".detail-references").inner_text()
    if present:
        panel.locator(".anatomy-segment-ref .ref-link").click()
        assert "segments%2Fpage" in browser_page.url
    else:
        assert panel.locator(".formula-metric-ref .ref-link").count() == 0


@pytest.mark.parametrize(
    "ref,present",
    [("variables/channel", True), ("dimensions/channel", True), ("dimensions/channel", False)],
)
def test_cja_anatomy_alias_navigation_matches_counts(browser_page, tmp_path, ref, present):
    from adapter_cases import cja_case

    snap = cja_case()
    segment = snap["segments"]["segments"][0]
    segment["dimension_references"] = [ref]
    segment["definition_json"]["val"]["name"] = ref
    if not present:
        snap["dimensions"] = []
    out = tmp_path / "alias.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.locator('#catalog-body tr[data-id="segments/channel"]').click()
    panel = browser_page.locator("#detail-panel")
    anatomy = panel.locator('.criterion-target .ref-link[data-id="variables/channel"]')
    assert anatomy.count() == int(present)
    assert panel.locator(".detail-references .ref-link").count() == int(present)
    if present:
        assert anatomy.inner_text() == ref
        anatomy.click()
        assert "variables%2Fchannel" in browser_page.url
    else:
        assert "not in inventory" in panel.inner_text()


def test_ambiguous_anatomy_reference_has_no_navigation(browser_page, tmp_path):
    from adapter_cases import cja_case

    snap = cja_case()
    snap["dimensions"] = [{"id": "variables/channel"}, {"id": "custom/channel"}]
    segment = snap["segments"]["segments"][0]
    segment["dimension_references"] = ["channel"]
    segment["definition_json"]["val"]["name"] = "channel"
    out = tmp_path / "ambiguous.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.locator('#catalog-body tr[data-id="segments/channel"]').click()
    panel = browser_page.locator("#detail-panel")
    assert panel.locator(".criterion-target .ref-link").count() == 0
    assert "ambiguous in inventory" in panel.locator(".criterion-target").inner_text()
    assert "availability unverified" not in panel.inner_text()
    assert panel.locator(".detail-references .ref-link").count() == 0


def test_anatomy_shows_sequences_and_every_function(browser_page, tmp_path):
    page_ref = {"func": "attr", "name": "variables/page"}
    snapshot = {
        "metadata": {"Data View ID": "dv", "Data View Name": "D"},
        "metrics": [{"id": "metrics/orders", "name": "Orders"}],
        "dimensions": [{"id": "variables/page", "name": "Page"}],
        "segments": {
            "segments": [
                {
                    "segment_id": "s_steps",
                    "segment_name": "Steps",
                    "definition_json": {
                        "func": "sequence",
                        "stream": [
                            {"func": "streq", "str": value, "val": page_ref}
                            for value in ("cart", "checkout")
                        ],
                    },
                }
            ]
        },
        "calculated_metrics": {
            "metrics": [
                {
                    "metric_id": "cm_if",
                    "metric_name": "If",
                    "definition_json": {
                        "func": "if",
                        "cond": {
                            "func": "metric",
                            "name": "metrics/orders",
                            "allocation-model": {"func": "allocation-<i>touch</i>"},
                        },
                        "then": 1,
                        "<img src=x onerror=alert(1)>": "<b>x</b>",
                    },
                }
            ]
        },
    }
    out = tmp_path / "anatomy.html"
    out.write_text(render(cja_adapt(snapshot)), encoding="utf-8")
    browser_page.goto(out.as_uri() + "#detail=s_steps")
    text = browser_page.locator(".anatomy").inner_text()
    assert text.index("cart") < text.index("checkout")
    assert "sequence" in text.lower() and "Unrecognized" not in text
    browser_page.goto("about:blank")
    browser_page.goto(out.as_uri() + "#detail=cm_if")
    tree = browser_page.locator(".formula-tree")
    assert tree.locator(".formula-arg-name").all_inner_texts() == ["cond", "then"]
    assert "<b>x</b>" in tree.locator(".formula-options").first.inner_text()
    assert "attribution: <i>touch</i>" in tree.inner_text()
    assert "<i>touch</i>" in browser_page.locator(".detail-grid").first.inner_text()
    assert browser_page.locator("#detail-panel").locator("img, b, i").count() == 0
    tree.locator(".ref-link").click()
    assert browser_page.locator(".detail-id").inner_text() == "metrics/orders"


def test_cja_inconsistent_declaration_keeps_anatomy_source_and_navigation(browser_page, tmp_path):
    """Anatomy describes the definition even when declared graph references differ."""
    from adapter_cases import cja_case

    snap = cja_case()
    snap["segments"]["segments"][0]["dimension_references"] = ["dimensions/missing"]
    out = tmp_path / "inconsistent-declaration.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.locator('#catalog-body tr[data-id="segments/channel"]').click()
    panel = browser_page.locator("#detail-panel")
    assert panel.locator(".detail-references .ref-link").count() == 0
    assert "dimensions/missing" in panel.locator(".detail-references").inner_text()
    anatomy = panel.locator('.criterion-target .ref-link[data-id="variables/channel"]')
    assert anatomy.inner_text() == "dimensions/channel"
    anatomy.click()
    assert "variables%2Fchannel" in browser_page.url


@pytest.mark.parametrize("slot", ["col", "formula"])
@pytest.mark.parametrize("constant", [0, False, ""], ids=["zero", "false", "empty-string"])
def test_scoped_falsy_renders_as_constant(browser_page, tmp_path, slot, constant):
    from adapter_cases import aa_case

    from sdr_visualizer.adapters.aa import adapt as aa_adapt

    snap = aa_case()
    snap["calculated_metrics"][0]["definition"]["formula"] = {
        "func": "segment",
        "name": "segments/page",
        "formula": {"func": "metric", "name": "metrics/revenue"},
        slot: constant,
    }
    out = tmp_path / "scoped-zero.html"
    out.write_text(render(aa_adapt(snap)), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.locator('#catalog-body tr[data-id="calc/ratio"]').click()
    panel = browser_page.locator("#detail-panel")
    assert panel.locator(".formula-constant").all_text_contents() == [json.dumps(constant)]
    assert panel.locator(".anatomy-unknown").count() == 0
    assert panel.locator(".formula-metric-ref .ref-link").count() == 0
    assert panel.locator('.detail-references .ref-link[data-id="segments/page"]').count() == 1
    panel.locator('.formula-segment-scope .ref-link[data-id="segments/page"]').click()
    assert "segments%2Fpage" in browser_page.url


def _workspace_panel_report(
    tmp_path,
    *,
    state="references_found",
    count=101,
    time_quality="valid",
    age="older_than_24h",
    pack=None,
):
    snap = json.loads((FIXTURES / "cja_snapshot_messy.json").read_text())
    payload = build_payload_with_options(cja_adapt(snap))
    component = payload["components"][0]
    identity = {"type": component["type"], "id": component["id"]}
    projects = [
        {"id": f"p-{i}", "name": None if i == 0 else "<script>hostile</script>"}
        for i in range(count)
    ]
    if projects:
        projects[0]["id"] = "__proto__"
    row = {
        "component": identity,
        "state": state,
        "reason": "attempted_result",
        "time_quality": time_quality,
        "checked_at_utc": "2026-09-10T12:00:00Z",
        "age_at_generation": age,
        "limitations": ["<img src=x onerror=alert(1)>"],
        "component_limitations": ["<img src=x onerror=alert(1)>"],
        "result_index": 0,
        "project_count": count,
        "match_basis": "unverified_lookup" if state == "partial" else "exact_component_id",
    }
    payload["workspace_usage"] = {
        "evidence": {
            "target": {"platform": "cja", "ims_org_id": "test-org", "data_view_id": "test-view"},
            "collection": {
                "status": "complete",
                "project_scope": {"kind": "accessible_projects"},
                "permission_visibility": "unknown",
            },
            "results": [{"projects": projects}],
        },
        "display": [row],
        "summary": {"attempted": 1, "requested": 1, "complete": 1, "partial": 0, "failed": 0},
    }
    out = tmp_path / f"workspace-{state}-{time_quality}.html"
    out.write_text(render_payload(payload, **({"color_pack": pack} if pack else {})))
    return out, component


@pytest.mark.parametrize("pack", COLOR_PACK_CODES)
def test_workspace_panel_pages_safe_text_and_preserves_navigation(browser_page, tmp_path, pack):
    out, component = _workspace_panel_report(tmp_path, pack=pack)
    errors, requests = [], []

    def on_error(error):
        errors.append(error)

    def on_request(request):
        requests.append(request)

    browser_page.on("pageerror", on_error)
    browser_page.on("request", on_request)
    try:
        browser_page.goto(out.as_uri() + "#detail=" + quote(component["id"], safe=""))
        section = browser_page.locator(".workspace-usage")
        assert section.locator(".workspace-project").count() == 50
        assert section.locator(".workspace-project-page").evaluate(
            "el => Array.from(el.children).map(child => child.className)"
        ) == ["workspace-page-status", "workspace-pagination", "workspace-projects"]
        assert "Project references found (101)." in section.inner_text()
        assert "__proto__" in section.inner_text()
        assert "Name not supplied" in section.inner_text()
        assert section.locator("script, img, a").count() == 0
        assert "More than 24 hours old when this report was generated." in section.inner_text()
        old_hash = browser_page.evaluate("location.hash")
        next_button = section.get_by_role("button", name="Next", exact=True)
        next_button.focus()
        browser_page.keyboard.press("Enter")
        assert "Showing 51–100 of 101" in section.inner_text()
        browser_page.keyboard.press("Enter")
        assert "Showing 101–101 of 101" in section.inner_text()
        assert section.locator(".workspace-project").count() == 1
        assert browser_page.evaluate("document.activeElement.textContent") == "Previous"
        assert browser_page.evaluate("location.hash") == old_hash
        browser_page.click("#detail-close")
        browser_page.locator("#catalog-body tr").filter(has_text=component["id"]).first.click()
        assert section.locator(".workspace-project").count() == 50
        assert not errors
        assert len(requests) == 1
    finally:
        browser_page.remove_listener("pageerror", on_error)
        browser_page.remove_listener("request", on_request)


@pytest.mark.parametrize(
    "state, expected",
    [
        ("references_found", "Project references found (1)."),
        ("partial", "Possible project references returned by lookup"),
        ("no_references_found", "No project references found within the checked scope."),
        ("failed", "Lookup failed — no conclusion available."),
        ("not_checked", "Not checked — component was not included"),
    ],
)
def test_workspace_panel_states(browser_page, tmp_path, state, expected):
    out, component = _workspace_panel_report(
        tmp_path, state=state, count=1 if state in {"references_found", "partial"} else 0
    )
    browser_page.goto(out.as_uri() + "#detail=" + quote(component["id"], safe=""))
    text = browser_page.locator(".workspace-usage").inner_text()
    assert expected in text
    assert "Usage checked at" in text
    assert "Permission visibility" in text
    if state == "partial":
        assert "not recent project activity" not in text


def test_workspace_panel_absent_and_time_warnings(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json")
    browser_page.goto(out.as_uri())
    browser_page.locator("#catalog-body tr").first.click()
    assert (
        "Workspace usage was not collected or supplied."
        in browser_page.locator(".workspace-usage").inner_text()
    )
    for quality, expected in [
        ("missing", "Not supplied."),
        ("invalid", "Invalid timestamp supplied."),
        ("future", "Timestamp is after report generation; timing unverified."),
    ]:
        out, component = _workspace_panel_report(tmp_path, time_quality=quality, age=None)
        browser_page.goto(out.as_uri() + "#detail=" + quote(component["id"], safe=""))
        section = browser_page.locator(".workspace-usage")
        assert expected in section.inner_text()
        assert section.locator(".workspace-project").count() == 50


@pytest.mark.parametrize("platform", ["aa", "cja"])
def test_workspace_panel_coverage_partial_and_narrow_layout(browser_page, tmp_path, platform):
    out, component = _workspace_panel_report(tmp_path, state="partial", count=51)
    payload = extract_payload(out.read_text())
    usage = payload["workspace_usage"]
    row = usage["display"][0]
    row.update(match_basis="exact_component_id", failure="collection_error")
    usage["summary"].update(attempted=2, requested=3, complete=0, partial=1, failed=1)
    collection = usage["evidence"]["collection"]
    collection.update(
        status="partial",
        project_scope={"kind": "explicit_projects", "project_ids": ["p-1"]},
        limitations=["Collection stopped at its project budget."],
    )
    collection["retrieval"] = {
        "status": "partial",
        "started_at": "2026-09-10T11:00:00Z",
        "finished_at": "2026-09-10T12:00:00Z",
        "include_type": "explicit",
        "request_attempts": 3,
        "pages_fetched": 0,
        "projects_discovered": 2,
        "projects_fetched": 1,
        "projects_failed": 1,
        "limitations": ["A later request failed."],
    }
    if platform == "aa":
        usage["evidence"]["target"] = {
            "platform": "aa",
            "ims_org_id": "<b>org</b>",
            "global_company_id": "company",
            "rsid": "suite",
        }
    out.write_text(render_payload(payload))
    browser_page.set_viewport_size({"width": 390, "height": 844})
    try:
        browser_page.goto(out.as_uri() + "#detail=" + quote(component["id"], safe=""))
        section = browser_page.locator(".workspace-usage")
        text = section.inner_text()
        assert "Project references found (51); results are partial." in text
        assert "not recent project activity" in text
        assert "Explicit projects (1)" in text
        assert "API retrieval" in text
        assert "Component limits" in text
        collection_limits = section.locator(".workspace-collection-limits")
        assert collection_limits.count() == 1
        assert collection_limits.get_by_text("Collection-wide limits (2)", exact=True).is_visible()
        assert not collection_limits.evaluate("el => el.open")
        assert collection_limits.locator("li").count() == 2
        assert "Collection stopped at its project budget." in collection_limits.text_content()
        assert "A later request failed." in collection_limits.text_content()
        assert "collection_error" in text
        assert "Attempted 2 of 3 requested components" in text
        assert "0 complete; 1 partial; 1 failed" in text
        assert "supplied by report author" in text
        assert section.locator("b, img, script, a").count() == 0
        assert section.evaluate("el => el.scrollWidth <= el.clientWidth")
        if platform == "aa":
            assert "Company context" in text and "Report suite" in text
        browser_page.emulate_media(media="print")
        assert not section.get_by_role("button", name="Next", exact=True).is_visible()
    finally:
        browser_page.emulate_media(media="screen")
        browser_page.set_viewport_size({"width": 1280, "height": 720})


def test_workspace_panel_requested_missing_and_partial_empty(browser_page, tmp_path):
    for state, reason, expected in [
        ("not_checked", "no_result_collected", "requested, but no result was collected"),
        ("partial", "attempted_result", "no references returned; no conclusion available"),
    ]:
        out, component = _workspace_panel_report(tmp_path, state=state, count=0)
        payload = extract_payload(out.read_text())
        payload["workspace_usage"]["display"][0]["reason"] = reason
        out.write_text(render_payload(payload))
        browser_page.goto(out.as_uri() + "#detail=" + quote(component["id"], safe=""))
        section = browser_page.locator(".workspace-usage")
        assert expected in section.inner_text()
        assert section.locator(".workspace-project, .workspace-page-status").count() == 0


def test_workspace_panel_maximum_projects_and_prototype_component(browser_page, tmp_path):
    out, component = _workspace_panel_report(tmp_path, count=10_000)
    payload = extract_payload(out.read_text())
    payload["components"][0]["id"] = "__proto__"
    usage = payload["workspace_usage"]
    usage["display"][0]["component"]["id"] = "__proto__"
    hostile = '" & </script><img src=x onerror=alert(1)>\u202e' + "x" * 180
    usage["evidence"]["results"][0]["projects"][0]["name"] = hostile
    out.write_text(render_payload(payload))
    browser_page.goto(out.as_uri() + "#detail=__proto__")
    section = browser_page.locator(".workspace-usage")
    assert section.locator(".workspace-project").count() == 50
    assert "Showing 1–50 of 10000" in section.inner_text()
    assert hostile in section.inner_text()
    assert section.locator("img, script, a").count() == 0
    assert browser_page.locator(".detail-id").inner_text() == "__proto__"
    section.get_by_role("button", name="Next", exact=True).click()
    assert section.locator(".workspace-project").count() == 50
    assert "Showing 51–100 of 10000" in section.inner_text()


@pytest.mark.parametrize("kind", ["added", "removed", "modified"])
def test_changes_keyboard_paging_preserves_expansion(browser_page, tmp_path, kind):
    _, new = _compare_pair()
    payload = build_payload_with_options(cja_adapt(new))
    payload["changes"] = {
        "baseline": {"source": "baseline.json", "taken_at": None},
        "added": [],
        "removed": [],
        "modified": [],
    }
    payload["changes"][kind] = [
        {
            "id": f"test/{i}",
            "name": f"Change {i}",
            "type": "metric",
            "fields": [{"field": "name", "old": "before", "new": "after"}],
        }
        for i in range(620)
    ]
    out = tmp_path / "paging.html"
    out.write_text(render_payload(payload), encoding="utf-8")
    browser_page.goto(out.as_uri() + "#view=changes")
    if kind == "modified":
        browser_page.locator("#changes-body summary").first.click()
    browser_page.locator("#changes-show-next").focus()
    browser_page.keyboard.press("Enter")
    assert browser_page.locator("#changes-body .change-row").count() == 500
    if kind == "modified":
        assert browser_page.locator("#changes-body details").first.get_attribute("open") is not None
    assert browser_page.locator("#changes-show-next").evaluate(
        "el => el === document.activeElement"
    )
    browser_page.keyboard.press("Enter")
    assert browser_page.locator("#changes-body .change-row").count() == 620
    assert browser_page.locator("#changes-status").evaluate("el => el === document.activeElement")
    browser_page.click('.view-button[data-view="catalog"]')
    browser_page.click('.view-button[data-view="changes"]')
    assert browser_page.locator("#changes-body .change-row").count() == 620
    if kind == "modified":
        assert browser_page.locator("#changes-body details").first.get_attribute("open") is not None
    browser_page.fill("#changes-search", "Change 619")
    _wait_for_change_rows(browser_page, 1)
    assert browser_page.locator("#changes-body .change-row").count() == 1
    browser_page.fill("#changes-search", "")
    _wait_for_change_rows(browser_page, 250)
    assert browser_page.locator("#changes-body .change-row").count() == 250
    assert browser_page.locator("#changes-body details[open]").count() == 0
    browser_page.locator("#changes-show-next").focus()
    browser_page.keyboard.press("Enter")
    assert browser_page.locator("#changes-body .change-row").count() == 500


@pytest.mark.parametrize("kind", ["added", "removed", "modified"])
def test_trend_keyboard_paging_retains_interval_state(browser_page, tmp_path, kind):
    interval_data = {"from": "before", "to": "after", "added": [], "removed": [], "modified": []}
    interval_data.update(
        {key: [f"{key}/{i}" for i in range(250)] for key in ("added", "removed", "modified")}
    )
    out = _render_trend(tmp_path, "paging_trend.html", intervals=[interval_data] * 60)
    browser_page.goto(out.as_uri() + "#view=trend")
    assert browser_page.locator("#trend-log details").count() == 59
    interval = browser_page.locator("#trend-log details").first
    interval.locator("summary").click()
    button = interval.locator(f'button[data-kind="{kind}"]')
    button.focus()
    browser_page.keyboard.press("Enter")
    assert interval.locator(".trend-id").count() == 400
    assert button.evaluate("el => el === document.activeElement")
    browser_page.keyboard.press("Enter")
    assert interval.locator(".trend-id").count() == 450
    assert interval.get_attribute("open") is not None
    assert interval.locator("summary").evaluate("el => el === document.activeElement")
    assert interval.locator(".trend-show-next").count() == 2
    browser_page.keyboard.press("Enter")
    assert interval.get_attribute("open") is None
    browser_page.keyboard.press("Enter")
    assert interval.locator(".trend-id").count() == 450
    browser_page.click('.view-button[data-view="catalog"]')
    browser_page.click('.view-button[data-view="trend"]')
    assert interval.locator(".trend-id").count() == 450


def test_catalog_keyboard_sort_open_and_close(browser_page, tmp_path):
    """Sorting, opening a row, and closing the panel all work from the keyboard."""
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "keyboard.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)

    current = browser_page.locator('.view-button[aria-current="page"]')
    assert current.get_attribute("data-view") == "catalog"
    assert browser_page.locator("#detail-panel").evaluate("el => el.inert") is True

    used_by = browser_page.locator('th[data-sort="in_degree"]')
    assert used_by.get_attribute("aria-sort") is None
    used_by.locator(".sort-button").press("Enter")
    assert used_by.get_attribute("aria-sort") == "descending"
    used_by.locator(".sort-button").press("Space")
    assert used_by.get_attribute("aria-sort") == "ascending"
    assert browser_page.locator("th[aria-sort]").count() == 1
    # Sort glyphs are visual only; aria-sort carries the state.
    assert browser_page.get_by_role("button", name="Used by", exact=True).count() == 1

    # Open a component that uses others, so the panel has references to follow.
    source_id = browser_page.evaluate(
        "JSON.parse(document.getElementById('sdr-data').textContent).graph.edges[0].source"
    )
    first_open = browser_page.locator(f'#catalog-body tr[data-id="{source_id}"] .row-open')
    row_id = source_id
    first_open.press("Enter")
    browser_page.wait_for_selector("#detail-panel.is-open", timeout=5_000)
    assert browser_page.evaluate("document.activeElement.id") == "detail-close"
    assert "detail=" in browser_page.evaluate("location.hash")
    assert browser_page.locator("#detail-panel").evaluate("el => el.inert") is False
    assert browser_page.locator("#catalog-view").evaluate("el => el.inert") is True
    assert browser_page.locator(".view-nav").evaluate("el => el.inert") is True

    # Following a reference inside the panel keeps focus in the panel.
    ref_link = browser_page.locator("#detail-body button.ref-link").first
    ref_link.press("Enter")
    assert browser_page.locator("#detail-panel.is-open").count() == 1
    assert browser_page.evaluate("document.activeElement.id") == "detail-close"

    # Focus leaves the panel before the panel is hidden from assistive tech.
    browser_page.evaluate(
        """() => {
          const panel = document.getElementById('detail-panel');
          const set = panel.setAttribute.bind(panel);
          window.__hiddenWithFocus = null;
          panel.setAttribute = (name, value) => {
            if (name === 'aria-hidden' && value === 'true' && window.__hiddenWithFocus === null) {
              window.__hiddenWithFocus = panel.contains(document.activeElement);
            }
            set(name, value);
          };
        }"""
    )
    browser_page.keyboard.press("Escape")
    browser_page.wait_for_selector("#detail-panel:not(.is-open)", state="attached")
    assert browser_page.evaluate("window.__hiddenWithFocus") is False
    assert browser_page.locator("#detail-panel").evaluate("el => el.inert") is True
    assert browser_page.locator("#catalog-view").evaluate("el => el.inert") is False
    assert (
        browser_page.evaluate(
            "document.activeElement.classList.contains('row-open') && "
            "document.activeElement.closest('tr').getAttribute('data-id')"
        )
        == row_id
    )
    # Escape with the panel already closed leaves focus and the URL alone.
    hash_before = browser_page.evaluate("location.hash")
    browser_page.keyboard.press("Escape")
    assert browser_page.evaluate("location.hash") == hash_before
    assert browser_page.evaluate("document.activeElement.classList.contains('row-open')")

    browser_page.locator('.view-button[data-view="graph"]').press("Enter")
    assert current.get_attribute("data-view") == "graph"
    assert browser_page.locator(".view-button[aria-current]").count() == 1


def test_type_filter_chip_toggles_from_keyboard(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_messy.json", "chips.html")
    browser_page.goto(out.as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
    metric = browser_page.locator('#type-filter input[value="metric"]')
    metric.focus()
    assert browser_page.evaluate("document.activeElement.value") == "metric"
    browser_page.keyboard.press("Space")
    assert metric.is_checked() is False
    assert browser_page.locator("#catalog-body tr[data-id] .dot-metric").count() == 0

    # A mouse click on the chip label toggles exactly once.
    browser_page.locator('#type-filter label.chip:has(input[value="metric"])').click()
    assert metric.is_checked() is True

    browser_page.locator('.view-button[data-view="graph"]').click()
    graph_metric = browser_page.locator('#graph-type-filter input[value="metric"]')
    graph_metric.focus()
    assert browser_page.evaluate("document.activeElement.value") == "metric"
    browser_page.keyboard.press("Space")
    assert graph_metric.is_checked() is False


LONG_UNBROKEN = "VeryLongUnbrokenComponentNameForOverflowTestingPurposesOnlyXYZ"


def test_narrow_catalog_renders_rows_as_cards(browser_page, tmp_path):
    """At phone width the catalog stacks each row and never scrolls sideways."""
    snap = json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8"))
    snap["metrics"][0]["name"] = LONG_UNBROKEN
    snap["metrics"][0]["id"] = "metrics/" + LONG_UNBROKEN.lower()
    out = tmp_path / "narrow.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    original = browser_page.viewport_size
    browser_page.set_viewport_size({"width": 390, "height": 844})
    try:
        browser_page.goto(out.as_uri())
        browser_page.wait_for_selector("#catalog-body tr", state="attached", timeout=10_000)
        row = browser_page.locator("#catalog-body tr[data-id]").first
        assert row.locator("td.col-modified").is_visible()
        assert not row.locator("td.col-owner").is_visible()
        assert not row.locator("td.col-tags").is_visible()
        name_box = row.locator("td.col-name").bounding_box()
        type_box = row.locator("td.col-type").bounding_box()
        assert type_box["y"] >= name_box["y"] + name_box["height"] - 1
        assert browser_page.locator('th[data-sort="modified_at"] .sort-button').is_visible()

        # Headers stay paired with the visible cells: the description header is
        # visually hidden but still in the table, and the card labels are not read.
        description_th = browser_page.locator("th.col-description")
        assert description_th.evaluate("el => getComputedStyle(el).display") != "none"
        assert description_th.bounding_box()["width"] <= 1
        assert "Used by" not in row.locator("td.col-refs").aria_snapshot()

        # A long unbroken name wraps inside its card instead of scrolling.
        browser_page.fill("#search-input", LONG_UNBROKEN[:20])
        browser_page.wait_for_function(
            "document.querySelectorAll('#catalog-body tr[data-id]').length === 1"
        )
        assert browser_page.evaluate("document.documentElement.scrollWidth") <= 390
        assert browser_page.evaluate(
            "(w => w.scrollWidth <= w.clientWidth)(document.querySelector('.catalog-table-wrap'))"
        )

        # Printing keeps the full table even when the page is narrow, prints only
        # the active sort arrow, and gives the reference notes the print border.
        browser_page.emulate_media(media="print")
        printed = browser_page.evaluate(
            """() => ({
              table: getComputedStyle(document.querySelector('.catalog-table')).display,
              unsorted: getComputedStyle(
                document.querySelector('th.sortable:not(.is-sorted) .sort-button'), '::after'
              ).content,
              notes: getComputedStyle(document.querySelector('.reference-notes')).borderTopColor,
              rule: getComputedStyle(document.querySelector('.catalog-table thead th')).borderBottomColor,
            })"""
        )
        assert printed["table"] == "table"
        assert printed["unsorted"] == "none"
        assert printed["notes"] == printed["rule"]
    finally:
        browser_page.emulate_media(media="screen")
        browser_page.set_viewport_size(original)


def test_narrow_truncated_catalog_and_graph_search(browser_page, tmp_path):
    """On phones the truncation row stays centered and the graph search gets a full row."""
    snap = {
        "metadata": {"Data View ID": "dv-many", "Generated At": "2026-04-01T00:00:00Z"},
        "metrics": [{"id": f"metrics/m{i}", "name": f"Metric {i}"} for i in range(1005)],
        "dimensions": [],
    }
    out = tmp_path / "narrow-many.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    original = browser_page.viewport_size
    browser_page.set_viewport_size({"width": 390, "height": 844})
    try:
        browser_page.goto(out.as_uri())
        cell = browser_page.locator("#catalog-body tr.catalog-truncated td")
        cell.wait_for(state="attached", timeout=10_000)
        style = cell.evaluate(
            "el => { const s = getComputedStyle(el); return [s.textAlign, s.paddingTop]; }"
        )
        assert style == ["center", "14px"]

        browser_page.locator('.view-button[data-view="graph"]').click()
        field = browser_page.locator("#graph-search")
        field.wait_for(state="visible", timeout=10_000)
        row_box = browser_page.locator(".graph-search-row").bounding_box()
        assert field.bounding_box()["width"] >= row_box["width"] - 1
        assert browser_page.evaluate("document.documentElement.scrollWidth") <= 390
    finally:
        browser_page.set_viewport_size(original)


def test_narrow_changes_view_wraps_long_names(browser_page, tmp_path):
    def snap(metrics):
        return {
            "metadata": {"Data View ID": "dv-narrow", "Generated At": "2026-04-01T00:00:00Z"},
            "metrics": metrics,
            "dimensions": [],
        }

    long_id = "metrics/" + LONG_UNBROKEN.lower()
    old = snap([{"id": long_id, "name": LONG_UNBROKEN + "Old", "description": "short"}])
    new = snap(
        [
            {"id": long_id, "name": LONG_UNBROKEN + "Old", "description": LONG_UNBROKEN * 2},
            {"id": "metrics/m2", "name": LONG_UNBROKEN, "description": "d"},
        ]
    )
    out = _render_compare(tmp_path, "narrow-changes.html", old, new)
    original = browser_page.viewport_size
    browser_page.set_viewport_size({"width": 390, "height": 844})
    try:
        browser_page.goto(out.as_uri() + "#view=changes")
        browser_page.wait_for_selector("#changes-body .change-row", timeout=10_000)
        assert browser_page.evaluate("document.documentElement.scrollWidth") <= 390
        summary = browser_page.locator("details.change-modified summary").first
        # A long modified name wraps beside the field count, not over it.
        link_box = summary.locator(".change-link, .change-static").first.bounding_box()
        count_box = summary.locator(".change-field-count").bounding_box()
        assert count_box["y"] < link_box["y"] + 24
        assert count_box["x"] >= link_box["x"] + link_box["width"]
        assert count_box["x"] + count_box["width"] <= 390
        summary.click()
        assert browser_page.evaluate("document.documentElement.scrollWidth") <= 390
        baseline = browser_page.locator(".changes-baseline").bounding_box()
        added = browser_page.locator(".change-count-added").bounding_box()
        assert baseline["y"] > added["y"]
        row = browser_page.locator(".change-added").first
        name_box = row.locator(".change-name").bounding_box()
        id_box = row.locator(".row-id").bounding_box()
        assert id_box["y"] >= name_box["y"] + name_box["height"] - 1
    finally:
        browser_page.set_viewport_size(original)


def _many_metrics(count: int) -> dict:
    snap = json.loads((FIXTURES / "cja_snapshot_minimal.json").read_text(encoding="utf-8"))
    snap = {key: snap[key] for key in ("metadata", "data_view")}
    snap["metrics"] = [
        {
            "id": f"metrics/m{index:04d}",
            "name": f"Metric {index:04d}",
            "description": "Long text. " * 200,
        }
        for index in range(count)
    ]
    snap["dimensions"] = []
    return snap


def _render_many_metrics(tmp_path: Path, count: int, name: str) -> Path:
    out = tmp_path / name
    out.write_text(render(cja_adapt(_many_metrics(count))), encoding="utf-8")
    return out


def test_detail_panel_starts_each_component_at_its_name(browser_page, tmp_path):
    browser_page.set_viewport_size({"width": 1280, "height": 500})
    browser_page.goto(_render_many_metrics(tmp_path, 3, "panel-top.html").as_uri())
    panel = browser_page.locator("#detail-panel")
    browser_page.locator(".row-open").nth(0).click()
    panel.evaluate("node => { node.scrollTop = node.scrollHeight; }")
    assert panel.evaluate("node => node.scrollTop") > 100
    browser_page.keyboard.press("Escape")
    browser_page.locator(".row-open").nth(1).click()
    assert browser_page.locator(".detail-name").inner_text() == "Metric 0001"
    assert panel.evaluate("node => node.scrollTop") == 0


def test_show_all_moves_focus_to_the_first_added_row(browser_page, tmp_path):
    browser_page.goto(_render_many_metrics(tmp_path, 1005, "show-all.html").as_uri())
    browser_page.locator("#show-all-rows").press("Enter")
    assert browser_page.locator(".row-open").count() == 1005
    assert browser_page.evaluate("document.activeElement.textContent") == "Metric 1000"


def test_switching_views_starts_at_the_top(browser_page, tmp_path):
    browser_page.set_viewport_size({"width": 1280, "height": 500})
    old, new = _compare_pair()
    out = _render_compare(tmp_path, "view-top.html", old, new)
    browser_page.goto(out.as_uri())
    browser_page.evaluate("document.body.style.minHeight = '5000px'; window.scrollTo(0, 3000)")
    browser_page.locator('.view-button[data-view="changes"]').click()
    nav_bottom = browser_page.locator(".view-nav").evaluate(
        "node => node.getBoundingClientRect().bottom"
    )
    top = browser_page.locator("#changes-view").evaluate("node => node.getBoundingClientRect().top")
    assert abs(top - nav_bottom) <= 1


def test_each_row_of_a_derived_field_opens_itself(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_derived_shared_ids.json", "derived-rows.html")
    browser_page.goto(out.as_uri())
    rows = browser_page.locator('tr[data-id="metrics/example_derived_flag"]')
    assert rows.count() == 2
    seen = set()
    for index in range(2):
        row_type = rows.nth(index).locator(".col-type").inner_text()
        rows.nth(index).locator(".row-open").click()
        panel_type = browser_page.locator(".detail-eyebrow").inner_text()
        assert panel_type.lower() == row_type.lower()
        seen.add(panel_type.lower())
        browser_page.keyboard.press("Escape")
    assert len(seen) == 2


def test_long_ids_wrap_in_the_detail_panel(browser_page, tmp_path):
    browser_page.set_viewport_size({"width": 390, "height": 844})
    snap = _many_metrics(1)
    long_id = "variables/_experience.analytics.customDimensions.eVars.eVar1"
    snap["dimensions"] = [{"id": long_id, "name": long_id}]
    snap["segments"] = {
        "segments": [
            {
                "segment_id": "s_long",
                "segment_name": "Long",
                "definition_json": json.dumps(
                    {
                        "func": "segment",
                        "container": {
                            "func": "container",
                            "context": "hits",
                            "pred": {
                                "func": "streq",
                                "str": "x",
                                "val": {"func": "attr", "name": long_id},
                            },
                        },
                    }
                ),
            }
        ]
    }
    out = tmp_path / "long-ids.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    browser_page.goto(out.as_uri())
    for component in ["s_long", long_id]:
        browser_page.locator(f'tr[data-id="{component}"] .row-open').click()
        assert long_id in browser_page.locator("#detail-body").inner_text()
        assert browser_page.locator("#detail-panel").evaluate(
            "node => node.scrollWidth <= node.clientWidth"
        )
        browser_page.keyboard.press("Escape")


def test_change_headings_count_every_match(browser_page, tmp_path):
    out = _render_many_changes(tmp_path, "heading-counts.html")
    browser_page.goto(out.as_uri())
    browser_page.locator('.view-button[data-view="changes"]').click()
    heading = browser_page.locator(".change-group-title").first.text_content()
    added = browser_page.locator(".change-count-added").text_content()
    total = added.split(" ")[0].lstrip("+")
    assert heading == f"Added (250 of {total})"


def test_a_link_to_each_row_of_a_derived_field_opens_that_row(browser_page, tmp_path):
    out = _render_to(tmp_path, "cja_snapshot_derived_shared_ids.json", "links.html")
    browser_page.goto(out.as_uri())
    rows = browser_page.evaluate(
        "Array.from(document.querySelectorAll('#catalog-body tr[data-id]'))"
        ".map(row => [row.dataset.id, row.dataset.type])"
    )
    shared = next(id_ for id_, type_ in rows if type_ == "derived_field")
    types = [type_ for id_, type_ in rows if id_ == shared]
    assert len(types) == 2
    for type_ in types:
        browser_page.goto(out.as_uri())
        browser_page.locator(f'tr[data-id="{shared}"][data-type="{type_}"] .row-open').click()
        opened = browser_page.locator(".detail-eyebrow").inner_text()
        link = browser_page.url
        # Links from before this parameter existed keep their meaning.
        assert ("detail_type" in link) is (type_ != "derived_field")
        browser_page.goto("about:blank")
        browser_page.goto(link)
        assert browser_page.locator(".detail-eyebrow").inner_text() == opened
    browser_page.goto("about:blank")
    browser_page.goto(out.as_uri() + f"#detail={quote(shared, safe='')}&detail_type=nonsense")
    assert browser_page.locator("#detail-panel").get_attribute("aria-hidden") == "false"


@pytest.mark.parametrize("still_matches", [True, False])
def test_closing_returns_to_a_row_that_a_pending_search_replaced(
    browser_page, tmp_path, still_matches
):
    out = _render_to(tmp_path, "cja_snapshot_clean.json", "pending.html")
    browser_page.goto(out.as_uri())
    # Start the search and open the row in one step, before the search has run.
    opened = browser_page.evaluate(
        """matches => {
          const row = document.querySelector('#catalog-body tr[data-id]');
          const search = document.getElementById('search-input');
          search.value = matches ? row.dataset.id : 'no component has this text';
          search.dispatchEvent(new Event('input'));
          const button = row.querySelector('.row-open');
          button.focus();
          button.click();
          return row.dataset.id;
        }""",
        still_matches,
    )
    browser_page.wait_for_function(
        "document.getElementById('result-count').textContent.includes(' of ')"
    )
    browser_page.keyboard.press("Escape")
    focused = browser_page.evaluate(
        "[document.activeElement.id, document.activeElement.closest('tr')?.dataset.id]"
    )
    assert focused == (["", opened] if still_matches else ["search-input", None])


@pytest.mark.parametrize("width", [390, 1280])
def test_long_ids_wrap_in_every_view(browser_page, tmp_path, width):
    from sdr_visualizer.adapters.cja import adapt

    long_id = "variables/_exampletenant.commerce." + "checkoutPaymentMethod" * 6

    def implementation(names):
        metric = {"func": "metric", "name": long_id}
        return adapt(
            {
                "metadata": {"Data View ID": "dv", "Data View Name": "D"},
                "metrics": [{"id": long_id, "name": names[0]}],
                "dimensions": [{"id": f"{long_id}{n}", "name": n} for n in names],
                "calculated_metrics": {
                    "metrics": [
                        {
                            "metric_id": "cm",
                            "metric_name": "Rate",
                            "definition_json": {"func": "divide", "col1": metric, "col2": metric},
                        }
                    ]
                },
                "segments": {
                    "segments": [
                        {
                            "segment_id": "s",
                            "segment_name": "S",
                            "dimension_references": [f"{long_id}Missing"],
                            "definition_json": {"func": "segment-ref", "id": long_id},
                        }
                    ]
                },
            }
        )

    old, new = implementation(["a"]), implementation(["b", "c"])
    payload = build_payload_with_options(new)
    payload["changes"] = diff_implementations(old, new)
    payload["trend"] = build_trend([old, new], capped=False)
    out = tmp_path / "wrap.html"
    out.write_text(render_payload(payload), encoding="utf-8")
    browser_page.set_viewport_size({"width": width, "height": 844})
    try:
        for detail in ("cm", "s"):
            browser_page.goto("about:blank")
            browser_page.goto(out.as_uri() + "#detail=" + detail)
            assert browser_page.locator("#detail-panel").evaluate(
                "panel => panel.scrollWidth <= panel.clientWidth"
            )
        for view, opener in (("changes", ".change-modified summary"), ("trend", "summary")):
            browser_page.goto("about:blank")
            browser_page.goto(out.as_uri() + "#view=" + view)
            browser_page.locator(f"#{view}-view {opener}").first.click(position={"x": 4, "y": 6})
            assert browser_page.evaluate(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )
    finally:
        browser_page.set_viewport_size({"width": 1280, "height": 720})


def test_segment_tags_show_in_the_catalog_and_in_search(browser_page, tmp_path):
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    segment = snap["segments"]["segments"][0]
    segment["tags"] = ["Checkout <b>team</b>"]
    out = tmp_path / "tags.html"
    out.write_text(render(cja_adapt(snap)), encoding="utf-8")
    browser_page.goto(out.as_uri())
    browser_page.fill("#search-input", "checkout <b>team")
    browser_page.wait_for_function(
        "document.querySelectorAll('#catalog-body tr[data-id]').length === 1"
    )
    row = browser_page.locator("#catalog-body tr[data-id]")
    assert row.get_attribute("data-type") == "segment"
    assert row.locator(".tag").inner_text() == "Checkout <b>team</b>"
    row.locator(".row-open").click()
    assert "Checkout <b>team</b>" in browser_page.locator("#detail-body").inner_text()


def test_filtering_in_place_gives_the_same_table_as_a_new_page(browser_page, tmp_path):
    """The table keeps rows that still match, so its content must not drift."""
    out = _render_to(tmp_path, "cja_snapshot_large.json")
    table = """() => [document.getElementById('catalog-body').innerHTML,
        document.getElementById('result-count').textContent]"""
    browser_page.goto(out.as_uri())
    # Unchanged, narrower, wider, disjoint, empty, and back over the 1,000-row cap.
    steps = ["", "metric", "metric 1", "metric 10", "metric 1", "segment", "zzz", "seg", "m", ""]
    tables = []
    for query in steps:
        browser_page.evaluate("(query) => window.__sdrPerf.timeFilter(query)", query)
        tables.append(browser_page.evaluate(table))
    # A new sort draws every row again, and the next filter starts from that order.
    browser_page.locator('th[data-sort="in_degree"] button').click()
    browser_page.evaluate("window.__sdrPerf.timeFilter('m')")
    tables.append(browser_page.evaluate(table))
    order = browser_page.locator('th[data-sort="in_degree"]').get_attribute("aria-sort")

    assert ["catalog-truncated" in html for html, _ in tables].count(True) >= 2
    assert len({html for html, _ in tables}) > 4
    urls = [f"{out.as_uri()}#q={quote(query)}" for query in steps]
    urls.append(f"{out.as_uri()}#q=m&sort=in_degree&dir={order.removesuffix('ending')}")
    for url, expected in zip(urls, tables, strict=True):
        browser_page.goto("about:blank")
        browser_page.goto(url)
        assert browser_page.evaluate(table) == expected, url


def test_filtering_keeps_the_rows_that_still_match(browser_page, tmp_path):
    browser_page.goto(_render_to(tmp_path, "cja_snapshot_clean.json").as_uri())
    browser_page.evaluate("""() => {
        document.querySelectorAll('#catalog-body tr').forEach(row => { row.kept = true; });
        document.querySelector('#type-filter input[value="segment"]').click();
    }""")
    kept = "Array.from(document.querySelectorAll('#catalog-body tr')).map(row => row.kept === true)"
    browser_page.wait_for_function(
        "!document.querySelector('#catalog-body tr[data-type=\"segment\"]')"
    )
    assert all(browser_page.evaluate(kept))
    # The rows that come back are new, and the others stay as they are.
    browser_page.evaluate(
        """document.querySelector('#type-filter input[value="segment"]').click()"""
    )
    browser_page.wait_for_selector('#catalog-body tr[data-type="segment"]', state="attached")
    assert set(browser_page.evaluate(kept)) == {True, False}


def _render_large_graph(tmp_path: Path) -> Path:
    """Just over the size where the layout waits for the first paint, with edges."""
    spec = importlib.util.spec_from_file_location(
        "generate_large_fixture", REPO / "scripts" / "generate_large_fixture.py"
    )
    assert spec and spec.loader
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    out = tmp_path / "large-graph.html"
    out.write_text(render(cja_adapt(generator.build_snapshot(scale=4.2))), encoding="utf-8")
    return out


def _open_graph_and_watch_frames(page, html: Path) -> dict:
    """Read the graph at once, at the end of the first frame, and when it rests."""
    page.goto("about:blank")
    page.goto(html.as_uri())
    page.wait_for_selector("#catalog-body tr", state="attached")
    page.click('.view-button[data-view="graph"]')
    return page.evaluate(
        """() => new Promise((resolve, reject) => {
          setTimeout(() => reject(new Error('the layout did not come to rest')), 60000);
          document.getElementById('graph-render-anyway').click();
          const nodes = Array.from(document.querySelectorAll('#graph-canvas g.graph-node'));
          const read = () => nodes.map(node => node.getAttribute('transform')).join('|');
          const atOnce = read();
          const places = new Set(nodes.map(node => node.getAttribute('transform')));
          const edges = Array.from(document.querySelectorAll('#graph-canvas line.graph-edge'));
          const loose = edges.filter(edge => ['1', '2'].some(end => !places.has(
            `translate(${edge.getAttribute('x' + end)},${edge.getAttribute('y' + end)})`))).length;
          const canvas = document.querySelector('#graph-canvas').getBoundingClientRect();
          const points = nodes.map(node => node.getAttribute('transform').match(/[^(,)]+/g));
          const mean = at => points.reduce((sum, p) => sum + Number(p[at]), 0) / points.length;
          const offset = [mean(1) - canvas.width / 2, mean(2) - canvas.height / 2];
          let firstFrame = null, last = '', same = 0;
          const step = () => {
            const now = read();
            same = now === last && now !== atOnce ? same + 1 : 0;
            last = now;
            if (same > 20) {
              resolve({ nodes: nodes.length, edges: edges.length, loose, offset,
                        atOnce, firstFrame, layout: now });
            } else requestAnimationFrame(step);
          };
          requestAnimationFrame(() => {
            // A resize observer reports after all frame callbacks and before the paint.
            new ResizeObserver((_, observer) => {
              observer.disconnect();
              firstFrame = read();
              requestAnimationFrame(step);
            }).observe(document.body);
          });
        })"""
    )


def test_a_large_graph_shows_before_its_layout_runs(browser_page, tmp_path):
    """One layout step of a large graph is slow, so the first frame does not wait for it."""
    out = _render_large_graph(tmp_path)
    source = out.read_text(encoding="utf-8")
    # The same graph with a short warm start, as every graph up to the limit has.
    nodes = extract_payload(source)["meta"]["component_count"]
    for old, new in (
        ("var WARM_MAX_NODES = 5000;", f"var WARM_MAX_NODES = {nodes};"),
        ("var WARM_BUDGET_MS = 150;", "var WARM_BUDGET_MS = 20;"),
    ):
        assert source.count(old) == 1
        source = source.replace(old, new)
    warm = tmp_path / "warm.html"
    warm.write_text(source, encoding="utf-8")

    first = _open_graph_and_watch_frames(browser_page, out)
    warmed = _open_graph_and_watch_frames(browser_page, warm)
    assert first["nodes"] == nodes > 5000
    # The warm start ran before its first drawing, so its nodes are in the middle too.
    assert warmed["offset"] == pytest.approx([0, 0], abs=5)
    assert first["edges"] > 300
    # No step ran before the first paint. The nodes show where they start, around the
    # middle, and every edge ends at its nodes.
    assert first["atOnce"] != warmed["atOnce"]
    assert first["firstFrame"] == first["atOnce"]
    assert first["offset"] == pytest.approx([0, 0], abs=5)
    assert first["loose"] == 0
    # The layout then runs, and ends where a graph with a warm start ends.
    assert first["layout"] != first["atOnce"]
    assert first["layout"] == warmed["layout"]


def test_a_drag_before_the_layout_starts_keeps_the_node_at_the_pointer(browser_page, tmp_path):
    """The first drawing of a large graph is shifted; a drag must start from what shows."""
    browser_page.goto(_render_large_graph(tmp_path).as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached")
    browser_page.click('.view-button[data-view="graph"]')
    moved = browser_page.evaluate(
        """() => new Promise((resolve, reject) => {
          setTimeout(() => reject(new Error('the node did not move')), 30000);
          document.getElementById('graph-render-anyway').click();
          const node = document.querySelectorAll('#graph-canvas g.graph-node')[3];
          const at = () => node.getAttribute('transform').match(/[^(,)]+/g).slice(1).map(Number);
          const start = at();
          const mouse = (type, target, dx) => target.dispatchEvent(new MouseEvent(type, {
            bubbles: true, cancelable: true, view: window, button: 0,
            clientX: 300 + dx, clientY: 300,
          }));
          mouse('mousedown', node, 0);
          mouse('mousemove', window, 40);
          const step = () => {
            const now = at();
            if (now[0] === start[0]) return requestAnimationFrame(step);
            mouse('mouseup', window, 40);
            resolve([now[0] - start[0], now[1] - start[1]]);
          };
          requestAnimationFrame(step);
        })"""
    )
    assert moved == pytest.approx([40, 0], abs=1)


def _open_settled_graph(page, html: Path, far: bool = False) -> tuple[int, float, float]:
    """Open the graph and wait for rest. Return a node that shows, and its middle."""
    page.goto(html.as_uri())
    page.click('.view-button[data-view="graph"]')
    canvas = page.locator("#graph-canvas")
    canvas.scroll_into_view_if_needed()
    _graph_at_rest(page)
    if far:
        box = canvas.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(0, 700)
        page.wait_for_function("document.querySelector('#graph-canvas > g').getScreenCTM().a < 0.5")
    # The smallest symbol that no other one covers, away from the edges.
    return tuple(
        page.evaluate(
            """() => {
              const canvas = document.getElementById('graph-canvas').getBoundingClientRect();
              return Array.from(document.querySelectorAll('#graph-canvas g.graph-node path'))
                .map((path, index) => {
                  const box = path.getBoundingClientRect();
                  const x = box.x + box.width / 2, y = box.y + box.height / 2;
                  const near = 60;
                  const inside = x > canvas.left + near && x < canvas.right - near
                    && y > Math.max(canvas.top, 0) + near
                    && y < Math.min(canvas.bottom, innerHeight) - near;
                  const shows = inside && document.elementFromPoint(x, y) === path;
                  return { found: [index, x, y], size: box.width, shows };
                })
                .filter(node => node.shows)
                .sort((a, b) => a.size - b.size)[0].found;
            }"""
        )
    )


def _graph_places(page) -> list[str]:
    return page.evaluate(
        """() => Array.from(document.querySelectorAll('#graph-canvas g.graph-node'))
          .map(node => node.getAttribute('transform'))"""
    )


def _graph_frames(page, count: int = 4) -> None:
    """Let the page draw. The layout runs in the frames, and a slow machine has fewer."""
    page.evaluate(
        """async count => {
          for (let i = 0; i < count; i++) await new Promise(requestAnimationFrame);
        }""",
        count,
    )


def _graph_at_rest(page) -> list[str]:
    page.evaluate(
        """async () => {
          const read = () => Array.from(document.querySelectorAll('#graph-canvas g.graph-node'))
            .map(node => node.getAttribute('transform')).join('|');
          for (let round = 0; round < 40; round++) {
            const before = read();
            for (let i = 0; i < 20; i++) await new Promise(requestAnimationFrame);
            if (read() === before) return;
          }
          throw new Error('the graph did not come to rest');
        }"""
    )
    return _graph_places(page)


def _radial_graph(tmp_path: Path) -> Path:
    raw = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    families = ("dimensions", "metrics", "derived_fields", "segments", "calculated_metrics")
    raw = {key: [] if key in families else value for key, value in raw.items()}
    raw["metrics"] = [{"id": f"metrics/m{index}", "name": f"M{index}"} for index in range(8)]
    out = tmp_path / "radial.html"
    out.write_text(render(cja_adapt(raw)), encoding="utf-8")
    return out


_DETAIL_IS_OPEN = "document.getElementById('detail-panel').classList.contains('is-open')"


@pytest.mark.parametrize("graph", ["near", "far", "radial"])
def test_a_click_on_a_node_may_move_up_to_four_pixels(browser_page, tmp_path, graph):
    """It opens the details and leaves the layout alone, also off the small symbol."""
    page = browser_page
    out = _radial_graph(tmp_path) if graph == "radial" else None
    out = out or _render_to(tmp_path, "cja_snapshot_clean.json")
    node, x, y = _open_settled_graph(page, out, far=graph == "far")
    settled = _graph_places(page)
    for dx, dy in ((0, 0), (1, 0), (0, 4), (-4, 0)):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy)
        page.mouse.up()
        _graph_frames(page)
        assert page.evaluate(_DETAIL_IS_OPEN), (dx, dy)
        assert _graph_places(page) == settled, (dx, dy)
        page.keyboard.press("Escape")
        assert not page.evaluate(_DETAIL_IS_OPEN)


@pytest.mark.parametrize("graph", ["near", "far", "radial"])
@pytest.mark.parametrize("move", [(5, 0), (0, -5), (0, 40)])
def test_a_longer_move_drags_the_node(browser_page, tmp_path, graph, move):
    """It wakes the layout, opens nothing, and lets the node go at its end."""
    page = browser_page
    out = _radial_graph(tmp_path) if graph == "radial" else None
    out = out or _render_to(tmp_path, "cja_snapshot_clean.json")
    node, x, y = _open_settled_graph(page, out, far=graph == "far")
    settled = _graph_places(page)
    middle = """(index) => {
      const path = document.querySelectorAll('#graph-canvas g.graph-node path')[index];
      const box = path.getBoundingClientRect();
      return [box.x + box.width / 2, box.y + box.height / 2];
    }"""
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + move[0], y + move[1])
    _graph_frames(page)
    assert page.evaluate(middle, node) == pytest.approx([x + move[0], y + move[1]], abs=1)
    held = _graph_places(page)
    others = [index for index in range(len(held)) if index != node]
    assert any(held[i] != settled[i] for i in others) is (graph != "radial")
    # A drag that comes back to its start is still a drag.
    page.mouse.move(x + 1, y)
    _graph_frames(page)
    assert page.evaluate(middle, node) == pytest.approx([x + 1, y], abs=1)
    held = _graph_places(page)
    page.mouse.up()
    _graph_frames(page)
    assert not page.evaluate(_DETAIL_IS_OPEN)
    # Without an end to the drag, the layout never rests and the node stays pinned.
    after = _graph_at_rest(page)
    if graph != "radial":
        assert after[node] != held[node]


def test_a_pressed_node_stays_under_the_pointer_while_the_layout_runs(browser_page, tmp_path):
    """A node that moves away before the button is up would lose the click."""
    browser_page.goto(_render_large_graph(tmp_path).as_uri())
    browser_page.wait_for_selector("#catalog-body tr", state="attached")
    browser_page.click('.view-button[data-view="graph"]')
    result = browser_page.evaluate(
        """async () => {
          document.getElementById('graph-render-anyway').click();
          const nodes = document.querySelectorAll('#graph-canvas g.graph-node');
          const at = index => nodes[index].getAttribute('transform')
            .match(/[^(,)]+/g).slice(1).map(Number);
          const far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
          const mouse = (type, target) => target.dispatchEvent(new MouseEvent(type, {
            bubbles: true, cancelable: true, view: window, button: 0, clientX: 300, clientY: 300,
          }));
          // Wait for a change and not for a number of frames: the layout has few steps.
          const change = async index => {
            const before = nodes[index].getAttribute('transform');
            for (let i = 0; i < 200; i++) {
              await new Promise(requestAnimationFrame);
              if (nodes[index].getAttribute('transform') !== before) return true;
            }
            return false;
          };
          const pressed = at(3);
          mouse('mousedown', nodes[3]);
          const others = await change(4) && await change(4);
          const moved = far(at(3), pressed);
          mouse('mouseup', window);
          return { others, moved, released: await change(3) };
        }"""
    )
    assert result == {"others": True, "moved": pytest.approx(0, abs=1), "released": True}


def test_slow_frames_do_not_change_the_final_graph(browser_page, tmp_path):
    """Ticks that catch up on slow frames keep their sequence, so the layout stays."""
    out = _render_to(tmp_path, "cja_snapshot_clean.json")
    settle = """(blockMs) => new Promise(resolve => {
        let last = '', same = 0, frames = 0;
        document.querySelector('.view-button[data-view="graph"]').click();
        const read = () => Array.from(document.querySelectorAll('#graph-canvas g.graph-node'))
            .map(node => node.getAttribute('transform')).join('|');
        const step = () => {
            const until = performance.now() + blockMs;
            while (performance.now() < until);
            const now = read();
            if (now === last) same++; else { same = 0; frames++; }
            last = now;
            if (same > 20) resolve({ layout: now, frames }); else requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
    })"""
    results = []
    for block_ms in (0, 60):
        browser_page.goto("about:blank")
        browser_page.goto(out.as_uri())
        results.append(browser_page.evaluate(settle, block_ms))

    fast, slow = results
    assert "translate(" in fast["layout"]
    assert slow["layout"] == fast["layout"]
    assert 1 < slow["frames"] < fast["frames"]
