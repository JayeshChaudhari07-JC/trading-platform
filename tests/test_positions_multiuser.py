"""Multi-user position uniqueness tests.

Prove the business rule introduced by migration 0013:
* User A can hold an OPEN position in RELIANCE.NS.
* User B can independently hold an OPEN position in RELIANCE.NS.
* User A cannot hold two OPEN RELIANCE.NS positions at once.
* Each user's capital and portfolio remain independent.
"""
import asyncio
import os
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests.multiuser_support import (
    BASE_URL,
    DEFAULT_PASSWORD,
    async_login,
    async_register,
    configure_auth,
    random_email,
)

ORIGIN = {"Origin": BASE_URL}


@pytest.fixture
def configured_auth(monkeypatch):
    return configure_auth(monkeypatch)


# ---------------------------------------------------------------------------
# Sync API-level tests (TestClient)
# ---------------------------------------------------------------------------


async def _seed_signal(db_session, symbol):
    from app.models.signal import SignalHistory

    signal = SignalHistory(
        symbol=symbol,
        asset_type="STOCK",
        signal_type="BUY",
        entry_price=100.0,
        stop_loss=95.0,
        target=110.0,
        atr_value=1.0,
        market_regime="BULLISH",
        tier="INSTITUTIONAL",
    )
    db_session.add(signal)
    await db_session.commit()
    await db_session.refresh(signal)
    return signal.id


@pytest.fixture
def two_clients(configured_auth):
    from app.main import app

    c1 = TestClient(app, follow_redirects=False)
    c1.account = __import__("tests.multiuser_support", fromlist=["sync_register"]).sync_register(c1)
    c2 = TestClient(app, follow_redirects=False)
    c2.account = __import__("tests.multiuser_support", fromlist=["sync_register"]).sync_register(c2)
    return c1, c2


@pytest.mark.asyncio
async def test_two_different_users_can_open_same_symbol(db_session, two_clients, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def _ok_validate(*a, **k):
        return True, None
    monkeypatch.setattr(portfolio_api, "validate_entry_quote", _ok_validate)

    c1, c2 = two_clients
    signal_id = await _seed_signal(db_session, "RELIANCE.NS")

    r1 = c1.post("/api/portfolio/positions/open", json={"signal_id": signal_id}, headers=ORIGIN)
    r2 = c2.post("/api/portfolio/positions/open", json={"signal_id": signal_id}, headers=ORIGIN)
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text

    p1 = c1.get("/api/portfolio/").json()
    p2 = c2.get("/api/portfolio/").json()
    assert [p["symbol"] for p in p1["open_positions"]] == ["RELIANCE.NS"]
    assert [p["symbol"] for p in p2["open_positions"]] == ["RELIANCE.NS"]


@pytest.mark.asyncio
async def test_same_user_cannot_open_same_symbol_twice(db_session, configured_auth):
    from app.main import app
    from tests.multiuser_support import sync_register
    from app.api import portfolio as portfolio_api

    monkeypatch = pytest.MonkeyPatch()
    async def _ok_validate(*a, **k):
        return True, None
    monkeypatch.setattr(portfolio_api, "validate_entry_quote", _ok_validate)

    client = TestClient(app, follow_redirects=False)
    client.account = sync_register(client)

    id1 = await _seed_signal(db_session, "DUPUSER.NS")
    id2 = await _seed_signal(db_session, "DUPUSER.NS")

    first = client.post("/api/portfolio/positions/open", json={"signal_id": id1}, headers=ORIGIN)
    assert first.status_code == 200, first.text

    second = client.post("/api/portfolio/positions/open", json={"signal_id": id2}, headers=ORIGIN)
    assert second.status_code == 409, second.text
    monkeypatch.undo()


@pytest.mark.asyncio
async def test_different_users_capital_independent(db_session, two_clients, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def _ok_validate(*a, **k):
        return True, None
    monkeypatch.setattr(portfolio_api, "validate_entry_quote", _ok_validate)

    c1, c2 = two_clients
    before1 = c1.get("/api/portfolio/").json()["available_capital"]
    before2 = c2.get("/api/portfolio/").json()["available_capital"]

    signal_id = await _seed_signal(db_session, "CAPITAL.NS")
    r1 = c1.post("/api/portfolio/positions/open", json={"signal_id": signal_id}, headers=ORIGIN)
    assert r1.status_code == 200, r1.text

    after1 = c1.get("/api/portfolio/").json()["available_capital"]
    after2 = c2.get("/api/portfolio/").json()["available_capital"]

    assert after1 < before1, "opener's capital should decrease"
    assert after2 == before2, "other user's capital must be untouched"


# ---------------------------------------------------------------------------
# Async concurrency test
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def make_client(configured_auth):
    from app.main import app

    opened = []

    async def _make(**kwargs):
        client = AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL, **kwargs)
        opened.append(client)
        return client

    yield _make
    for client in opened:
        await client.aclose()


@pytest.mark.asyncio
async def test_concurrent_cross_user_same_symbol(make_client):
    from app.db.session import AsyncSessionLocal
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio
    from app.services.paper_trading import open_position, get_or_create_portfolio
    from sqlalchemy import select

    c1 = await make_client()
    acc1 = await async_register(c1)
    c2 = await make_client()
    acc2 = await async_register(c2)

    # Ensure portfolios exist with enough capital.
    async with AsyncSessionLocal() as s:
        p1 = await get_or_create_portfolio(s, acc1["id"])
        p1.available_capital = 5000.0
        p2 = await get_or_create_portfolio(s, acc2["id"])
        p2.available_capital = 5000.0
        await s.commit()

        sig1 = SignalHistory(
            symbol="CONCROSS.NS", asset_type="STOCK", signal_type="BUY",
            entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
            market_regime="BULLISH", tier="INSTITUTIONAL",
        )
        sig2 = SignalHistory(
            symbol="CONCROSS.NS", asset_type="STOCK", signal_type="BUY",
            entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
            market_regime="BULLISH", tier="INSTITUTIONAL",
        )
        s.add(sig1)
        s.add(sig2)
        await s.commit()
        await s.refresh(sig1)
        await s.refresh(sig2)
        sig1_id, sig2_id = sig1.id, sig2.id

    barrier = asyncio.Barrier(2)

    async def worker(user_id, signal_id):
        async with AsyncSessionLocal() as session:
            sig = await session.get(SignalHistory, signal_id)
            await barrier.wait()
            try:
                pos = await asyncio.wait_for(open_position(session, sig, user_id), timeout=10.0)
                return ("ok", pos.id if pos is not None else None)
            except Exception as exc:
                return ("err", getattr(exc, "status_code", str(exc)))

    results = await asyncio.gather(
        worker(acc1["id"], sig1_id),
        worker(acc2["id"], sig2_id),
        return_exceptions=True,
    )
    statuses = [r[0] if isinstance(r, tuple) else "exc" for r in results]
    assert statuses.count("ok") == 2, f"expected both to succeed, got {statuses}"

    async with AsyncSessionLocal() as verify:
        from app.models.position import Position

        positions = (await verify.execute(
            select(Position).where(Position.symbol == "CONCROSS.NS", Position.status == "OPEN")
        )).scalars().all()
        assert len(positions) == 2, f"expected 2 OPEN positions, got {len(positions)}"
        user_ids = {p.user_id for p in positions}
        assert user_ids == {acc1["id"], acc2["id"]}

        for uid in (acc1["id"], acc2["id"]):
            portfolio = (await verify.execute(
                select(Portfolio).where(Portfolio.user_id == uid)
            )).scalar_one()
            assert portfolio.available_capital == 4000.0, (
                f"user {uid} capital should be 4000.0, got {portfolio.available_capital}"
            )
