import os
import sys
import secrets
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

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

    client = TestClient(app, follow_redirects=False)
    login = client.post(
        "/api/auth/login",
        json={"password": configured_auth},
        headers={"Origin": "http://testserver"},
    )
    assert login.status_code == 200
    return client


async def _reset(db):
    from app.models.position import Position
    from sqlalchemy import delete

    await db.execute(delete(Position))
    await db.commit()


@pytest.mark.asyncio
async def test_portfolio_valuation_computes_unrealized_pnl(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await _reset(db_session)
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    db_session.add(Position(
        symbol="TEST.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
        target=110.0, status="OPEN", opened_at=now,
    ))
    await db_session.commit()

    async def fake_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": "TEST.NS", "raw": {
            "timestamp": [int(now.timestamp())],
            "indicators": {"quote": [{"open": [101.0], "high": [102.0], "low": [100.5],
                                      "close": [105.0], "volume": [1000]}]},
        }, "error": None}]

    monkeypatch.setattr(portfolio_api, "fetch_all", fake_fetch)

    response = authed_client.get("/api/portfolio/valuation")
    assert response.status_code == 200
    body = response.json()
    assert body["positions_with_price"] == 1
    assert body["total_unrealized_pnl"] == 50.0
    assert body["open_positions"][0]["unrealized_pnl"] == 50.0
    assert body["open_positions"][0]["unrealized_pnl_pct"] == 5.0


@pytest.mark.asyncio
async def test_portfolio_valuation_reports_missing_price(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await _reset(db_session)
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    db_session.add(Position(
        symbol="MISSING.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
        target=110.0, status="OPEN", opened_at=now,
    ))
    await db_session.commit()

    async def fake_fetch(symbols, interval="15m", rng="1d"):
        return [{"symbol": "MISSING.NS", "raw": None, "error": "404 Not Found"}]

    monkeypatch.setattr(portfolio_api, "fetch_all", fake_fetch)

    response = authed_client.get("/api/portfolio/valuation")
    assert response.status_code == 200
    body = response.json()
    assert body["positions_with_price"] == 0
    assert body["total_unrealized_pnl"] == 0.0
    assert body["open_positions"][0]["price_available"] is False


@pytest.mark.asyncio
async def test_analytics_performance_aggregates_closed_trades(db_session, authed_client):
    from app.models.position import Position
    from sqlalchemy import delete

    await db_session.execute(delete(Position))
    now = datetime.utcnow()
    db_session.add_all([
        Position(symbol="WIN.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                 target=110.0, status="TARGET_HIT", exit_price=110.0, realized_pnl=100.0,
                 opened_at=now - timedelta(hours=2), closed_at=now - timedelta(hours=1)),
        Position(symbol="LOSS.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
                 target=110.0, status="SL_HIT", exit_price=95.0, realized_pnl=-50.0,
                 opened_at=now - timedelta(hours=3), closed_at=now - timedelta(minutes=30)),
    ])
    await db_session.commit()

    response = authed_client.get("/api/analytics/performance")
    assert response.status_code == 200
    body = response.json()
    assert body["total_trades"] == 2
    assert body["winning_trades"] == 1
    assert body["losing_trades"] == 1
    assert body["total_realized_pnl"] == 50.0
    assert body["profit_factor"] == 2.0
    assert body["best_trade_pnl"] == 100.0
    assert body["worst_trade_pnl"] == -50.0


def test_new_read_endpoints_require_authentication(configured_auth):
    from app.main import app

    anonymous = TestClient(app, follow_redirects=False)
    assert anonymous.get("/api/portfolio/valuation").status_code == 401
    assert anonymous.get("/api/analytics/performance").status_code == 401


@pytest.mark.asyncio
async def test_close_position_uses_server_resolved_market_price(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await _reset(db_session)
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    position = Position(
        symbol="TEST.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
        target=110.0, status="OPEN", opened_at=now,
    )
    db_session.add(position)
    await db_session.commit()
    await db_session.refresh(position)

    async def fake_resolve(symbol):
        return {
            "price": 108.5,
            "fetched_at": now,
            "source": "MARKET_PRICE",
            "error": None,
            "slippage_bps": None,
        }

    monkeypatch.setattr(portfolio_api, "resolve_market_exit_price", fake_resolve)

    response = authed_client.post(f"/api/portfolio/positions/{position.id}/close", headers={"Origin": "http://testserver"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "MANUALLY_CLOSED"
    assert body["exit_price"] == 108.5
    assert body["exit_price_source"] == "MARKET_PRICE"
    assert body["realized_pnl"] == 85.0


@pytest.mark.asyncio
async def test_close_position_rejects_unavailable_market_price(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await _reset(db_session)
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    position = Position(
        symbol="TEST.NS", entry_price=100.0, quantity=10, stop_loss=95.0,
        target=110.0, status="OPEN", opened_at=now,
    )
    db_session.add(position)
    await db_session.commit()
    await db_session.refresh(position)

    async def fake_resolve(symbol):
        return {"price": None, "fetched_at": None, "source": None, "error": "Market price is stale (3600s old)", "slippage_bps": None}

    monkeypatch.setattr(portfolio_api, "resolve_market_exit_price", fake_resolve)

    response = authed_client.post(f"/api/portfolio/positions/{position.id}/close", headers={"Origin": "http://testserver"})
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_close_position_records_slippage_metadata(db_session, authed_client, monkeypatch):
    from app.models.position import Position
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api
    from sqlalchemy import delete

    await db_session.execute(delete(Position))
    await db_session.commit()
    await get_or_create_portfolio(db_session)
    now = datetime.utcnow()
    position = Position(symbol="TEST.NS", entry_price=100.0, quantity=10, stop_loss=95.0, target=110.0, status="OPEN", opened_at=now)
    db_session.add(position)
    await db_session.commit()
    await db_session.refresh(position)

    async def fake_resolve(symbol):
        return {
            "price": 107.0,
            "fetched_at": now,
            "source": "MARKET_PRICE_WITH_SLIPPAGE",
            "error": None,
            "slippage_bps": 10.0,
        }

    monkeypatch.setattr(portfolio_api, "resolve_market_exit_price", fake_resolve)

    response = authed_client.post(f"/api/portfolio/positions/{position.id}/close", headers={"Origin": "http://testserver"})
    assert response.status_code == 200
    body = response.json()
    assert body["exit_price"] == 107.0
    assert body["exit_price_source"] == "MARKET_PRICE_WITH_SLIPPAGE"
    assert body["exit_slippage_bps"] == 10.0


@pytest.mark.asyncio
async def test_analytics_drawdown_pct(db_session, authed_client):
    from app.models.position import Position
    from sqlalchemy import delete

    await db_session.execute(delete(Position))
    await db_session.commit()
    now = datetime.utcnow()
    db_session.add_all([
        Position(symbol="A", entry_price=100.0, quantity=1, stop_loss=90.0, target=110.0, status="TARGET_HIT", exit_price=110.0, realized_pnl=100.0, opened_at=now - timedelta(hours=2), closed_at=now - timedelta(hours=1)),
        Position(symbol="B", entry_price=100.0, quantity=1, stop_loss=90.0, target=110.0, status="SL_HIT", exit_price=94.0, realized_pnl=-60.0, opened_at=now - timedelta(hours=1), closed_at=now),
    ])
    await db_session.commit()

    response = authed_client.get("/api/analytics/performance")
    assert response.status_code == 200
    body = response.json()
    assert body["max_drawdown_amount"] == 60.0
    assert body["max_drawdown_pct"] == 60.0
