"""Rules that hold in every view of both reports, for every reader and every name.

The other browser tests check one feature each. These open each view in each width, in
light, dark and print, with names that are long, hostile or right to left, and check the
rules that a new feature breaks first: nothing is cut off, no text is too faint, the
keyboard keeps its place, the browser keeps its shortcuts, and a link shows what its
sender saw.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from browser_support import PageKeeper, launch_browser

playwright_sync = pytest.importorskip("playwright.sync_api")

from sdr_visualizer.adapters import aa, cja, cja_lineage  # noqa: E402
from sdr_visualizer.analysis.diff import diff_implementations  # noqa: E402
from sdr_visualizer.analysis.trend import build_trend  # noqa: E402
from sdr_visualizer.render import lineage_renderer  # noqa: E402
from sdr_visualizer.render.color_packs import COLOR_PACK_CODES  # noqa: E402
from sdr_visualizer.render.renderer import build_payload_with_options, render_payload  # noqa: E402

TESTS = Path(__file__).parent
LONG = "unbroken_" * 30
NAMES = (
    f"variables/{LONG}",
    "variables/constructor",
    "variables/__proto__",
    "metrics/<img src=x onerror=window.hacked=1>",
    "metrics/</script><script>window.hacked=1</script>",
    "metrics/\u05e9\u05dc\u05d5\u05dd \u202eabc",
    "metrics/\"quoted\" & 'both'",
)
VIEWS = ("catalog", "graph", "changes", "trend")
# The media, the width of the page, and the color scheme of the system.
SURFACES = [
    *(("screen", width, scheme) for width in (390, 1280) for scheme in ("light", "dark")),
    *(("print", 720, scheme) for scheme in ("light", "dark")),
    ("print", 1056, "light"),  # paper on its side
]


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def pages(request):
    with playwright_sync.sync_playwright() as pw:
        browser = launch_browser(pw, request.param)
        try:
            yield PageKeeper(browser)
        finally:
            browser.close()


@pytest.fixture
def page(pages, request):
    pages.page.set_default_timeout(5_000)
    pages.page.goto("about:blank")
    pages.page.set_viewport_size({"width": 1280, "height": 900})
    pages.page.emulate_media(media="screen", color_scheme="light", reduced_motion="reduce")
    yield from pages.for_test(request)


def _snapshot(*, older: bool) -> dict:
    """The export contract, with a component and its references under each name."""
    snapshot = json.loads((TESTS / "contracts" / "cja_export.json").read_text(encoding="utf-8"))
    segment = snapshot["segments"]["segments"][0]
    metric = snapshot["calculated_metrics"]["metrics"][0]
    for index, name in enumerate(NAMES):
        section = "metrics" if name.startswith("metrics") else "dimensions"
        snapshot[section].append({**snapshot[section][0], "id": name, "name": f"{name} name"})
        if older and index % 2:
            snapshot[section].pop()
        context = {"func": "attr", "name": name}
        definition = {
            "func": "segment",
            "container": {
                "func": "container",
                "context": "hits",
                "pred": {"func": "streq", "val": context, "str": LONG if older else name},
            },
        }
        snapshot["segments"]["segments"].append(
            {
                **segment,
                "segment_id": f"s_{index}",
                "segment_name": f"{name} segment",
                "definition_json": json.dumps(definition),
                "dimension_references": [] if older else [name],
            }
        )
        snapshot["calculated_metrics"]["metrics"].append(
            {
                **metric,
                "metric_id": f"cm_{index}",
                "metric_name": f"{name} calculated",
                "metric_references": [name],
            }
        )
    return snapshot


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> str:
    old = cja.adapt(_snapshot(older=True), source=f"{LONG}old.json")
    new = cja.adapt(_snapshot(older=False), source=f"{LONG}new.json")
    payload = build_payload_with_options(new)
    payload["changes"] = diff_implementations(old, new)
    payload["trend"] = build_trend([old, new, old, new], capped=False)
    path = tmp_path_factory.mktemp("sweep") / "catalog.html"
    path.write_text(render_payload(payload, title="Sweep"), encoding="utf-8")
    return path.as_uri()


@pytest.fixture(scope="module")
def paged(tmp_path_factory) -> str:
    """A catalog with more rows, changes and references than one page of each shows."""
    metrics = [{"id": f"metrics/m{i}", "name": f"Metric {i}"} for i in range(1100)]
    export = {"metadata": {"Data View ID": "dv"}, "metrics": metrics, "dimensions": []}
    new = cja.adapt(export)
    payload = build_payload_with_options(new)
    old = cja.adapt({**export, "metrics": metrics[:1], "dimensions": []})
    payload["changes"] = diff_implementations(old, new)
    path = tmp_path_factory.mktemp("sweep") / "paged.html"
    path.write_text(render_payload(payload, title="Paged"), encoding="utf-8")
    return path.as_uri()


@pytest.fixture(scope="module")
def lineage(tmp_path_factory) -> str:
    def entity(name: str) -> dict:
        return {"id": name, "name": f"{name} name"}

    # The adapter refuses a name that turns the direction of the text around it.
    names = [name.replace("\u202e", "") for name in NAMES]
    views = [
        {
            **entity(f"dv {name}"),
            "connection": entity(f"conn {index // 2} {LONG if index < 2 else ''}".strip()),
            "datasets": [entity(f"ds {other}") for other in names[index // 2 :]],
        }
        for index, name in enumerate(names)
    ]
    topology = cja_lineage.adapt({"dataViews": views, "count": len(views)}, scope_label="Sweep")
    path = tmp_path_factory.mktemp("sweep") / "lineage.html"
    path.write_text(lineage_renderer.render(topology), encoding="utf-8")
    return path.as_uri()


@pytest.fixture(scope="module")
def crowded(tmp_path_factory) -> str:
    """A lineage report in which every list is longer than its box on the screen."""
    many = [
        {"id": f"{index:02d} {LONG if index < 2 else ''}".strip(), "name": f"Name {index} {LONG}"}
        for index in range(40)
    ]
    views = [{**one, "connection": many[0], "datasets": many} for one in many]
    topology = cja_lineage.adapt({"dataViews": views, "count": len(views)}, scope_label="Crowded")
    path = tmp_path_factory.mktemp("sweep") / "crowded.html"
    path.write_text(lineage_renderer.render(topology), encoding="utf-8")
    return path.as_uri()


def _errors(page) -> list[str]:
    found: list[str] = []
    page.on("pageerror", lambda error: found.append(str(error)))
    page.on("console", lambda m: found.append(m.text) if m.type == "error" else None)
    return found


def _show(page, view: str) -> None:
    page.click(f'.view-button[data-view="{view}"]')
    page.evaluate(
        "document.querySelectorAll('details:not([open])').forEach(e => { e.open = true; })"
    )
    page.wait_for_timeout(100)


# Every element that shows text of its own. `box` is the visible part of the page.
TEXT_ELEMENTS = """
const shown = [...document.querySelectorAll('body *')].filter(element =>
  !element.closest('script, style, svg, option, [aria-hidden="true"], [inert]')
  && [...element.childNodes].some(node => node.nodeType === 3 && node.data.trim())
  && element.checkVisibility({opacityProperty: true, visibilityProperty: true})
  // A box of one pixel holds text for screen readers only.
  && element.getBoundingClientRect().width > 1);
const label = element => element.tagName.toLowerCase()
  + (element.id ? '#' + element.id : '')
  + (typeof element.className === 'string' && element.className
     ? '.' + element.className.trim().split(/\\s+/).join('.') : '');
"""

CUT_OFF = (
    "() => {"
    + TEXT_ELEMENTS
    + """
  const problems = new Set();
  const page = document.documentElement;
  if (page.scrollWidth > page.clientWidth + 1) problems.add('the page scrolls sideways');
  // A display value in the CSS wins over the attribute, and the element covers the page.
  for (const element of document.querySelectorAll('[hidden]')) {
    if (getComputedStyle(element).display !== 'none') problems.add('not hidden: ' + label(element));
  }
  // Only the wide table may scroll sideways in its own box. Other text wraps.
  for (const box of document.querySelectorAll('body *')) {
    if (!/auto|scroll/.test(getComputedStyle(box).overflowX) || !box.checkVisibility()) continue;
    if (box.scrollWidth > box.clientWidth + 1 && !box.matches('.catalog-table-wrap')) {
      problems.add('scrolls sideways: ' + label(box));
    }
  }
  for (const element of shown) {
    const range = document.createRange();
    range.selectNodeContents(element);
    const text = range.getBoundingClientRect();
    if (text.width < 2 || text.height < 2) continue;
    for (let box = element; box && box !== document.body; box = box.parentElement) {
      const style = getComputedStyle(box);
      const area = box.getBoundingClientRect();
      // A box that scrolls shows its text to a reader on a screen, and not on paper.
      const scrolls = !matchMedia('print').matches;
      if (/(hidden|clip)/.test(style.overflowX) || (!scrolls && /auto|scroll/.test(style.overflowX))) {
        // An ellipsis says that there is more, and the detail panel has the full text.
        if (text.right > area.right + 2 && style.textOverflow !== 'ellipsis') problems.add('side: ' + label(element));
      }
      if (/(hidden|clip)/.test(style.overflowY) || (!scrolls && /auto|scroll/.test(style.overflowY))) {
        if (text.bottom > area.bottom + 2) problems.add('bottom: ' + label(element));
      }
      if (style.position === 'fixed') break;
    }
  }
  return [...problems].slice(0, 12);
}"""
)

FAINT = (
    "() => {"
    + TEXT_ELEMENTS
    + """
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const context = canvas.getContext('2d', {willReadFrequently: true});
  // The browser itself paints the layers, so every CSS color form works.
  const paint = (...colors) => {
    context.clearRect(0, 0, 1, 1);
    for (const color of colors) { context.fillStyle = color; context.fillRect(0, 0, 1, 1); }
    return [...context.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const luminance = rgb => {
    const [r, g, b] = rgb.map(value => {
      const c = value / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const problems = new Set();
  for (const element of shown) {
    if (element.closest(':disabled')) continue;
    const layers = [];
    for (let box = element; box; box = box.parentElement) {
      layers.unshift(getComputedStyle(box).backgroundColor);
    }
    const style = getComputedStyle(element);
    const back = paint('white', ...layers);
    const front = paint(`rgb(${back})`, style.color);
    const [high, low] = [luminance(back), luminance(front)].sort((a, b) => b - a);
    const large = parseFloat(style.fontSize) >= 24
      || (parseFloat(style.fontSize) >= 18.66 && Number(style.fontWeight) >= 700);
    const ratio = (high + 0.05) / (low + 0.05);
    if (ratio < (large ? 3 : 4.5)) problems.add(`${label(element)} ${ratio.toFixed(2)}`);
  }
  return [...problems].slice(0, 12);
}"""
)
FAINT_EDGES = (
    FAINT.partition("  const problems = new Set();")[0]
    + """
  const problems = new Set();
  for (const element of document.querySelectorAll('input[type=search], input[type=text], select')) {
    if (!element.checkVisibility() || element.disabled) continue;
    const layers = [];
    for (let box = element.parentElement; box; box = box.parentElement) {
      layers.unshift(getComputedStyle(box).backgroundColor);
    }
    const back = paint('white', ...layers);
    const style = getComputedStyle(element);
    const ratios = [style.borderBottomColor, style.backgroundColor].map(color => {
      const [high, low] = [luminance(back), luminance(paint(`rgb(${back})`, color))]
        .sort((a, b) => b - a);
      return (high + 0.05) / (low + 0.05);
    });
    if (Math.max(...ratios) < 3) problems.add(`${label(element)} ${Math.max(...ratios).toFixed(2)}`);
  }
  return [...problems].slice(0, 12);
}"""
)


# How a reader opens each list of the lineage report.
OPEN_LIST = {
    "lineage connection": "[data-connection-id]",
    "lineage data view": "#lineage-connection-inspector [data-data-view-id]",
}


@pytest.mark.parametrize(("media", "width", "scheme"), SURFACES)
def test_no_view_cuts_off_or_fades_its_text(page, catalog, lineage, crowded, media, width, scheme):
    errors = _errors(page)
    problems = {}
    hacked = None
    page.set_viewport_size({"width": width, "height": 900})
    for report, views in (
        (catalog, (*VIEWS, "detail")),
        (lineage, ("lineage",)),
        (crowded, ("lineage", *OPEN_LIST)),
    ):
        page.emulate_media(media="screen", color_scheme=scheme)
        page.goto(report)
        for view in views:
            page.emulate_media(media="screen", color_scheme=scheme)
            if view == "detail":
                page.goto("about:blank")
                page.goto(f"{catalog}#id=cm_0")
            elif view in OPEN_LIST:
                page.locator(OPEN_LIST[view]).first.click()
                page.wait_for_timeout(100)
            elif view != "lineage":
                _show(page, view)
            page.emulate_media(media=media, color_scheme=scheme)
            found = [*page.evaluate(CUT_OFF), *page.evaluate(FAINT)]
            if media == "print":
                paper = page.evaluate("getComputedStyle(document.body).backgroundColor")
                if paper not in ("rgb(255, 255, 255)", "rgba(0, 0, 0, 0)"):
                    found.append(f"prints on {paper}")
            if found:
                problems[view] = found
            hacked = hacked or page.evaluate("window.hacked")
    assert not hacked, "a name ran as code"
    assert errors == []
    assert problems == {}


def _next_button(page, report: str, view: str, tried: set[str]) -> str | None:
    """Mark the first button of a kind that was not tried, in a fresh page.

    Buttons of one kind share their code, so one of them stands for the others.
    """
    page.goto("about:blank")
    page.goto(report)
    if view == "detail":
        # Safari does not focus a button on a click, so open the panel with the keyboard.
        page.locator(".row-open").first.press("Enter")
    elif view != "lineage":
        _show(page, view)
    return page.evaluate(
        """tried => {
      const kind = e => [e.id || e.className, e.getAttribute('aria-expanded')].join(' ');
      const button = [...document.querySelectorAll('button:enabled')]
        .find(e => e.checkVisibility() && !e.closest('[inert]') && !tried.includes(kind(e)));
      if (!button) return null;
      button.dataset.sweep = '';
      return kind(button);
    }""",
        sorted(tried),
    )


def test_no_button_loses_the_keyboard(page, catalog, paged, lineage):
    """After any button, the focus is on a visible element, so Tab goes on from there."""
    lost = {}
    pages = (
        (catalog, (*VIEWS, "detail")),
        (paged, ("catalog", "changes")),
        (lineage, ("lineage",)),
    )
    for report, views in pages:
        for view in views:
            tried: set[str] = set()
            while kind := _next_button(page, report, view, tried):
                tried.add(kind)
                button = page.locator("[data-sweep]")
                name = (button.get_attribute("aria-label") or button.inner_text()).strip()[:50]
                button.focus()
                page.keyboard.press("Enter")
                page.wait_for_timeout(20)
                focused = page.evaluate(
                    """() => { const e = document.activeElement;
                    return e && e !== document.body && e.checkVisibility(); }"""
                )
                if not focused:
                    lost[f"{view}: {name}"] = "the focus is lost"
                page.keyboard.press("Escape")
                page.wait_for_timeout(5)
                if not page.evaluate("document.activeElement !== document.body"):
                    lost[f"{view}: {name} + Escape"] = "the focus is lost"
    assert lost == {}


def test_the_browser_keeps_its_shortcuts(page, catalog, lineage):
    """Ctrl and Cmd with any key belong to the browser, e.g., zoom, find and reload."""
    for report, views in ((catalog, VIEWS), (lineage, ("lineage",))):
        page.goto(report)
        for view in views:
            if view != "lineage":
                _show(page, view)
            taken = page.evaluate(
                """() => {
              const keys = [...'abcdefghijklmnopqrstuvwxyz0123456789+-=_/?', 'ArrowLeft', 'Home'];
              const taken = [];
              for (const target of [document.body, document.activeElement,
                                    document.querySelector('svg') || document.body]) {
                for (const key of keys) {
                  for (const modifier of ['ctrlKey', 'metaKey', 'altKey']) {
                    const event = new KeyboardEvent('keydown',
                      {key, [modifier]: true, bubbles: true, cancelable: true});
                    if (!target.dispatchEvent(event)) taken.push(modifier + ' ' + key);
                  }
                }
              }
              return taken;
            }"""
            )
            assert taken == [], view


def test_a_copied_link_shows_what_its_sender_saw(page, catalog):
    """Change each control of each view, then open the address in a new page."""
    state = """() => [...document.querySelectorAll('input, select, [aria-pressed], .view-button')]
      .filter(e => e.checkVisibility())
      .map(e => [e.id || e.value || e.textContent.trim(), e.type === 'checkbox' ? e.checked : '',
        e.tagName === 'BUTTON' ? e.getAttribute('aria-pressed') + e.className : e.value])
      .concat([['rows', document.querySelectorAll('tbody tr').length, ''],
        ['open', (document.querySelector('#detail-body') || {}).innerText, '']])"""
    different = {}
    page.goto(catalog)
    controls = page.locator("input:visible, select:visible, .row-open:visible")
    rows = page.locator(".row-open:visible").count()
    # One row stands for the others, because they share their code.
    for index in range(controls.count() - rows + 1):
        page.goto("about:blank")
        page.goto(catalog)
        control = controls.nth(index)
        name = control.evaluate("e => e.id || e.value || e.textContent.trim().slice(0, 40)")
        kind = control.evaluate("e => e.tagName === 'INPUT' ? e.type : e.tagName")
        if kind == "SELECT":
            values = control.evaluate("e => [...e.options].map(o => o.value)")
            control.select_option(values[-1])
        elif kind in ("search", "text"):
            control.fill("constructor")
        else:
            control.evaluate("e => e.click()")
        different |= _opens_the_same(page, state, name, kind)
    # A derived field has two rows with one ID, and each has details of its own.
    page.goto("about:blank")
    page.goto(catalog)
    ids = page.locator("tbody tr[data-id]").evaluate_all("all => all.map(e => e.dataset.id)")
    twins = [index for index, name in enumerate(ids) if ids.count(name) > 1]
    assert twins
    for index in twins[:4]:
        page.goto("about:blank")
        page.goto(catalog)
        page.locator("tbody tr[data-id] .row-open").nth(index).evaluate("e => e.click()")
        different |= _opens_the_same(page, state, f"row {index}", "row")
    # No type at all is a choice too, and an empty value in an address is easy to lose.
    page.goto("about:blank")
    page.goto(catalog)
    page.evaluate("document.querySelectorAll('#type-filter input').forEach(e => e.click())")
    different |= _opens_the_same(page, state, "no type", "checkbox")
    assert different == {}


def _opens_the_same(page, state: str, name: str, kind: str) -> dict[str, str]:
    page.wait_for_timeout(250)
    sent, address = page.evaluate(state), page.url
    page.goto("about:blank")
    page.goto(address)
    page.wait_for_timeout(100)
    return {} if page.evaluate(state) == sent else {name: kind}


def test_every_row_and_link_opens_what_it_names(page, catalog):
    page.goto(catalog)
    wrong = page.evaluate(
        """() => {
      const wrong = [];
      const panels = new Set();
      const shown = () => document.querySelector('#detail-body .detail-id')?.textContent.trim();
      for (const id of [...document.querySelectorAll('tbody tr[data-id]')].map(e => e.dataset)) {
        const row = [...document.querySelectorAll('tbody tr[data-id]')].find(e =>
          e.dataset.id === id.id && e.dataset.type === id.type);
        row.querySelector('.row-open').click();
        if (shown() !== id.id) wrong.push(`row ${id.id}: ${shown()}`);
        const panel = document.querySelector('#detail-body').innerHTML;
        if (panels.has(panel)) wrong.push(`two rows open the details of ${id.id}`);
        panels.add(panel);
        const before = document.querySelector('#detail-body').innerHTML;
        for (const target of [...document.querySelectorAll('#detail-body .ref-link')]
          .map(e => e.dataset.id)) {
          const link = [...document.querySelectorAll('#detail-body .ref-link')]
            .find(e => e.dataset.id === target);
          if (!link) continue;
          link.click();
          if (shown() !== target) wrong.push(`link in ${id.id} to ${target}: ${shown()}`);
          row.querySelector('.row-open').click();
          if (document.querySelector('#detail-body').innerHTML.length !== before.length)
            wrong.push(`row ${id.id} opens two different panels`);
        }
      }
      return wrong.slice(0, 10);
    }"""
    )
    assert wrong == []


def test_each_type_filter_has_something_to_show(page, tmp_path):
    for platform, adapter in (("cja", cja), ("aa", aa)):
        source = TESTS / "contracts" / f"{platform}_export.json"
        export = adapter.adapt(json.loads(source.read_text(encoding="utf-8")))
        path = tmp_path / f"{platform}.html"
        path.write_text(
            render_payload(build_payload_with_options(export), title=platform), encoding="utf-8"
        )
        page.goto(path.as_uri())
        empty = page.evaluate(
            """() => {
          const boxes = [...document.querySelectorAll('#type-filter input')];
          return boxes.filter(only => {
            for (const box of boxes) if (box.checked !== (box === only)) box.click();
            return !document.querySelector('tbody tr[data-id]');
          }).map(e => e.value);
        }"""
        )
        assert empty == [], platform


def test_the_graph_can_show_every_component_at_once(page, tmp_path):
    """As many components as the graph draws without a question."""
    metrics = [{"id": f"metrics/m{i}", "name": f"Metric {i}"} for i in range(1000)]
    export = cja.adapt({"metadata": {"Data View ID": "dv"}, "metrics": metrics, "dimensions": []})
    path = tmp_path / "graph.html"
    path.write_text(render_payload(build_payload_with_options(export), title="g"), encoding="utf-8")
    page.goto(path.as_uri())
    _show(page, "graph")
    page.wait_for_function("document.querySelectorAll('.graph-node').length > 0", timeout=20_000)
    stage = page.locator("#graph-canvas").bounding_box()
    page.mouse.move(stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2)
    outside = """() => {
      const stage = document.querySelector('#graph-canvas').getBoundingClientRect();
      const nodes = [...document.querySelectorAll('.graph-node')];
      return [nodes.length, nodes.filter(e => {
        const box = e.querySelector('.graph-node-symbol').getBoundingClientRect();
        return box.right < stage.left || box.left > stage.right
          || box.bottom < stage.top || box.top > stage.bottom;
      }).length];
    }"""
    for _ in range(40):
        page.mouse.wheel(0, 400)
        page.wait_for_timeout(100)
        found = page.evaluate(outside)
        if found == [1000, 0]:
            break
    assert found == [1000, 0], "components drawn, and components outside the view"


def test_the_graph_draws_each_component_once(page, catalog):
    page.goto(catalog)
    _show(page, "graph")
    page.wait_for_selector(".graph-node", timeout=20_000)
    drawn = page.evaluate(
        "() => [...document.querySelectorAll('.graph-node')].map(node => node.__data__.id)"
    )
    payload = json.loads(page.locator("#sdr-data").text_content())
    ids = [
        entry["id"]
        for section in ("components", "segments", "calculated_metrics")
        for entry in payload[section]
    ]
    assert sorted(drawn) == sorted(set(ids))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_color_pack_can_be_read(page, tmp_path, scheme):
    export = cja.adapt(_snapshot(older=False))
    payload = build_payload_with_options(export)
    page.emulate_media(color_scheme=scheme)
    faint = {}
    for pack in COLOR_PACK_CODES:
        path = tmp_path / f"{pack}.html"
        path.write_text(render_payload(payload, title=pack, color_pack=pack), encoding="utf-8")
        page.goto(f"{path.as_uri()}#id=cm_0")
        for view in ("catalog", "graph"):
            _show(page, view)
            if found := page.evaluate(FAINT):
                faint[f"{pack} {view}"] = found
    assert faint == {}


def test_a_wrong_link_leaves_no_control_empty(page, catalog):
    errors = _errors(page)
    page.goto(catalog)
    names = set()
    for index in range(page.locator("select").count()):
        for position in (1, -1):
            page.evaluate(
                """([index, position]) => {
              const select = document.querySelectorAll('select')[index];
              select.selectedIndex = position < 0 ? select.options.length - 1 : position;
              for (const name of ['input', 'change'])
                select.dispatchEvent(new Event(name, {bubbles: true}));
            }""",
                [index, position],
            )
            page.wait_for_timeout(100)
            names |= {part.partition("=")[0] for part in page.url.partition("#")[2].split("&")}
    assert len(names) > 2, "the address does not hold the state of the page"
    for value in ("nonsense", "constructor", "", "%F0%9F", "-1"):
        page.goto("about:blank")
        page.goto(f"{catalog}#" + "&".join(f"{name}={value}" for name in sorted(names)))
        empty = page.evaluate(
            "() => [...document.querySelectorAll('select')]"
            ".filter(e => e.options.length && e.selectedIndex < 0).map(e => e.id)"
        )
        assert empty == [], value
    assert errors == []


def test_a_fast_reader_sees_what_a_slow_one_sees(page, catalog):
    """A search waits a moment before it starts, and the next action can be faster."""
    state = """() => JSON.stringify([
      [...document.querySelectorAll('tbody tr[data-id]')].map(e => e.dataset.id),
      [...document.querySelectorAll('.graph-node')].map(e => e.getAttribute('class') + e.style.opacity),
      document.querySelector('#detail-body').innerHTML.length,
      location.hash,
      document.activeElement.id || document.activeElement.className])"""
    actions = {
        "type": "document.querySelector('#type-filter input').click()",
        "open": "document.querySelector('.row-open').focus(); document.activeElement.click()",
        "open and close": """document.querySelector('.row-open').focus();
          document.activeElement.click(); setTimeout(() =>
          document.querySelector('#detail-close').click(), 200)""",
        "clear": """for (const e of document.querySelectorAll('input[type=search]')) {
          e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); }""",
    }
    different = []
    for view, search in (("catalog", "#search-input"), ("graph", "#graph-search")):
        for name, action in actions.items():
            if view == "graph" and "open" in name:
                continue
            seen = []
            for pause in (0, 400):
                page.goto("about:blank")
                page.goto(catalog)
                _show(page, view)
                page.wait_for_timeout(100)
                page.evaluate(
                    """([search, action, pause]) => new Promise(done => {
                  const field = document.querySelector(search);
                  field.value = 'a';
                  field.dispatchEvent(new Event('input', {bubbles: true}));
                  const act = () => { eval(action); setTimeout(done, 500); };
                  if (pause) setTimeout(act, pause); else act();
                })""",
                    [search, action, pause],
                )
                seen.append(page.evaluate(state))
            if seen[0] != seen[1]:
                different.append(f"{view}: {name}")
    assert different == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_edge_of_every_control_can_be_seen(page, catalog, scheme):
    """A field without a visible edge is only a gap in the page."""
    page.emulate_media(color_scheme=scheme)
    page.goto(catalog)
    faint = {}
    for view in VIEWS:
        _show(page, view)
        if found := page.evaluate(FAINT_EDGES):
            faint[view] = found
    assert faint == {}
