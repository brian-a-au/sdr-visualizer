"""Browser launch policy shared by the required functional engine suites."""

import os
from pathlib import Path

import pytest


def launch_browser(playwright, engine):
    try:
        return getattr(playwright, engine).launch(headless=True)
    except Exception:
        if os.environ.get("CI"):
            raise
        system_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if engine == "chromium" and system_chrome.is_file():
            try:
                return playwright.chromium.launch(headless=True, executable_path=str(system_chrome))
            except Exception as exc:
                return pytest.skip(f"chromium not available: {exc}")
        return pytest.skip(f"{engine} not available; install the Playwright browsers")


FAILED = pytest.StashKey[bool]()


@pytest.hookimpl(wrapper=True)
def record_failure(item, call):  # noqa: ARG001
    """Tell the fixtures of a test that it failed. conftest.py registers this hook."""
    report = yield
    if report.failed:
        item.stash[FAILED] = True
    return report


class PageKeeper:
    """One page for all tests of a module, replaced after a test that failed.

    A new page for each test takes 60% more time. But a page that hangs, which
    Chromium does at times on a busy machine, must not fail the tests after it.
    """

    def __init__(self, browser):
        self.browser = browser
        self.page = browser.new_page()

    def for_test(self, request):
        """The body of a page fixture with the scope of one test."""
        yield self.page
        if FAILED in request.node.stash:
            self.page.close()
            self.page = self.browser.new_page()
