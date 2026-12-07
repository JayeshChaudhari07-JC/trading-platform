"""Genuine PostgreSQL concurrency tests for paper-trading position opening.

These tests MUST run against a real PostgreSQL instance (SQLite serialises
access and cannot prove row-level locking). They are skipped automatically
when DATABASE_URL does not point at Postgres.

Run with:
    USE_EXTERNAL_DB=1 DATABASE_URL=postgresql://... pytest \\
        tests/test_stage_b_postgres_concurrency.py
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

DATABASE_URL = os.environ.get("DATABASE_URL", "")
IS_POSTGRES = "postgres" in DATABASE_URL.lower()

pytestmark = pytest.mark.skipif(
    not IS_POSTGRES,
    reason="PostgreSQL test database required; SQLite cannot prove concurrency.",
)


async def _setup_portfolio_and_signals(session, available_capital, symbols):
    from app.models.signal import SignalHistory
    from app.services.paper_trading import get_or_create_portfolio

    portfolio = await get_or_create_portfolio(session, for_update=False)
    portfolio.available_capital = available_capital
    await session.commit()

    ids = []
    for sym in symbols:
        sig = SignalHistory(
            symbol=sym,
            asset_type="STOCK",
            signal_type="BUY",
            entry_price=100.0,
            stop_loss=95.0,
            target=110.0,
            atr_value=1.0,
            market_regime="BULLISH",
            tier="INSTITUTIONAL",
        )
        session.add(sig)
        await session.flush()
        ids.append(sig.id)
    await session.commit()
    return ids


@pytest.mark.asyncio
async def test_two_sessions_same_symbol_race():
    """Two independent sessions race to open a position for the same symbol.

    Exactly one must succeed; the other must get HTTP 409. Capital must be
    reserved exactly once and there must be exactly one OPEN position.
    """
    from app.db.session import AsyncSessionLocal
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio
    from app.models.position import Position
    from app.services.paper_trading import open_position
    from fastapi import HTTPException
    from sqlalchemy import select

    async with AsyncSessionLocal() as setup:
        await _setup_portfolio_and_signals(setup, 5000.0, ["RACE.NS", "RACE.NS"])
        ids = [r[0] for r in (await setup.execute(
            select(SignalHistory.id).where(SignalHistory.symbol == "RACE.NS")
        )).all()]

    barrier = asyncio.Barrier(2)

    async def worker(signal_id):
        async with AsyncSessionLocal() as session:
            sig = await session.get(SignalHistory, signal_id)
            await barrier.wait()
            try:
                pos = await asyncio.wait_for(open_position(session, sig, None), timeout=10.0)
                return ("ok", pos.id if pos is not None else None)
            except HTTPException as exc:
                return ("http", exc.status_code)
            except asyncio.TimeoutError:
                return ("timeout", None)

    results = await asyncio.gather(worker(ids[0]), worker(ids[1]), return_exceptions=True)
    statuses = [r[0] if isinstance(r, tuple) else "exc" for r in results]

    assert statuses.count("ok") == 1, f"expected exactly one success, got {statuses}"
    assert statuses.count("http") == 1, f"expected exactly one 409, got {statuses}"
    assert any(r[1] == 409 for r in results if isinstance(r, tuple) and r[0] == "http")

    async with AsyncSessionLocal() as verify:
        positions = (await verify.execute(
            select(Position).where(Position.symbol == "RACE.NS", Position.status == "OPEN")
        )).scalars().all()
        assert len(positions) == 1, f"expected 1 OPEN position, got {len(positions)}"

        portfolio = (await verify.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        assert portfolio.available_capital == 4000.0, (
            f"capital should be 4000.0, got {portfolio.available_capital}"
        )


@pytest.mark.asyncio
async def test_limited_capital_never_over_reserved():
    """Six concurrent entries against 500 capital (each costs 100).

    Asserts reserved capital never exceeds available capital and the number
    of positions matches the number of successes.
    """
    from app.db.session import AsyncSessionLocal
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio
    from app.models.position import Position
    from app.services.paper_trading import open_position
    from sqlalchemy import select

    symbols = [f"LIMIT{i}.NS" for i in range(6)]

    async with AsyncSessionLocal() as setup:
        ids = await _setup_portfolio_and_signals(setup, 500.0, symbols)

    barrier = asyncio.Barrier(len(ids))

    async def worker(signal_id):
        async with AsyncSessionLocal() as session:
            sig = await session.get(SignalHistory, signal_id)
            await barrier.wait()
            try:
                pos = await asyncio.wait_for(open_position(session, sig, None), timeout=10.0)
                return pos.id if pos is not None else None
            except Exception:
                return None

    results = await asyncio.gather(*(worker(i) for i in ids), return_exceptions=True)
    successes = [r for r in results if isinstance(r, int)]

    async with AsyncSessionLocal() as verify:
        positions = (await verify.execute(
            select(Position).where(Position.symbol.like("LIMIT%.NS"), Position.status == "OPEN")
        )).scalars().all()
        portfolio = (await verify.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()

        assert portfolio.available_capital >= 0, "capital must never go negative"
        reserved = 500.0 - portfolio.available_capital
        assert reserved <= 500.0, f"over-reserved: {reserved}"
        assert len(positions) == len(successes), (
            f"position count {len(positions)} != successes {len(successes)}"
        )
        assert len(successes) >= 1


@pytest.mark.asyncio
async def test_concurrent_entries_rollback_on_failure():
    """A failed entry (invalid levels) must not mutate capital or history."""
    from app.db.session import AsyncSessionLocal
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio
    from app.services.paper_trading import open_position

    async with AsyncSessionLocal() as setup:
        await _setup_portfolio_and_signals(setup, 1000.0, ["BAD.NS"])
        sig_id = (await setup.execute(
            __import__("sqlalchemy").select(SignalHistory.id).where(SignalHistory.symbol == "BAD.NS")
        )).scalar_one()

    # Corrupt the signal's levels so validation fails.
    async with AsyncSessionLocal() as s:
        sig = await s.get(SignalHistory, sig_id)
        sig.stop_loss = 200.0  # invalid for BUY (stop must be < entry)
        sig.target = 50.0
        await s.commit()

    async with AsyncSessionLocal() as session:
        sig = await session.get(SignalHistory, sig_id)
        result = await open_position(session, sig, None)
        assert result is None

    async with AsyncSessionLocal() as verify:
        portfolio = (await verify.execute(
            __import__("sqlalchemy").select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        assert portfolio.available_capital == 1000.0, "capital must be unchanged on failure"


@pytest.mark.asyncio
async def test_two_sessions_same_position_close_race():
    """Two independent sessions race to close the same OPEN position.

    Exactly one must succeed; the other must get False (already closed).
    Capital / P&L / trade counters must be credited exactly once.
    """
    from app.db.session import AsyncSessionLocal
    from app.models.portfolio import Portfolio
    from app.models.position import Position
    from app.services.paper_trading import _close_position_atomic
    from sqlalchemy import select

    async with AsyncSessionLocal() as setup:
        portfolio = (await setup.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        portfolio.available_capital = 4000.0
        portfolio.total_realized_pnl = 0.0
        portfolio.total_trades = 0
        portfolio.winning_trades = 0
        await setup.commit()

        pos = Position(
            user_id=None, symbol="CLOSE.NS", entry_price=100.0, quantity=10,
            stop_loss=95.0, target=110.0, status="OPEN",
            opened_at=__import__("datetime").datetime.utcnow(),
        )
        setup.add(pos)
        await setup.commit()
        await setup.refresh(pos)
        pos_id = pos.id

    barrier = asyncio.Barrier(2)

    async def worker():
        async with AsyncSessionLocal() as session:
            p = await session.get(Position, pos_id)
            await barrier.wait()
            try:
                ok = await asyncio.wait_for(
                    _close_position_atomic(session, p, 108.5, "MANUALLY_CLOSED"),
                    timeout=10.0,
                )
                return ok
            except asyncio.TimeoutError:
                return "timeout"

    results = await asyncio.gather(worker(), worker(), return_exceptions=True)
    oks = [r for r in results if r is True]
    falses = [r for r in results if r is False]
    assert len(oks) == 1, f"expected exactly one True, got {results}"
    assert len(falses) == 1, f"expected exactly one False, got {results}"

    async with AsyncSessionLocal() as verify:
        position = (await verify.execute(
            select(Position).where(Position.id == pos_id)
        )).scalar_one()
        assert position.status != "OPEN", "position must be closed"
        assert position.exit_price == 108.5
        assert position.realized_pnl == 85.0

        portfolio = (await verify.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        assert portfolio.available_capital == 5085.0, (
            f"capital should be 5085.0, got {portfolio.available_capital}"
        )
        assert portfolio.total_realized_pnl == 85.0
        assert portfolio.total_trades == 1
        assert portfolio.winning_trades == 1


@pytest.mark.asyncio
async def test_repeated_close_is_safe():
    """Calling _close_position_atomic twice on the same position is safe.

    The second call returns False and does not double-credit capital/P&L.
    """
    from app.db.session import AsyncSessionLocal
    from app.models.portfolio import Portfolio
    from app.models.position import Position
    from app.services.paper_trading import _close_position_atomic
    from sqlalchemy import select
    import datetime

    async with AsyncSessionLocal() as setup:
        portfolio = (await setup.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        portfolio.available_capital = 4000.0
        portfolio.total_realized_pnl = 0.0
        portfolio.total_trades = 0
        portfolio.winning_trades = 0
        await setup.commit()

        pos = Position(
            user_id=None, symbol="REPEAT.NS", entry_price=100.0, quantity=10,
            stop_loss=95.0, target=110.0, status="OPEN",
            opened_at=datetime.datetime.utcnow(),
        )
        setup.add(pos)
        await setup.commit()
        await setup.refresh(pos)
        pos_id = pos.id

    async with AsyncSessionLocal() as s1:
        p = await s1.get(Position, pos_id)
        first = await _close_position_atomic(s1, p, 108.5, "MANUALLY_CLOSED")
    assert first is True

    async with AsyncSessionLocal() as s2:
        p = await s2.get(Position, pos_id)
        second = await _close_position_atomic(s2, p, 108.5, "MANUALLY_CLOSED")
    assert second is False

    async with AsyncSessionLocal() as verify:
        portfolio = (await verify.execute(
            select(Portfolio).where(Portfolio.id == 1)
        )).scalar_one()
        assert portfolio.available_capital == 5085.0
        assert portfolio.total_realized_pnl == 85.0
        assert portfolio.total_trades == 1
