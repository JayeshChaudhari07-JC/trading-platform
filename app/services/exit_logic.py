"""
Shared intraday exit resolution.

Both the visible paper portfolio (services/paper_trading.py) and the replay
shadow ledger (services/shadow_ledger.py) resolve exits through these SAME
functions, so the same trade is always judged identically in both places.
The rules deliberately mirror services/backtest_engine.py's _simulate_exit():

  * returns are evaluated INTRA-CANDLE from each 15m candle's high and low,
    never from the close alone — a stop that was wicked through and then
    recovered still counts as hit;
  * fills happen at the EXACT target/stop-loss level, not at the candle
    close (that's the price a resting order would have transacted at).

TIE-BREAK: when one candle's range covers BOTH the target and the stop-loss,
15-minute OHLC data cannot say which was touched first. Live trading here is
DELIBERATELY CONSERVATIVE and assumes the stop was hit first, so paper P&L
never flatters itself with an exit it might not really have got. This is the
one intentional divergence from backtest_engine._simulate_exit(), which keeps
its optimistic target-first ordering so historical results stay comparable
with previously recorded runs. Both choices are documented rather than
hidden.

This module is pure computation: no database, no network, no wall clock
except the optional `now` arguments the callers pass in.
"""
from datetime import datetime, time
import math

import pandas as pd
import pytz

from app.services.indicators import chart_result_to_df

IST = pytz.timezone("Asia/Kolkata")

# NSE cash session closes at 15:30. Signals stop at 15:15; positions are
# squared off from 15:15 through 15:29 (inclusive) so overnight gaps can't
# leak into intraday paper P&L, and a slightly late external cron trigger
# still lands inside the window rather than leaving positions open overnight.
EOD_SQUAREOFF_START = time(15, 15)
EOD_SQUAREOFF_END = time(15, 29)

# One 15m candle, timestamps normalised to naive UTC to match how
# Position.opened_at / ShadowLedgerEntry.entry_time are stored.
Candle = tuple[datetime, float, float, float]  # (timestamp, high, low, close)


def is_eod_squareoff_window(now: datetime | None = None) -> bool:
    now = now or datetime.now(IST)
    return EOD_SQUAREOFF_START <= now.time() <= EOD_SQUAREOFF_END


def detect_exit(high: float, low: float, target: float, stop_loss: float, direction: str = "BUY") -> tuple[str, float] | None:
    """Returns (outcome, fill_price) if this candle closed the trade, else None.

    Stop-loss is checked FIRST: when both levels sit inside the same 15m bar
    the live path assumes the worse outcome (worst-case execution), which is
    the conservative reading of ambiguous OHLC data. The backtester
    (backtest_engine._simulate_exit) intentionally keeps target-first."""
    direction = (direction or "BUY").upper()
    if direction == "SELL":
        if high >= stop_loss:
            return "SL_HIT", stop_loss
        if low <= target:
            return "TARGET_HIT", target
        return None
    if low <= stop_loss:
        return "SL_HIT", stop_loss
    if high >= target:
        return "TARGET_HIT", target
    return None


def candles_from_scan_result(result: dict | None) -> list[Candle]:
    """Turns one scanner payload ({"symbol", "raw", "error"}) into candles."""
    if not result:
        return []
    df = chart_result_to_df(result.get("raw"))
    if df is None or len(df) == 0:
        return []

    candles: list[Candle] = []
    for row in df.itertuples(index=False):
        high, low, close = row.high, row.low, row.close
        if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in (high, low, close)):
            continue
        ts = row.timestamp
        if isinstance(ts, pd.Timestamp) and ts.tzinfo is not None:
            ts = ts.tz_convert("UTC").tz_localize(None)
        elif isinstance(ts, datetime) and ts.tzinfo is not None:
            ts = ts.astimezone(pytz.UTC).replace(tzinfo=None)
        candles.append((ts, float(high), float(low), float(close)))
    return candles


def build_price_map(batch_15m: dict | None) -> dict[str, list[Candle]]:
    """symbol -> candles for every symbol in a scan batch that returned data."""
    prices: dict[str, list[Candle]] = {}
    for symbol, result in (batch_15m or {}).items():
        if not isinstance(result, dict) or result.get("error"):
            continue
        candles = candles_from_scan_result(result)
        if candles:
            prices[symbol] = candles
    return prices


def resolve_exit(candles: list[Candle], opened_at: datetime | None,
                 target: float, stop_loss: float, direction: str = "BUY") -> tuple[str, float, datetime] | None:
    """First intra-candle target/stop hit strictly AFTER the position opened.

    Candles at or before `opened_at` are skipped: the signal's entry price is
    the last close at open time, so that candle's own range predates the
    position and must not close it. Scanning every later candle (rather than
    just the newest) also means a scan cycle that missed a tick can't hide an
    exit that has already happened."""
    for ts, high, low, _close in candles:
        if opened_at is not None and ts <= opened_at:
            continue
        hit = detect_exit(high, low, target, stop_loss, direction)
        if hit:
            return hit[0], hit[1], ts
    return None


def last_close(candles: list[Candle]) -> tuple[float, datetime] | None:
    """(close, timestamp) of the newest candle — the market price used for
    the end-of-day square-off."""
    if not candles:
        return None
    _ts, _high, _low, close = candles[-1]
    return close, candles[-1][0]
