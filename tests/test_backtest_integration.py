"""Integration tests for the backtest engine using cached historical candles."""
import os
import sys
import pytz
from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete, select

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

IST = pytz.timezone("Asia/Kolkata")


@pytest.mark.asyncio
async def test_backtest_runs_against_cached_candles(db_session):
    from app.models.price_cache import PriceCache
    from app.models.backtest import BacktestRun
    from app.services.backtest_engine import run_backtest
    from app.db.session import AsyncSessionLocal

    await db_session.execute(delete(PriceCache))
    await db_session.commit()

    start = IST.localize(datetime(2026, 8, 4, 9, 15))
    symbols = ["TEST.NS", "^NSEI", "NIFTYBEES.NS"]
    rows = []
    for sym in symbols:
        for i in range(50):
            ts = start + timedelta(minutes=15 * i)
            close = 100.0 + i * 0.1
            rows.append(PriceCache(
                symbol=sym,
                interval="15m",
                candle_timestamp=ts,
                open=close - 0.1,
                high=close + 0.3,
                low=close - 0.3,
                close=close,
                volume=10000,
            ))
    db_session.add_all(rows)
    await db_session.commit()

    run_id = await run_backtest(["TEST.NS"], start, start + timedelta(days=1), interval="15m", label="test")
    assert isinstance(run_id, int)

    async with AsyncSessionLocal() as session:
        run = await session.get(BacktestRun, run_id)
        assert run is not None
        assert run.status == "COMPLETE"
        assert run.total_trades is not None

    await db_session.execute(delete(PriceCache))
    await db_session.commit()
