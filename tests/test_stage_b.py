import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.mark.asyncio
async def test_validate_trade_levels_buy_and_sell(db_session):
    from app.services.paper_trading import validate_trade_levels

    assert validate_trade_levels("BUY", 100.0, 95.0, 110.0) is True
    assert validate_trade_levels("SELL", 100.0, 105.0, 90.0) is True
    assert validate_trade_levels("BUY", 100.0, 105.0, 110.0) is False
    assert validate_trade_levels("BUY", 100.0, 95.0, 96.0) is False


@pytest.mark.asyncio
async def test_risk_based_quantity_caps_by_risk_and_allocation(db_session):
    from app.services.paper_trading import risk_based_quantity

    qty = risk_based_quantity(500000.0, 100.0, 95.0)
    assert qty > 0
    assert qty <= int(500000.0 * 0.25 / 100.0)


@pytest.mark.asyncio
async def test_duplicate_open_position_rejected(db_session):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import open_position
    from fastapi import HTTPException

    signal = SignalHistory(
        symbol="DUP.NS", asset_type="STOCK", signal_type="BUY",
        entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)

    first = await open_position(db_session, signal)
    assert first is not None

    second_signal = SignalHistory(
        symbol="DUP.NS", asset_type="STOCK", signal_type="BUY",
        entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(second_signal)
    await db_session.commit()
    await db_session.refresh(second_signal)

    with pytest.raises(HTTPException) as exc:
        await open_position(db_session, second_signal)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_concurrent_capital_reservation_does_not_overdraw(db_session):
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio
    from sqlalchemy import select
    from app.services.paper_trading import open_position


    signals = []
    for i in range(3):
        s = SignalHistory(
            symbol=f"CONC{i}.NS", asset_type="STOCK", signal_type="BUY",
            entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
            market_regime="BULLISH", tier="INSTITUTIONAL",
        )
        db_session.add(s)
        signals.append(s)
    await db_session.commit()
    for s in signals:
        await db_session.refresh(s)

    positions = []
    for s in signals:
        pos = await open_position(db_session, s)
        positions.append(pos)

    portfolio = (await db_session.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
    assert portfolio.available_capital >= 0
    assert all(p is not None for p in positions)


@pytest.mark.asyncio
async def test_entry_quote_validation_rejects_stale(monkeypatch):
    from app.services import paper_trading

    async def fake_fetch(symbol):
        return 100.0, datetime.utcnow() - timedelta(hours=1), None

    monkeypatch.setattr(paper_trading, "fetch_latest_quote", fake_fetch)
    ok, msg = await paper_trading.validate_entry_quote("X.NS", 100.0)
    assert ok is False
    assert "stale" in (msg or "").lower()


import asyncio


async def _ensure_portfolio(session, available_capital):
    from app.services.paper_trading import get_or_create_portfolio

    portfolio = await get_or_create_portfolio(session)
    portfolio.available_capital = available_capital
    await session.commit()
    return portfolio


@pytest.mark.asyncio
async def test_concurrent_same_symbol_entries(db_session):
    from app.models.signal import SignalHistory
    from app.db.session import AsyncSessionLocal
    from app.services.paper_trading import open_position
    from fastapi import HTTPException
    from sqlalchemy import select

    from sqlalchemy import delete
    from app.models.position import Position
    async with AsyncSessionLocal() as setup:
        await setup.commit()
        await _ensure_portfolio(setup, 5000.0)
        ids = []
        for _ in range(2):
            sig = SignalHistory(
                symbol="RACE.NS", asset_type="STOCK", signal_type="BUY",
                entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
                market_regime="BULLISH", tier="INSTITUTIONAL",
            )
            setup.add(sig)
            await setup.flush()
            ids.append(sig.id)
        await setup.commit()

    async def worker(signal_id):
        async with AsyncSessionLocal() as session:
            sig = await session.get(SignalHistory, signal_id)
            try:
                pos = await open_position(session, sig)
                return ("ok", pos.id if pos is not None else None)
            except HTTPException as exc:
                return ("http", exc.status_code)

    results = await asyncio.gather(worker(ids[0]), worker(ids[1]))
    statuses = [r[0] for r in results]
    assert statuses.count("ok") == 1
    assert statuses.count("http") == 1
    assert any(r[1] == 409 for r in results if r[0] == "http")

    async with AsyncSessionLocal() as verify:
        positions = (await verify.execute(
            select(__import__("app.models.position", fromlist=["Position"]).Position).where(
                __import__("app.models.position", fromlist=["Position"]).Position.symbol == "RACE.NS",
                __import__("app.models.position", fromlist=["Position"]).Position.status == "OPEN",
            )
        )).scalars().all()
        assert len(positions) == 1
        portfolio = (await verify.execute(
            select(__import__("app.models.portfolio", fromlist=["Portfolio"]).Portfolio).where(
                __import__("app.models.portfolio", fromlist=["Portfolio"]).Portfolio.id == 1
            )
        )).scalar_one()
        assert portfolio.available_capital == 4000.0


@pytest.mark.asyncio
async def test_concurrent_limited_capital_entries(db_session):
    from app.models.signal import SignalHistory
    from app.db.session import AsyncSessionLocal
    from app.services.paper_trading import open_position
    from sqlalchemy import select

    from sqlalchemy import delete
    from app.models.position import Position
    async with AsyncSessionLocal() as setup:
        await setup.commit()
        await _ensure_portfolio(setup, 500.0)
        ids = []
        for i in range(6):
            sig = SignalHistory(
                symbol=f"LIMIT{i}.NS", asset_type="STOCK", signal_type="BUY",
                entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
                market_regime="BULLISH", tier="INSTITUTIONAL",
            )
            setup.add(sig)
            await setup.flush()
            ids.append(sig.id)
        await setup.commit()

    async def worker(signal_id):
        async with AsyncSessionLocal() as session:
            sig = await session.get(SignalHistory, signal_id)
            pos = await open_position(session, sig)
            return pos.id if pos is not None else None

    results = await asyncio.gather(*(worker(i) for i in ids))
    successes = [r for r in results if r is not None]
    assert len(successes) >= 1

    async with AsyncSessionLocal() as verify:
        from app.models.position import Position
        from app.models.portfolio import Portfolio

        positions = (await verify.execute(
            select(Position).where(Position.symbol.like("LIMIT%.NS"), Position.status == "OPEN")
        )).scalars().all()
        portfolio = (await verify.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        assert portfolio.available_capital >= 0
        reserved = 500.0 - portfolio.available_capital
        assert reserved <= 500.0
        assert len(positions) == len(successes)


@pytest.mark.asyncio
async def test_open_position_rejects_stale_quote(db_session, authed_client, monkeypatch):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await get_or_create_portfolio(db_session)
    signal = SignalHistory(
        symbol="STALE.NS", asset_type="STOCK", signal_type="BUY",
        entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)

    async def fake_validate(symbol, entry):
        return False, "Quote is stale (400s old)"

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)
    response = authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": signal.id},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 400
    assert "stale" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_open_position_rejects_quote_deviation(db_session, authed_client, monkeypatch):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api

    await get_or_create_portfolio(db_session)
    signal = SignalHistory(
        symbol="DEVIATION.NS", asset_type="STOCK", signal_type="BUY",
        entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)

    async def fake_validate(symbol, entry):
        return False, "Entry price deviates 5.00% from latest quote"

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)
    response = authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": signal.id},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 400
    assert "deviates" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_open_position_rejects_invalid_buy_levels(db_session, authed_client):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import get_or_create_portfolio
    from sqlalchemy import select
    from app.models.portfolio import Portfolio

    await get_or_create_portfolio(db_session)
    signal = SignalHistory(
        symbol="BADBUY.NS", asset_type="STOCK", signal_type="BUY",
        entry_price=100.0, stop_loss=105.0, target=110.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)

    before = (await db_session.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one().available_capital
    response = authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": signal.id},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 400
    after = (await db_session.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one().available_capital
    assert before == after


@pytest.mark.asyncio
async def test_open_position_rejects_invalid_sell_levels(db_session, authed_client):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import get_or_create_portfolio

    await get_or_create_portfolio(db_session)
    signal = SignalHistory(
        symbol="BADSELL.NS", asset_type="STOCK", signal_type="SELL",
        entry_price=100.0, stop_loss=95.0, target=90.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)

    response = authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": signal.id},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_failed_entry_does_not_change_capital_or_history(db_session, authed_client, monkeypatch):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import get_or_create_portfolio
    from app.api import portfolio as portfolio_api
    from sqlalchemy import select
    from app.models.portfolio import Portfolio
    from app.models.position import Position

    await get_or_create_portfolio(db_session)
    # Force zero available capital so entry fails after validation passes.
    portfolio = (await db_session.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
    portfolio.available_capital = 0.0
    await db_session.commit()

    signal = SignalHistory(
        symbol="NOCAP.NS", asset_type="STOCK", signal_type="BUY",
        entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
        market_regime="BULLISH", tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)
    response = authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": signal.id},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 400

    positions = (await db_session.execute(select(Position))).scalars().all()
    assert len(positions) == 0
    capital = (await db_session.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one().available_capital
    assert capital == 0.0


import secrets
from fastapi.testclient import TestClient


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


@pytest.mark.asyncio
async def test_open_candidate_failed_entry_does_not_leave_orphan(db_session):
    from app.services.paper_trading import open_candidate_position, get_or_create_portfolio
    from app.models.signal import SignalHistory
    from sqlalchemy import select

    await get_or_create_portfolio(db_session)
    portfolio = (await db_session.execute(select(__import__("app.models.portfolio", fromlist=["Portfolio"]).Portfolio).where(__import__("app.models.portfolio", fromlist=["Portfolio"]).Portfolio.id == 1))).scalar_one()
    portfolio.available_capital = 0.0
    await db_session.commit()

    before = len((await db_session.execute(select(SignalHistory))).scalars().all())
    candidate = {
        "symbol": "CAND.NS", "asset_type": "STOCK", "signal_type": "BUY",
        "entry_price": 100.0, "stop_loss": 95.0, "target": 110.0,
        "atr_value": 1.0, "market_regime": "BULLISH", "tier": "DEVELOPING",
    }
    result = await open_candidate_position(db_session, candidate)
    assert result is None
    after = len((await db_session.execute(select(SignalHistory))).scalars().all())
    assert after == before
