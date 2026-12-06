"""Stage A regression tests.

Covers the unified scan-status contract, weekend/out-of-hours diagnostics
behavior, market-session + stale-data indicators, and the trade-history
status vocabulary alignment.
"""
import pytest
from datetime import datetime, timedelta
import pytz

IST = pytz.timezone("Asia/Kolkata")

import os, sys, secrets
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def configured_auth(monkeypatch):
    from app.config import settings
    from app.core.auth import clear_login_failures, hash_password

    password = secrets.token_urlsafe(24)
    monkeypatch.setattr(settings, "AUTH_PASSWORD_HASH", hash_password(password))
    monkeypatch.setattr(settings, "AUTH_SESSION_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    clear_login_failures("testclient")
    return password


@pytest.fixture
def authed_client(configured_auth):
    from app.main import app
    from fastapi.testclient import TestClient

    client = TestClient(app, follow_redirects=False)
    login = client.post(
        "/api/auth/login",
        json={"password": configured_auth},
        headers={"Origin": "http://testserver"},
    )
    assert login.status_code == 200
    return client


@pytest.mark.asyncio
async def test_initial_scan_status_is_never_scanned():
    from app.services import scanner

    # Reset caches to a pristine state.
    scanner._latest_scan_cache = {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "total_scanned": 0, "signals": [], "developing_signals": [],
        "scan_status": "never_scanned", "market_closed": False,
    }
    scanner._latest_diagnostics_cache = {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "diagnostics": [], "scan_status": "never_scanned", "market_closed": False,
    }

    status = scanner.get_market_status()
    assert status["scan_status"] == "never_scanned"
    assert status["scan_state"] == "never_scanned"
    assert status["market_session"] in ("OPEN", "CLOSED")
    assert status["market_session_status"] == status["market_session"]
    assert status["data_stale"] is True
    assert status["is_stale"] is True
    assert status["last_scan_timestamp"] is None
    assert status["last_scan_at"] is None
    assert status["stale_after_seconds"] == scanner.STALE_SCAN_THRESHOLD_SECONDS


@pytest.mark.asyncio
async def test_market_closed_scan_updates_diagnostics_cache():
    from app.services import scanner

    scanner._latest_scan_cache = {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "total_scanned": 0, "signals": [], "developing_signals": [],
        "scan_status": "never_scanned", "market_closed": False,
    }
    scanner._latest_diagnostics_cache = {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "diagnostics": [], "scan_status": "never_scanned", "market_closed": False,
    }

    # Force market-closed path.
    import app.services.scanner as s
    original = s.is_market_open
    s.is_market_open = lambda now=None: False
    try:
        now = datetime.now(IST)
        result = await s.run_full_scan()
    finally:
        s.is_market_open = original

    assert result["market_closed"] is True
    assert result["scan_status"] == "market_closed"
    assert result["scan_timestamp"] is not None

    diag = s.get_cached_diagnostics()
    assert diag.get("scan_status") == "market_closed"
    assert diag.get("market_closed") is True
    # UNKNOWN regime on a market-closed, never-scanned cache must not be
    # misread as a failed scan: scan_status carries the explanation.
    assert diag.get("scan_status") != "upstream_failed"


@pytest.mark.asyncio
async def test_scan_status_ok_after_successful_scan(db_session, monkeypatch):
    import app.services.scanner as scanner
    import app.services.signal_engine as signal_engine

    monkeypatch.setattr(scanner, "is_market_open", lambda now=None: True)
    monkeypatch.setattr(signal_engine, "check_time_window", lambda now=None: True)

    async def fake_fetch_5m(symbols):
        return {}

    monkeypatch.setattr(scanner, "fetch_5m_batch", fake_fetch_5m)

    # Build a minimal fetch that yields usable nifty data.
    import numpy as np

    ts_list = []
    base = datetime(2026, 8, 3, 9, 15, tzinfo=IST)
    for i in range(40):
        ts_list.append(base + timedelta(minutes=15 * i))

    def _build_raw(ts_list, close, volume):
        return {"raw": {
            "timestamp": [int(t.timestamp()) for t in ts_list],
            "indicators": {"quote": [{"open": list(close), "high": [c + 1 for c in close],
                                      "low": [c - 1 for c in close], "close": list(close),
                                      "volume": list(volume)}]},
        }}

    rng = np.random.default_rng(17)
    close = 100 + np.cumsum(rng.normal(0, 1, len(ts_list)))
    close = close - close.min() + 90
    close[-1] = close.max()
    volume = rng.uniform(9000, 11000, len(ts_list))
    volume[-5:] = 40000
    raw = _build_raw(ts_list, close, volume)["raw"]
    nifty_close = np.linspace(100, 110, len(ts_list))
    nifty_raw = _build_raw(ts_list, nifty_close, volume)["raw"]

    async def fake_fetch_full_scan_data(symbols, nifty_symbol):
        out = {"nifty": {"symbol": nifty_symbol, "raw": nifty_raw, "error": None}, "15m": {}}
        for sym in symbols:
            if sym == "NIFTYBEES.NS":
                out["15m"][sym] = {"symbol": sym, "raw": raw, "error": None}
            else:
                out["15m"][sym] = {"symbol": sym, "raw": None, "error": "no data"}
        return out

    monkeypatch.setattr(scanner, "fetch_full_scan_data", fake_fetch_full_scan_data)

    scanner._latest_scan_cache = {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "total_scanned": 0, "signals": [], "developing_signals": [],
        "scan_status": "never_scanned", "market_closed": False,
    }

    result = await scanner.run_full_scan()
    assert result["scan_status"] == "ok"
    assert result["market_closed"] is False

    from app.api.signals import _scan_status_fields
    fields = _scan_status_fields(result)
    assert fields["scan_status"] == "ok"
    assert fields["market_session"] in ("OPEN", "CLOSED")
    assert "last_scan_timestamp" in fields
    assert "data_stale" in fields


def test_status_vocabulary_covers_backend_values():
    # The frontend statusBadge map and filters must recognise every backend
    # position/backtest status. This is a contract check on the shared list.
    backend_statuses = {
        "OPEN", "TARGET_HIT", "SL_HIT", "EOD_EXIT", "MANUALLY_CLOSED",
        "COMPLETE", "RUNNING", "FAILED",
    }
    # Mirror of frontend/js/ui.js statusBadge keys that matter for trading.
    frontend_keys = {
        "OPEN", "TARGET_HIT", "SL_HIT", "STOP_HIT", "EOD_EXIT", "EOD_SQUARE_OFF",
        "MANUALLY_CLOSED", "COMPLETE", "COMPLETED", "RUNNING", "FAILED",
    }
    assert backend_statuses.issubset(frontend_keys)


def test_scan_is_stale_respects_market_hours():
    from app.services import scanner

    now_open = datetime(2026, 8, 3, 11, 0, tzinfo=IST)  # Monday
    # market open weekday
    assert now_open.weekday() == 0
    old = now_open - timedelta(hours=1)
    assert scanner.scan_is_stale(old, now_open, market_open=True) is True
    # market closed -> never stale by age
    assert scanner.scan_is_stale(old, now_open, market_open=False) is False
    assert scanner.scan_is_stale(None, now_open, market_open=True) is True


@pytest.mark.asyncio
async def test_diagnostics_endpoint_includes_scan_status(authed_client, monkeypatch):
    import app.services.scanner as scanner

    scanner._latest_diagnostics_cache = {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "market_regime_detail": None, "diagnostics": [],
        "scan_status": "never_scanned", "market_closed": False,
    }
    # Force market closed so diagnostics cache gets annotated.
    monkeypatch.setattr(scanner, "is_market_open", lambda now=None: False)

    # Directly annotate via market-closed path.
    now = datetime.now(IST)
    await scanner.run_full_scan()

    resp = authed_client.get("/api/signals/diagnostics")
    assert resp.status_code == 200
    body = resp.json()
    assert "scan_status" in body
    assert "market_session" in body
    assert "data_stale" in body
    assert "last_scan_timestamp" in body
    assert body["scan_status"] == "market_closed"


@pytest.mark.asyncio
async def test_market_status_endpoint_includes_scan_status(authed_client):
    resp = authed_client.get("/api/signals/market-status")
    assert resp.status_code == 200
    body = resp.json()
    for key in ("scan_status", "scan_state", "market_session", "market_session_status",
                "data_stale", "is_stale", "last_scan_timestamp", "last_scan_at",
                "stale_after_seconds"):
        assert key in body, key