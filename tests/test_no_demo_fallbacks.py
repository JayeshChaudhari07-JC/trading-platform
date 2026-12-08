"""Regression guards: authenticated pages never silently substitute fake data.

Every authenticated page loads through loadPage(fetcher, demoFactory). A non-null
demo factory means a failed request is reclassified as "demo" instead of "error"
and the page renders invented portfolio, price or market data. The only honest
value is `() => null`, so each absence keeps its true auth/error/empty state.
"""
import os
import re

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
APP_DIR = os.path.join(ROOT, "frontend", "js", "pages", "app")

FACTORY = re.compile(r"loadPage\(\(\) => api\.[a-zA-Z]+\([^)]*\), \(\) => ([^)\n]+)")


def _app_sources():
    for name in sorted(os.listdir(APP_DIR)):
        if name.endswith(".js"):
            with open(os.path.join(APP_DIR, name), encoding="utf-8") as fh:
                yield name, fh.read()


def test_authenticated_pages_have_no_demo_factory():
    offenders = []
    for name, src in _app_sources():
        for match in FACTORY.finditer(src):
            factory = match.group(1).strip()
            if factory != "null":
                offenders.append(f"{name}: () => {factory}")
    assert not offenders, offenders


def test_authenticated_pages_do_not_import_demo_fixtures():
    offenders = []
    for name, src in _app_sources():
        if re.search(r"from\s+[\"'][^\"']*lib/demo\.js[\"']", src):
            offenders.append(name)
    assert not offenders, offenders


def test_overview_does_not_fabricate_market_status():
    with open(os.path.join(APP_DIR, "overview.js"), encoding="utf-8") as fh:
        src = fh.read()
    assert "market_regime: \"BULLISH\"" not in src
    assert "is_market_open: true" not in src
    # Market status failures fall through to the real auth/error state.
    assert "loadPage(() => api.marketStatus(), () => null)" in src


def test_overview_missing_sections_distinguish_auth_from_error():
    with open(os.path.join(APP_DIR, "overview.js"), encoding="utf-8") as fh:
        src = fh.read()
    assert "function unloadedState(source) {" in src
    assert 'source === "auth"' in src
    assert "errorState(\"This section could not reach the backend.\"" in src
    # Renderers use the shared state instead of always prompting sign-in.
    assert "root.replaceChildren(unloadedState(source))" in src


def test_watchlist_keeps_its_add_form_when_empty():
    with open(os.path.join(APP_DIR, "trading.js"), encoding="utf-8") as fh:
        src = fh.read()
    assert "loadPage(() => api.watchlistQuotes(), () => null)" in src
    # draw() always renders the card; the table slot carries empty/error state.
    assert 'title: "No watchlist items"' in src
    assert 'source === "error"' in src
    assert "draw(items, res.source);" in src
    assert 'text: "Add a symbol to start tracking."' not in src


def test_settings_and_strategies_do_not_mask_errors():
    with open(os.path.join(APP_DIR, "modules.js"), encoding="utf-8") as fh:
        modules = fh.read()
    with open(os.path.join(APP_DIR, "research.js"), encoding="utf-8") as fh:
        research = fh.read()
    assert "loadPage(() => api.preferences(), () => null)" in modules
    assert "loadPage(() => api.strategies(), () => null)" in research
    assert "() => ({ preferences: {} })" not in modules
    assert "() => ({ strategies: [] })" not in research
