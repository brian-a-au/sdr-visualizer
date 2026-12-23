"""Required CI engines must fail loudly instead of silently losing coverage."""

from types import SimpleNamespace

import pytest
from browser_support import FAILED, PageKeeper, launch_browser, record_failure


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_ci_engine_launch_failure_is_fatal(monkeypatch, engine):
    monkeypatch.setenv("CI", "true")

    def broken_launch(**kwargs):
        raise RuntimeError("engine startup failed")

    playwright = SimpleNamespace(**{engine: SimpleNamespace(launch=broken_launch)})
    with pytest.raises(RuntimeError, match="engine startup failed"):
        launch_browser(playwright, engine)


def test_unavailable_local_webkit_remains_optional(monkeypatch):
    monkeypatch.delenv("CI", raising=False)

    def broken_launch(**kwargs):
        raise RuntimeError("engine startup failed")

    with pytest.raises(pytest.skip.Exception):
        launch_browser(SimpleNamespace(webkit=SimpleNamespace(launch=broken_launch)), "webkit")


class FakeBrowser:
    def __init__(self):
        self.pages = []

    def new_page(self):
        page = SimpleNamespace(closed=False)
        page.close = lambda: setattr(page, "closed", True)
        self.pages.append(page)
        return page


def _use(keeper, *, failed):
    """Run one test's worth of the fixture and return the page it got."""
    node = SimpleNamespace(stash={FAILED: True} if failed else {})
    fixture = keeper.for_test(SimpleNamespace(node=node))
    page = next(fixture)
    assert next(fixture, None) is None
    return page


def test_passing_tests_share_one_page():
    browser = FakeBrowser()
    keeper = PageKeeper(browser)
    assert _use(keeper, failed=False) is _use(keeper, failed=False)
    assert len(browser.pages) == 1


def test_a_failed_test_does_not_pass_its_page_on():
    """A page that hangs would otherwise fail every later test in the module."""
    keeper = PageKeeper(FakeBrowser())
    broken = _use(keeper, failed=True)
    assert broken.closed
    assert _use(keeper, failed=False) is not broken


@pytest.mark.parametrize("failed", [True, False])
def test_the_failure_of_a_test_is_recorded_for_its_fixtures(failed):
    item, report = SimpleNamespace(stash={}), SimpleNamespace(failed=failed)
    hook = record_failure(item, None)
    next(hook)
    with pytest.raises(StopIteration) as end:
        hook.send(report)
    assert end.value.value is report
    assert (FAILED in item.stash) is failed
