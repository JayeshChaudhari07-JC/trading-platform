"""Final end-to-end audit tests.

These exercise real, shipped code paths against the migrated SQLite test
database (see tests/conftest.py). No synthetic/fake trading results are
asserted beyond the deterministic synthetic market data used as input.
"""
import os
import secrets
import sys
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest
import pytz

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

IST = pytz.timezone("Asia/Kolkata")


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


def _session_timestamps(num_days, start_date):
    ts = []
    for d in range(num_days):
        day = start_date + timedelta(days=d)
        t = IST.localize(datetime(day.year, day.month, day.day, 9, 15))
        end = IST.localize(datetime(day.year, day.month, day.day, 15, 15))
        while t <= end:
            ts.append(t)
            t += timedelta(minutes=15)
    return ts


def _build_raw(ts_list, close, volume):
    return {
        "raw": {
            "timestamp": [int(t.timestamp()) for t in ts_list],
            "indicators": {"quote": [{
                "open": (close - 0.1).tolist(),
                "high": (close + 0.3).tolist(),
                "low": (close - 0.3).tolist(),
                "close": close.tolist(),
                "volume": volume.tolist(),
            }]},
        }
    }


async def _reset(db):
    from app.models.position import Position
    from app.models.portfolio import Portfolio
    from app.models.signal import SignalHistory
    from app.models.shadow_ledger import ShadowLedgerEntry
    from app.services.paper_trading import get_or_create_portfolio
    from sqlalchemy import delete, update

    await db.execute(delete(Position))
    await db.execute(delete(SignalHistory))
    await db.execute(delete(ShadowLedgerEntry))
    await get_or_create_portfolio(db)
    await db.execute(update(Portfolio).where(Portfolio.id == 1).values(
        available_capital=500000.0,
        total_realized_pnl=0.0,
        total_trades=0,
        winning_trades=0,
    ))
    await db.commit()


# ---------------------------------------------------------------------------
# Priority 1 — Signal lifecycle end to end
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_signal_lifecycle_end_to_end(db_session, authed_client, monkeypatch):
    import app.services.scanner as scanner
    import app.services.signal_engine as signal_engine
    from app.models.signal import SignalHistory
    from sqlalchemy import select

    await _reset(db_session)

    monkeypatch.setattr(scanner, "is_market_open", lambda now=None: True)
    monkeypatch.setattr(signal_engine, "check_time_window", lambda now=None: True)

    async def fake_fetch_5m(symbols):
        return {}

    monkeypatch.setattr(scanner, "fetch_5m_batch", fake_fetch_5m)

    ts_list = _session_timestamps(3, datetime(2026, 8, 3))
    n = len(ts_list)
    r = np.random.default_rng(17)
    base = np.cumsum(r.normal(0, 1, n))
    close = 100 + base
    close = close - close.min() + 90
    close[-1] = close.max()
    volume = r.uniform(9000, 11000, n)
    volume[-5:] = 40000
    raw = _build_raw(ts_list, close, volume)["raw"]
    nifty_close = np.linspace(100, 110, n)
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

    result = await scanner.run_full_scan()

    assert result["signals"], "expected at least one institutional signal"
    sig = result["signals"][0]
    assert sig["symbol"] == "NIFTYBEES.NS"
    assert sig["signal_type"] == "BUY"
    assert sig["entry_price"] > 0
    assert sig["stop_loss"] < sig["entry_price"]
    assert sig["target"] > sig["entry_price"]
    risk_reward = (sig["target"] - sig["entry_price"]) / (sig["entry_price"] - sig["stop_loss"])
    assert risk_reward > 0

    # Persisted to signal_history.
    db_session.expire_all()
    rows = (await db_session.execute(select(SignalHistory))).scalars().all()
    persisted = [r for r in rows if r.symbol == "NIFTYBEES.NS"]
    assert persisted, "signal was not persisted"
    assert persisted[-1].entry_price == sig["entry_price"]
    assert persisted[-1].stop_loss == sig["stop_loss"]
    assert persisted[-1].target == sig["target"]

    # Frontend-facing API returns the same signal.
    resp = authed_client.get("/api/signals/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["signals"]
    assert body["signals"][0]["entry_price"] == sig["entry_price"]


# ---------------------------------------------------------------------------
# Priority 2 — Shadow trading lifecycle + persistence
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_shadow_trading_lifecycle_and_persistence(db_session):
    from app.models.shadow_ledger import ShadowLedgerEntry
    from app.services.shadow_ledger import log_shadow_signals, resolve_shadow_entries
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select

    await _reset(db_session)

    signal = {
        "symbol": "TEST.NS", "asset_type": "STOCK", "tier": "INSTITUTIONAL",
        "entry_price": 100.0, "stop_loss": 95.0, "target": 110.0,
        "strength_score": 88, "rules_passed": ["atr_breakout", "volume_spike"],
        "market_regime": "BULLISH",
    }
    created = await log_shadow_signals(db_session, [signal])
    assert len(created) == 1

    entry = (await db_session.execute(select(ShadowLedgerEntry))).scalar_one()
    assert entry.status == "OPEN"
    assert entry.pnl is None

    entry_time = entry.entry_time
    later = pytz.UTC.localize(entry_time + timedelta(minutes=30)).astimezone(IST)

    def _scan_result(specs):
        return {
            "symbol": "TEST.NS", "error": None,
            "raw": {
                "timestamp": [int(ts.timestamp()) for ts, *_ in specs],
                "indicators": {"quote": [{
                    "open": [c for *_, c in specs],
                    "high": [h for _, h, _, _ in specs],
                    "low": [l for _, _, l, _ in specs],
                    "close": [c for *_, c in specs],
                    "volume": [100000.0] * len(specs),
                }]},
            },
        }

    batch = {"TEST.NS": _scan_result([
        (later, 106.0, 99.0, 104.0),
        (later + timedelta(minutes=15), 111.0, 105.0, 110.0),
    ])}

    first = await resolve_shadow_entries(db_session, batch, now=IST.localize(datetime(2026, 8, 4, 11, 0)))
    second = await resolve_shadow_entries(db_session, batch, now=IST.localize(datetime(2026, 8, 4, 11, 0)))

    assert len(first) == 1
    assert first[0]["exit_reason"] == "TARGET_HIT"
    assert first[0]["exit_price"] == 110.0
    assert first[0]["pnl"] == 10.0
    assert second == []

    # Persisted across a fresh session (simulates restart).
    async with AsyncSessionLocal() as session:
        row = (await session.execute(select(ShadowLedgerEntry))).scalar_one()
        assert row.status == "CLOSED"
        assert row.exit_reason == "TARGET_HIT"
        assert row.exit_price == 110.0
        assert row.pnl == 10.0

    # Portfolio is untouched by shadow trading.
    from app.models.portfolio import Portfolio
    portfolio = (await db_session.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
    assert portfolio.total_trades == 0
    assert portfolio.available_capital == 500000.0


# ---------------------------------------------------------------------------
# Priority 3 — Market data resolution
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_market_data_resolution_states(db_session, monkeypatch):
    from app.services import paper_trading

    now = datetime.utcnow()

    async def ok_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": symbols[0], "raw": {
            "timestamp": [int(now.timestamp())],
            "indicators": {"quote": [{"open": [104.0], "high": [106.0], "low": [103.0],
                                      "close": [105.0], "volume": [1000]}]},
        }, "error": None}]

    monkeypatch.setattr(paper_trading, "fetch_all", ok_fetch)
    res = await paper_trading.resolve_market_exit_price("TEST.NS")
    assert res["price"] == 105.0
    assert res["source"] == "MARKET_PRICE"
    assert res["error"] is None

    # Stale.
    stale_time = now - timedelta(seconds=3600)
    async def stale_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": symbols[0], "raw": {
            "timestamp": [int(stale_time.timestamp())],
            "indicators": {"quote": [{"open": [104.0], "high": [106.0], "low": [103.0],
                                      "close": [105.0], "volume": [1000]}]},
        }, "error": None}]
    monkeypatch.setattr(paper_trading, "fetch_all", stale_fetch)
    res = await paper_trading.resolve_market_exit_price("TEST.NS")
    assert res["price"] is None
    assert "stale" in (res["error"] or "").lower()

    # Provider failure.
    async def fail_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": symbols[0], "raw": None, "error": "404 Not Found"}]
    monkeypatch.setattr(paper_trading, "fetch_all", fail_fetch)
    res = await paper_trading.resolve_market_exit_price("TEST.NS")
    assert res["price"] is None
    assert res["error"]

    # Invalid (non-positive) price.
    async def invalid_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": symbols[0], "raw": {
            "timestamp": [int(now.timestamp())],
            "indicators": {"quote": [{"open": [0.0], "high": [0.0], "low": [0.0],
                                      "close": [0.0], "volume": [1000]}]},
        }, "error": None}]
    monkeypatch.setattr(paper_trading, "fetch_all", invalid_fetch)
    res = await paper_trading.resolve_market_exit_price("TEST.NS")
    assert res["price"] is None
    assert "invalid" in (res["error"] or "").lower()

    # Missing price data (NaN dropped -> empty frame).
    async def nan_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": symbols[0], "raw": {
            "timestamp": [int(now.timestamp())],
            "indicators": {"quote": [{"open": [float("nan")], "high": [float("nan")],
                                      "low": [float("nan")], "close": [float("nan")],
                                      "volume": [1000]}]},
        }, "error": None}]
    monkeypatch.setattr(paper_trading, "fetch_all", nan_fetch)
    res = await paper_trading.resolve_market_exit_price("TEST.NS")
    assert res["price"] is None


# ---------------------------------------------------------------------------
# Priority 4 — Portfolio valuation + analytics edge cases
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_portfolio_valuation_missing_price(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await _reset(db_session)
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    db_session.add(Position(symbol="MISSING.NS", entry_price=100.0, quantity=10,
                           stop_loss=95.0, target=110.0, status="OPEN", opened_at=now))
    await db_session.commit()

    async def fake_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": "MISSING.NS", "raw": None, "error": "404 Not Found"}]

    monkeypatch.setattr(portfolio_api, "fetch_all", fake_fetch)

    resp = authed_client.get("/api/portfolio/valuation")
    assert resp.status_code == 200
    body = resp.json()
    assert body["positions_with_price"] == 0
    assert body["total_unrealized_pnl"] == 0.0
    assert body["open_positions"][0]["price_available"] is False


@pytest.mark.asyncio
async def test_analytics_edge_cases(db_session, authed_client):
    from app.models.position import Position
    from sqlalchemy import delete

    await db_session.execute(delete(Position))
    await db_session.commit()

    resp = authed_client.get("/api/analytics/performance")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_trades"] == 0
    assert body["win_rate_pct"] == 0.0
    assert body["profit_factor"] is None
    assert body["max_drawdown_amount"] is None

    now = datetime.utcnow()
    db_session.add(Position(symbol="WIN.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                           target=110.0, status="TARGET_HIT", exit_price=110.0,
                           realized_pnl=100.0, opened_at=now, closed_at=now))
    await db_session.commit()

    resp = authed_client.get("/api/analytics/performance")
    body = resp.json()
    assert body["total_trades"] == 1
    assert body["winning_trades"] == 1
    assert body["losing_trades"] == 0
    assert body["win_rate_pct"] == 100.0
    assert body["profit_factor"] is None
    assert body["max_drawdown_amount"] == 0.0


# ---------------------------------------------------------------------------
# Priority 5/6 supporting checks — close alias + server-side price
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_close_at_market_alias_ignores_client_exit_price(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await _reset(db_session)
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    position = Position(symbol="TEST.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                        target=110.0, status="OPEN", opened_at=now)
    db_session.add(position)
    await db_session.commit()
    await db_session.refresh(position)

    async def fake_resolve(symbol):
        return {"price": 108.5, "fetched_at": now, "source": "MARKET_PRICE",
                "error": None, "slippage_bps": None}

    monkeypatch.setattr(portfolio_api, "resolve_market_exit_price", fake_resolve)

    for path in (f"/api/portfolio/positions/{position.id}/close?exit_price=999",
                 f"/api/portfolio/positions/{position.id}/close-at-market?exit_price=999"):
        # position already closed after first call; reopen for second
        pass

    # First call via canonical endpoint.
    r1 = authed_client.post(f"/api/portfolio/positions/{position.id}/close?exit_price=999",
                            headers={"Origin": "http://testserver"})
    assert r1.status_code == 200
    assert r1.json()["exit_price"] == 108.5

    # Reopen for alias test.
    from sqlalchemy import update
    await db_session.execute(update(Position).where(Position.id == position.id).values(
        status="OPEN", exit_price=None, realized_pnl=None, closed_at=None))
    await db_session.commit()

    r2 = authed_client.post(f"/api/portfolio/positions/{position.id}/close-at-market?exit_price=999",
                            headers={"Origin": "http://testserver"})
    assert r2.status_code == 200
    assert r2.json()["exit_price"] == 108.5
    assert r2.json()["exit_price_source"] == "MARKET_PRICE"
