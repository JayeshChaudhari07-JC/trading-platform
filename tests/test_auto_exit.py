"""
Tests for automatic intraday exit resolution.

Covers the behaviour wired into scanner.run_full_scan():

  * target hit -> filled at the exact target, capital restored
  * stop-loss wicked through intra-candle (close back above it) -> filled at
    the exact stop, not the close
  * one candle covering BOTH target and stop -> stop-loss wins (live is
    deliberately conservative; the backtester keeps target-first)
  * 15:15-15:29 IST square-off -> opened trades closed at the latest close,
    including a slightly late cron trigger
  * re-running the same scan is a no-op (no double close, no double credit)
  * candles before the position opened cannot close it
  * the market-hours guard skips out-of-hours scans without fetching
  * shadow-ledger writer + exit resolution use the same rules

These are REAL tests against the shipped services and a migrated SQLite DB
(tests/conftest.py), not conceptual simulations.
"""
import os
import sys
from datetime import datetime, timedelta

import pytest
import pytz
from sqlalchemy import delete, select, update

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

IST = pytz.timezone("Asia/Kolkata")

SYMBOL = "TEST.NS"
ENTRY = 100.0
QTY = 100
COST = ENTRY * QTY          # 10,000
START_CAPITAL = 500_000.0


def _ist(day: int, hour: int, minute: int) -> datetime:
    return IST.localize(datetime(2026, 8, 4, hour, minute))


def _utc_naive(dt: datetime) -> datetime:
    return dt.astimezone(pytz.UTC).replace(tzinfo=None)


OPENED_AT = _utc_naive(_ist(4, 10, 0))   # 10:00 IST, before every test candle


def _scan_result(specs: list[tuple[datetime, float, float, float]], symbol: str = SYMBOL) -> dict:
    """specs: [(ist_timestamp, high, low, close)] -> scanner payload shape."""
    return {
        "symbol": symbol,
        "error": None,
        "raw": {
            "timestamp": [int(ts.timestamp()) for ts, *_ in specs],
            "indicators": {"quote": [{
                "open": [close for *_, close in specs],
                "high": [high for _, high, _, _ in specs],
                "low": [low for _, _, low, _ in specs],
                "close": [close for *_, close in specs],
                "volume": [100_000.0] * len(specs),
            }]},
        },
    }


async def _reset(db):
    from app.models.position import Position
    from app.models.portfolio import Portfolio
    from app.models.shadow_ledger import ShadowLedgerEntry
    from app.services.paper_trading import get_or_create_portfolio

    await db.execute(delete(Position))
    await db.execute(delete(ShadowLedgerEntry))
    await get_or_create_portfolio(db)
    await db.execute(
        update(Portfolio).where(Portfolio.id == 1).values(
            available_capital=START_CAPITAL,
            total_realized_pnl=0.0,
            total_trades=0,
            winning_trades=0,
        )
    )
    await db.commit()


async def _seed_position(db, symbol: str = SYMBOL, entry: float = ENTRY, qty: int = QTY,
                         stop_loss: float = 95.0, target: float = 110.0,
                         opened_at: datetime = OPENED_AT):
    from app.models.position import Position
    from app.models.portfolio import Portfolio

    position = Position(
        symbol=symbol, entry_price=entry, quantity=qty,
        stop_loss=stop_loss, target=target, status="OPEN", opened_at=opened_at,
    )
    db.add(position)
    await db.execute(
        update(Portfolio).where(Portfolio.id == 1).values(
            available_capital=Portfolio.available_capital - (entry * qty),
        )
    )
    await db.commit()
    await db.refresh(position)
    return position


async def _portfolio(db):
    from app.models.portfolio import Portfolio
    result = await db.execute(select(Portfolio).where(Portfolio.id == 1))
    return result.scalar_one()


async def _positions(db):
    from app.models.position import Position
    db.expire_all()
    result = await db.execute(select(Position).order_by(Position.id))
    return result.scalars().all()


# ============================================================================
# Intra-candle target / stop-loss fills
# ============================================================================

async def test_target_hit_fills_at_exact_target(db_session):
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 10, 15), 105.0, 99.0, 104.0),
        (_ist(4, 10, 30), 111.4, 104.0, 109.0),   # high pierces 110 target
    ])}

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 10, 45))

    assert len(closed) == 1
    assert closed[0]["outcome"] == "TARGET_HIT"
    assert closed[0]["exit_price"] == 110.0, "must fill at the target, not the candle close"
    assert closed[0]["realized_pnl"] == 1000.0

    (position,) = await _positions(db_session)
    assert position.status == "TARGET_HIT"
    assert position.exit_price == 110.0
    assert position.realized_pnl == 1000.0
    assert position.closed_at is not None

    portfolio = await _portfolio(db_session)
    assert portfolio.available_capital == START_CAPITAL - COST + (110.0 * QTY)  # 501,000
    assert portfolio.total_realized_pnl == 1000.0
    assert portfolio.total_trades == 1
    assert portfolio.winning_trades == 1


async def test_stop_loss_wick_fills_at_exact_stop(db_session):
    """A candle that wicks through the stop and closes back above it still
    stops out — the close alone would have hidden this exit entirely."""
    from app.services.paper_trading import resolve_open_positions

    db = db_session
    await _reset(db)
    await _seed_position(db)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 10, 15), 101.0, 94.6, 99.0),   # low 94.6 < 95 stop, close 99
    ])}

    closed = await resolve_open_positions(db, batch, now=_ist(4, 10, 30))

    assert len(closed) == 1
    assert closed[0]["outcome"] == "SL_HIT"
    assert closed[0]["exit_price"] == 95.0
    assert closed[0]["realized_pnl"] == -500.0

    portfolio = await _portfolio(db)
    assert portfolio.available_capital == START_CAPITAL - COST + (95.0 * QTY)  # 499,500
    assert portfolio.total_realized_pnl == -500.0
    assert portfolio.total_trades == 1
    assert portfolio.winning_trades == 0


async def test_late_trigger_squares_off_at_1525(db_session):
    """A cron trigger that lands late inside the widened band (e.g. 15:25)
    must still close intraday positions at the latest close."""
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 15, 0), 104.0, 99.0, 103.0),
        (_ist(4, 15, 15), 106.5, 101.0, 104.5),
    ])}

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 15, 25))

    assert len(closed) == 1
    assert closed[0]["outcome"] == "EOD_EXIT"
    assert closed[0]["exit_price"] == 104.5

    (position,) = await _positions(db_session)
    assert position.status == "EOD_EXIT"


async def test_same_bar_ambiguity_takes_conservative_stop(db_session):
    """Both levels inside one candle: 15m OHLC cannot order them, so the
    live path assumes the worse outcome (stop-loss) rather than the
    backtester's optimistic target-first tie-break."""
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 10, 15), 112.0, 93.0, 105.0),   # covers both 110 and 95
    ])}

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 10, 30))

    assert len(closed) == 1
    assert closed[0]["outcome"] == "SL_HIT"
    assert closed[0]["exit_price"] == 95.0
    assert closed[0]["realized_pnl"] == -500.0

    portfolio = await _portfolio(db_session)
    assert portfolio.available_capital == START_CAPITAL - COST + (95.0 * QTY)
    assert portfolio.total_realized_pnl == -500.0
    assert portfolio.winning_trades == 0


async def test_detect_exit_prefers_stop_but_backtester_still_prefers_target():
    """Pins the deliberate split: live is conservative, the backtester is
    left optimistically target-first and must not drift with it."""
    from app.services.exit_logic import detect_exit

    assert detect_exit(112.0, 93.0, 110.0, 95.0) == ("SL_HIT", 95.0)
    # Unambiguous bars are unaffected by the tie-break.
    assert detect_exit(111.0, 99.0, 110.0, 95.0) == ("TARGET_HIT", 110.0)
    assert detect_exit(104.0, 96.0, 110.0, 95.0) is None

    import inspect
    from app.services import backtest_engine
    source = inspect.getsource(backtest_engine._simulate_exit)
    assert source.index("c.high >= target") < source.index("c.low <= stop_loss"), \
        "backtester must keep its optimistic target-first ordering"


async def test_eod_window_band_is_1515_to_1529():
    from app.services.exit_logic import is_eod_squareoff_window

    assert not is_eod_squareoff_window(_ist(4, 15, 14))
    assert is_eod_squareoff_window(_ist(4, 15, 15))
    assert is_eod_squareoff_window(_ist(4, 15, 22))
    assert is_eod_squareoff_window(_ist(4, 15, 29))
    assert not is_eod_squareoff_window(_ist(4, 15, 30))


async def test_candle_before_open_cannot_close_position(db_session):
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session, opened_at=_utc_naive(_ist(4, 10, 30)))

    batch = {SYMBOL: _scan_result([
        (_ist(4, 10, 15), 120.0, 90.0, 100.0),   # before the open — must be ignored
        (_ist(4, 10, 30), 103.0, 99.0, 102.0),   # in range, no hit
    ])}

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 10, 45))

    assert closed == []
    (position,) = await _positions(db_session)
    assert position.status == "OPEN"


# ============================================================================
# End-of-day square-off
# ============================================================================

async def test_eod_squareoff_closes_at_latest_close(db_session):
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 10, 15), 104.0, 99.0, 103.0),
        (_ist(4, 15, 15), 106.5, 101.0, 104.5),   # neither target nor stop
    ])}

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 15, 16))

    assert len(closed) == 1
    assert closed[0]["outcome"] == "EOD_EXIT"
    assert closed[0]["exit_price"] == 104.5

    portfolio = await _portfolio(db_session)
    assert portfolio.available_capital == START_CAPITAL - COST + (104.5 * QTY)  # 500,450
    assert portfolio.total_realized_pnl == 450.0

    (position,) = await _positions(db_session)
    assert position.status == "EOD_EXIT"


async def test_outside_eod_window_does_not_force_close(db_session):
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 15, 0), 106.5, 101.0, 104.5),
    ])}

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 15, 5))

    assert closed == []
    (position,) = await _positions(db_session)
    assert position.status == "OPEN"


# ============================================================================
# Idempotency & capital safety
# ============================================================================

async def test_duplicate_scan_does_not_double_close_or_double_credit(db_session):
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session)

    batch = {SYMBOL: _scan_result([
        (_ist(4, 10, 15), 111.0, 99.0, 109.0),
    ])}

    first = await resolve_open_positions(db_session, batch, now=_ist(4, 10, 30))
    second = await resolve_open_positions(db_session, batch, now=_ist(4, 10, 30))

    assert len(first) == 1
    assert second == [], "a repeated scan must not close the position again"

    portfolio = await _portfolio(db_session)
    assert portfolio.available_capital == START_CAPITAL - COST + (110.0 * QTY)
    assert portfolio.total_trades == 1
    assert portfolio.winning_trades == 1
    assert portfolio.total_realized_pnl == 1000.0

    positions = await _positions(db_session)
    assert len(positions) == 1
    assert positions[0].status == "TARGET_HIT"


async def test_multiple_positions_all_close_and_capital_adds_up(db_session):
    """Two exits in one pass must both be credited — this is what the
    SQL-side portfolio increment protects (a Python read-modify-write would
    drop one of them)."""
    from app.services.paper_trading import resolve_open_positions

    await _reset(db_session)
    await _seed_position(db_session, symbol="AAA.NS")
    await _seed_position(db_session, symbol="BBB.NS", target=120.0, stop_loss=90.0)

    batch = {
        "AAA.NS": _scan_result([(_ist(4, 10, 15), 111.0, 99.0, 109.0)], symbol="AAA.NS"),
        "BBB.NS": _scan_result([(_ist(4, 10, 15), 100.0, 89.0, 95.0)], symbol="BBB.NS"),
    }

    closed = await resolve_open_positions(db_session, batch, now=_ist(4, 10, 30))
    assert {c["symbol"]: c["outcome"] for c in closed} == {"AAA.NS": "TARGET_HIT", "BBB.NS": "SL_HIT"}

    portfolio = await _portfolio(db_session)
    # 500,000 - 20,000 (two lots) + 11,000 (AAA @110) + 9,000 (BBB @90)
    assert portfolio.available_capital == 500_000.0
    assert portfolio.total_realized_pnl == 1000.0 - 1000.0
    assert portfolio.total_trades == 2
    assert portfolio.winning_trades == 1


# ============================================================================
# Market-hours guard
# ============================================================================

async def test_scan_skips_fetch_when_market_closed(db_session, monkeypatch):
    from app.services import scanner

    async def _boom(*args, **kwargs):
        raise AssertionError("fetch_full_scan_data must not run outside market hours")

    monkeypatch.setattr(scanner, "is_market_open", lambda now=None: False)
    monkeypatch.setattr(scanner, "fetch_full_scan_data", _boom)
    monkeypatch.setattr(scanner, "_latest_scan_cache", {
        "scan_timestamp": None, "market_regime": "UNKNOWN",
        "total_scanned": 0, "signals": [], "developing_signals": [],
    })

    result = await scanner.run_full_scan()

    assert result["market_closed"] is True
    assert result["signals"] == []
    assert result["scan_timestamp"] is not None   # response model needs a timestamp


# ============================================================================
# Shadow ledger writer — same exit rules, no capital effect
# ============================================================================

async def test_shadow_ledger_logs_each_signal_once(db_session):
    from app.models.shadow_ledger import ShadowLedgerEntry
    from app.services.shadow_ledger import log_shadow_signals

    await _reset(db_session)

    signal = {
        "symbol": "AAA.NS", "asset_type": "STOCK", "tier": "INSTITUTIONAL",
        "entry_price": 100.0, "stop_loss": 95.0, "target": 110.0,
        "strength_score": 87.4, "rules_passed": ["atr_breakout", "volume_spike"],
        "market_regime": "BULLISH", "trend_score": 28.0, "volume_score": 18.0,
        "momentum_score": 19.0, "vwap_score": 14.0, "market_score": 13.0,
        "id": None,
    }

    created = await log_shadow_signals(db_session, [signal])
    again = await log_shadow_signals(db_session, [signal])

    assert len(created) == 1
    assert again == [], "an already-tracked symbol must not be logged twice while OPEN"

    rows = (await db_session.execute(select(ShadowLedgerEntry))).scalars().all()
    assert len(rows) == 1
    assert rows[0].confidence_score == 87
    assert rows[0].target_1 == 110.0
    assert rows[0].status == "OPEN"

    # The ledger is independent of the paper portfolio.
    portfolio = await _portfolio(db_session)
    assert portfolio.available_capital == START_CAPITAL
    assert portfolio.total_trades == 0


async def test_shadow_ledger_entry_closed_by_shared_exit_logic(db_session):
    from app.models.shadow_ledger import ShadowLedgerEntry
    from app.services.shadow_ledger import log_shadow_signals, resolve_shadow_entries

    await _reset(db_session)
    await log_shadow_signals(db_session, [{
        "symbol": SYMBOL, "asset_type": "STOCK", "tier": "DEVELOPING",
        "entry_price": ENTRY, "stop_loss": 95.0, "target": 110.0,
        "strength_score": 66, "rules_passed": [], "market_regime": "BULLISH",
    }])
    entry = (await db_session.execute(select(ShadowLedgerEntry))).scalar_one()

    # Entry times are real "now" (naive UTC); place candles after it at the
    # same instants the scanner would get back from Yahoo.
    entry_time = entry.entry_time
    later = pytz.UTC.localize(entry_time + timedelta(minutes=30)).astimezone(IST)
    batch = {SYMBOL: _scan_result([
        (later, 106.0, 99.0, 104.0),
        (later + timedelta(minutes=15), 111.0, 105.0, 110.0),
    ])}

    first = await resolve_shadow_entries(db_session, batch, now=_ist(4, 11, 0))
    second = await resolve_shadow_entries(db_session, batch, now=_ist(4, 11, 0))

    assert len(first) == 1
    assert first[0]["exit_reason"] == "TARGET_HIT"
    assert first[0]["exit_price"] == 110.0
    assert first[0]["pnl"] == 10.0
    assert first[0]["pnl_pct"] == 10.0
    assert second == []

    db_session.expire_all()
    row = (await db_session.execute(select(ShadowLedgerEntry))).scalar_one()
    assert row.status == "CLOSED"
    assert row.exit_reason == "TARGET_HIT"
    assert row.exit_price == 110.0
    # entry_time carries microseconds; the candle grid does not.
    assert 44 <= row.holding_time_minutes <= 45
