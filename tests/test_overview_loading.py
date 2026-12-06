"""Static regression guards for the Overview loading + datasource-chip fixes.

These read the shipped frontend source and pin code shape only. They do NOT
prove runtime behaviour — chip transitions, late responses and banner rendering
in a browser remain unverified. The demo-fallback classification in lib/data.js
is executed for real by tests/test_data_fallback.py (Node, skipped without it).
"""
import json
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..")
JS = os.path.join(ROOT, "frontend", "js")
OVERVIEW = os.path.join(JS, "pages", "app", "overview.js")
TRADING = os.path.join(JS, "pages", "app", "trading.js")
RESEARCH = os.path.join(JS, "pages", "app", "research.js")
DATA = os.path.join(JS, "lib", "data.js")
MAIN = os.path.join(JS, "main.js")
SHELL = os.path.join(JS, "shell.js")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def test_overview_imports_skeleton_list():
    src = _read(OVERVIEW)
    assert "skeletonList" in src
    assert 'from "../../ui.js"' in src


def test_overview_initial_slots_use_skeletons():
    src = _read(OVERVIEW)
    for slot in ("statsRow", "signalsSlot", "activitySlot", "marketSlot",
                 "riskSlot", "universeSlot", "tierSlot", "scanNote"):
        assert slot in src
    assert "skeletonList(6)" in src
    assert "skeletonList(3)" in src
    assert "skeletonList(2)" in src
    assert "skeletonList(1)" in src


def test_overview_no_initial_demo_source_on_signals_card():
    src = _read(OVERVIEW)
    assert 'source: "demo"' not in src
    assert "source: undefined" in src


def test_overview_psource_is_per_source_not_mixed():
    src = _read(OVERVIEW)
    assert "const pSource = portfolio.source;" in src
    assert 'portfolio.source === "live" && scan.source === "live"' not in src


def test_overview_per_section_sources_preserved():
    src = _read(OVERVIEW)
    assert "market.source" in src
    assert "prices.source" in src
    assert "scan.source" in src


def test_overview_banner_covers_all_sections_and_reasons():
    src = _read(OVERVIEW)
    # All four results are evaluated independently.
    for name in ('["Portfolio", portfolio]', '["Signals", scan]',
                 '["Market", market]', '["Prices", prices]'):
        assert name in src
    assert 'const sections = all.filter(([, result]) => result.source !== "live");' in src
    assert 'reasons.has("error")' in src
    assert 'reasons.has("auth")' in src
    assert '"Some sections could not reach the backend. "' in src
    assert '"Some sections need sign-in. "' in src
    assert '"Preview mode. "' in src
    # A live portfolio must not hide other sections' failures.
    assert 'if (portfolio.source !== "live")' not in src


def test_banner_distinguishes_demo_auth_and_error_sections():
    src = _read(OVERVIEW)
    # Each state is grouped and named separately.
    assert 'const demo = namesOf("demo");' in src
    assert 'const auth = namesOf("auth");' in src
    assert 'const failed = namesOf("error");' in src
    assert "is showing" in src and "are showing" in src
    assert "labelled demo fixtures, not live data." in src
    assert "the sign-in prompt is shown instead of data." in src
    assert "an error state is shown instead of data." in src
    # A page mixing live and non-live sections is labelled as mixed.
    assert 'const hasLive = all.some(([, result]) => result.source === "live");' in src
    assert 'let title = hasLive ? "Mixed sources. " : "Preview mode. ";' in src


def test_recent_activity_card_has_portfolio_source_tag():
    src = _read(OVERVIEW)
    assert "renderActivity(activitySlot, closedToday, p, portfolio.source)" in src
    assert "function renderActivity(root, closed, p, source)" in src
    assert '"Closed today"), dataTag(source)' in src


def test_data_load_preserves_failure_reason_with_demo_fallback():
    src = _read(DATA)
    assert "reason: null" in src
    assert 'reason: "auth"' in src
    assert 'reason: "error"' in src
    # Demo is used only when a fixture actually rendered.
    assert 'const source = demo.ok ? "demo" : "auth";' in src
    assert 'const source = demo.ok ? "demo" : "error";' in src


def test_result_source_vocabulary_is_explicit():
    data = _read(DATA)
    main = _read(MAIN)
    assert 'settle("live");' in data
    assert "settle(source);" in data
    # Never collapse auth/error into demo at the chip layer.
    assert 'detail.source === "live" ? "live" : "demo"' not in main
    assert 'seenSources.has("live") ? "live" : "demo"' not in main
    assert "seenSources.add(resultSource(detail.source));" in main
    assert 'const SOURCE_STATES = new Set(["live", "demo", "auth", "error"]);' in main


def test_chip_has_distinct_auth_and_error_states():
    main = _read(MAIN)
    shell = _read(SHELL)
    assert 'auth: ["Not signed in", "pulse pulse--off"],' in shell
    assert 'error: ["Connection error", "pulse pulse--off"],' in shell
    assert 'if (seenSources.size > 1) { setConnection("mixed"); return; }' in main
    assert "setConnection([...seenSources][0]);" in main


def test_every_pending_request_gets_exactly_one_result():
    src = _read(DATA)
    assert 'emit({ state: "pending", generation });' in src
    assert "let settled = false;" in src
    assert "if (settled) return;" in src
    assert 'try { emit({ state: "result", source, generation }); }' in src


def test_unusual_thrown_values_cannot_skip_the_result():
    src = _read(DATA)
    assert "function errorKind(err) {" in src
    assert 'try { return err && typeof err === "object" ? err.kind : undefined; } catch { return undefined; }' in src
    assert "function errorMessage(err) {" in src
    # No unguarded property access on the thrown value.
    assert 'if (err.kind === "auth")' not in src


def test_throwing_demo_factory_cannot_strand_the_page():
    src = _read(DATA)
    assert "function runDemo(demoFactory) {" in src
    assert 'if (typeof demoFactory !== "function") return { ok: false, value: null };' in src
    assert 'console.error("[data] demo fixture threw", err);' in src
    assert "return { ok: false, value: null };" in src


def test_page_requests_bind_to_render_generation():
    data = _read(DATA)
    assert "export function pageLoader() {" in data
    assert "const generation = navigationGeneration;" in data
    # The binding happens when the page is created, before any load starts.
    assert data.index("export function pageLoader()") < data.index("export async function load(")
    for path in (OVERVIEW, TRADING, RESEARCH):
        src = _read(path)
        assert 'import { pageLoader } from "../../lib/data.js";' in src
        assert "const loadPage = pageLoader();" in src
        # No bare load() call remains that could pick up a newer generation.
        assert not re.search(r"(?<![A-Za-z])load\(", src), path


def test_pending_requests_suppress_live_chip():
    main = _read(MAIN)
    assert "let pendingRequests = 0;" in main
    assert "pendingRequests += 1;" in main
    assert "pendingRequests = Math.max(0, pendingRequests - 1);" in main
    assert 'if (pendingRequests > 0) { setConnection("checking"); return; }' in main
    # No fixed 120 ms settle window.
    assert "setTimeout(updateConnectionChip, 120)" not in main
    assert "connectionTimer" not in main


def test_navigation_clears_stale_chip_state_and_timers():
    main = _read(MAIN)
    assert "function resetConnectionState() {" in main
    assert "clearTimeout(idleTimer);" in main
    assert 'setConnection("checking");' in main
    assert 'setConnection("idle");' in main
    assert "if (detail.generation !== navigationGeneration) return;" in main


def test_market_status_rows_are_labelled_by_actual_source():
    src = _read(OVERVIEW)
    assert "function renderMarket(root, m, source, s, scanSource)" in src
    assert "renderMarket(marketSlot, m, market.source, s, scan.source)" in src
    assert "dataTag(scanSource)" in src
    assert '"Scan results"' in src
    assert '["Server time (IST)"' in src
    assert '["Symbols scanned", s ? String(s.total_scanned ?? EM_DASH) : EM_DASH]' in src


def test_active_positions_scan_metadata_is_separated():
    src = _read(OVERVIEW)
    assert 'meta: p ? "Open paper positions" : "Awaiting portfolio API"' in src
    assert "qualified this scan" not in src
    assert "function renderScanNote(root, s, source)" in src
    assert "renderScanNote(scanNote, s, scan.source)" in src


def test_no_new_js_dependencies_introduced():
    with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
        pkg = json.load(fh)
    deps = set((pkg.get("dependencies") or {}).keys())
    assert deps <= {"@neon/config", "@neon/env"}, deps
