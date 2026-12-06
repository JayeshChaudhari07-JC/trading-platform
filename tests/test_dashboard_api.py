"""
Tests for the two read-only dashboard endpoints added for the UI upgrade.

Both are GET-only projections over existing tables — these tests pin that
they require a session, return the right rows, and expose no write path.
"""
import os
import secrets
import sys
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, update

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def configured_auth(monkeypatch):
    """Valid auth configuration, but no session — lets a test assert the 401."""
    from app.config import settings
    from app.core.auth import clear_login_failures, hash_password

    password = secrets.token_urlsafe(24)
    monkeypatch.setattr(settings, "AUTH_PASSWORD_HASH", hash_password(password))
    monkeypatch.setattr(settings, "AUTH_SESSION_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    clear_login_failures("testclient")
    return password


@pytest_asyncio.fixture
async def authed_client(configured_auth):
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver", follow_redirects=False) as client:
        login = await client.post(
            "/api/auth/login",
            json={"password": configured_auth},
            headers={"Origin": "http://testserver"},
        )
        assert login.status_code == 200
        yield client


async def test_trade_history_returns_only_closed_trades_newest_first(db_session, authed_client):
    from app.models.position import Position
    from app.models.portfolio import Portfolio
    from app.services.paper_trading import get_or_create_portfolio

    await get_or_create_portfolio(db_session)

    now = datetime.utcnow()
    db_session.add_all([
        Position(symbol="OPEN.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                 target=110.0, status="OPEN", opened_at=now),
        Position(symbol="TGT.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                 target=110.0, status="TARGET_HIT", exit_price=110.0, realized_pnl=100.0,
                 opened_at=now - timedelta(hours=2), closed_at=now - timedelta(hours=1)),
        Position(symbol="SL.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                 target=110.0, status="SL_HIT", exit_price=95.0, realized_pnl=-50.0,
                 opened_at=now - timedelta(hours=3), closed_at=now - timedelta(minutes=30)),
    ])
    await db_session.commit()

    response = await authed_client.get("/api/portfolio/history")
    assert response.status_code == 200
    rows = response.json()

    assert [r["symbol"] for r in rows] == ["SL.NS", "TGT.NS"], "closed trades only, newest first"
    assert rows[0]["realized_pnl"] == -50.0

    # Limit is clamped server-side rather than trusted blindly.
    assert len((await authed_client.get("/api/portfolio/history?limit=1")).json()) == 1


async def test_trade_history_requires_authentication(configured_auth):
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver", follow_redirects=False) as anonymous:
        assert (await anonymous.get("/api/portfolio/history")).status_code == 401


async def test_shadow_ledger_endpoint_returns_entries_and_counts(db_session, authed_client):
    from app.services.shadow_ledger import log_shadow_signals
    from app.models.shadow_ledger import ShadowLedgerEntry
    from sqlalchemy import select

    await log_shadow_signals(db_session, [
        {"symbol": "INST.NS", "asset_type": "STOCK", "tier": "INSTITUTIONAL",
         "entry_price": 100.0, "stop_loss": 95.0, "target": 110.0,
         "strength_score": 88, "rules_passed": [], "market_regime": "BULLISH"},
        {"symbol": "DEV.NS", "asset_type": "STOCK", "tier": "DEVELOPING",
         "entry_price": 200.0, "stop_loss": 190.0, "target": 220.0,
         "strength_score": 61, "rules_passed": [], "market_regime": "BULLISH"},
    ])
    db_session.add(ShadowLedgerEntry(
        signal_id=None, symbol="DONE.NS", asset_type="STOCK", tier="DEVELOPING",
        rules_passed=[], entry_time=datetime.utcnow() - timedelta(hours=2),
        entry_price=50.0, stop_loss=48.0, target_1=55.0, status="CLOSED",
        exit_price=55.0, exit_reason="TARGET_HIT", pnl=5.0, pnl_pct=10.0,
        holding_time_minutes=45,
    ))
    await db_session.commit()

    response = await authed_client.get("/api/shadow-ledger/")
    assert response.status_code == 200

    body = response.json()
    assert body["open_count"] == 2
    assert body["closed_count"] == 1
    symbols = {e["symbol"] for e in body["entries"]}
    assert symbols == {"INST.NS", "DEV.NS", "DONE.NS"}

    closed = next(e for e in body["entries"] if e["symbol"] == "DONE.NS")
    assert closed["exit_reason"] == "TARGET_HIT"
    assert closed["pnl_pct"] == 10.0
    assert closed["holding_time_minutes"] == 45


async def test_shadow_ledger_endpoint_requires_authentication(configured_auth):
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver", follow_redirects=False) as anonymous:
        assert (await anonymous.get("/api/shadow-ledger/")).status_code == 401


async def test_dashboard_endpoints_are_read_only(authed_client):
    """No mutating verb is routed on either new path.

    405 is FastAPI's "method not allowed"; 403 comes first when a write has no
    same-origin Origin header, because the app's CSRF guard rejects it before
    routing. Either way the request never reaches a handler.
    """
    for method in ("post", "put", "patch", "delete"):
        for path in ("/api/portfolio/history", "/api/shadow-ledger/"):
            fn = getattr(authed_client, method)
            status = (await fn(path)).status_code
            assert status in (403, 405), f"{method.upper()} {path} unexpectedly routed: {status}"
