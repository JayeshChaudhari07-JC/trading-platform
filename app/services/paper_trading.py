"""Paper trading against per-account portfolios.

Every mutation is scoped to an owner. ``user_id=None`` only ever refers to the
pre-multi-user legacy portfolio (id=1) and its legacy positions; it is never
used to serve a newly registered account.
"""
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, text, func
from datetime import datetime, timezone
import pytz

from app.models.position import Position
from app.models.portfolio import Portfolio
from app.models.signal import SignalHistory
from app.config import settings
from app.services.exit_logic import (
    build_price_map,
    is_eod_squareoff_window,
    last_close,
    resolve_exit,
)
from app.services.data_fetcher import fetch_all
from app.services.indicators import chart_result_to_df
from app.services.market_data import _sanitize_provider_error

IST = pytz.timezone("Asia/Kolkata")

PORTFOLIO_ID = 1  # legacy pre-multi-user row; never assigned to a new account


async def get_or_create_portfolio(db: AsyncSession, user_id: int | None = None, for_update: bool = False) -> Portfolio:
    """Return the portfolio owned by ``user_id``.

    ``user_id=None`` selects the preserved legacy row (id=1). A user's own
    portfolio is created lazily if registration did not already create one.

    When ``for_update`` is True the selected row is locked (``SELECT ... FOR
    UPDATE``) so concurrent callers serialize on the portfolio row instead of
    racing on capital reservation / duplicate positions.
    """
    stmt = select(Portfolio)
    if user_id is None:
        stmt = stmt.where(Portfolio.id == PORTFOLIO_ID)
    else:
        stmt = stmt.where(Portfolio.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    result = await db.execute(stmt)
    portfolio = result.scalar_one_or_none()
    if portfolio is None:
        bind = getattr(db, "bind", None)
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "") or ""
        is_pg = "postgres" in dialect_name

        if user_id is None:
            # Legacy singleton row is always id=1.
            new_id = PORTFOLIO_ID
        elif is_pg:
            # PostgreSQL-native, race-free id allocation via the serial
            # sequence. nextval() is atomic: concurrent transactions never
            # receive the same value.
            # Ensure the legacy row (id=1) exists so the sequence is past 1.
            # Capture rowcount: only the transaction that actually inserts the
            # legacy row advances the sequence; an already-existing legacy row
            # means the sequence was advanced when it was created.
            try:
                res = await db.execute(
                    text(
                        "INSERT INTO portfolio (id, user_id, virtual_capital, "
                        "available_capital, total_realized_pnl, total_trades, "
                        "winning_trades, updated_at) "
                        "VALUES (1, NULL, :cap, :cap, 0, 0, 0, now()) "
                        "ON CONFLICT (id) DO NOTHING"
                    ),
                    {"cap": settings.DEFAULT_VIRTUAL_CAPITAL},
                )
                if (getattr(res, "rowcount", 0) or 0) == 1:
                    seq = await db.scalar(text("SELECT pg_get_serial_sequence('portfolio', 'id')"))
                    await db.execute(text("SELECT setval(:seq, 1)"), {"seq": seq})
            except Exception:
                pass
            seq = await db.scalar(text("SELECT pg_get_serial_sequence('portfolio', 'id')"))
            new_id = await db.scalar(text(f"SELECT nextval('{seq}')"))
        else:
            # SQLite serialises writes, so MAX(id)+1 is safe here.
            max_id = await db.scalar(select(func.max(Portfolio.id)))
            new_id = max((max_id or 0) + 1, PORTFOLIO_ID + 1)

        portfolio = Portfolio(
            id=new_id,
            user_id=user_id,
            virtual_capital=settings.DEFAULT_VIRTUAL_CAPITAL,
            available_capital=settings.DEFAULT_VIRTUAL_CAPITAL,
        )
        db.add(portfolio)
        # Legacy row inserted explicitly (id=1): PostgreSQL does not advance
        # the underlying sequence, so advance it now (idempotent on PG).
        if user_id is None:
            try:
                if is_pg:
                    await db.execute(
                        text("SELECT setval(pg_get_serial_sequence('portfolio', 'id'), :v)"),
                        {"v": new_id},
                    )
            except Exception:
                pass
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            result = await db.execute(stmt)
            existing = result.scalar_one_or_none()
            if existing is not None:
                return existing
            raise
        await db.refresh(portfolio)
    return portfolio


def calculate_quantity(available_capital: float, entry_price: float) -> int:
    if entry_price <= 0:
        return 0
    return int(available_capital // entry_price)


# NOTE: Direction is inferred in the database layer from stop_loss relative to
# entry_price (stop above entry => SELL). This avoids a schema migration but
# assumes persisted levels are valid; an explicit direction column would be
# safer and can be added later with a compatible migration.
def validate_trade_levels(direction: str, entry_price: float, stop_loss: float, target: float) -> bool:
    direction = (direction or "").upper()
    if direction not in ("BUY", "SELL"):
        return False
    if entry_price <= 0 or stop_loss <= 0 or target <= 0:
        return False
    if direction == "BUY":
        if not (stop_loss < entry_price < target):
            return False
    else:
        if not (target < entry_price < stop_loss):
            return False
    risk_per_share = abs(entry_price - stop_loss)
    reward_per_share = abs(target - entry_price)
    if risk_per_share <= 0:
        return False
    if (reward_per_share / risk_per_share) < settings.MIN_RISK_REWARD:
        return False
    return True


def risk_based_quantity(available_capital: float, entry_price: float, stop_loss: float) -> int:
    if entry_price <= 0 or available_capital <= 0:
        return 0
    risk_per_share = abs(entry_price - stop_loss)
    if risk_per_share <= 0:
        return 0
    max_risk_money = available_capital * settings.RISK_PER_TRADE_PCT
    qty_risk = int(max_risk_money // risk_per_share)
    qty_alloc = int((available_capital * settings.MAX_POSITION_PCT_OF_CAPITAL) // entry_price)
    return max(0, min(qty_risk, qty_alloc))


async def fetch_latest_quote(symbol: str):
    """Return (price, fetched_at_naive_utc, error)."""
    try:
        fetched = await fetch_all([symbol], interval="15m", rng="1d")
    except Exception as exc:  # noqa: BLE001
        return None, None, _sanitize_provider_error(symbol, str(exc))
    if not fetched:
        return None, None, "No market data returned"
    item = fetched[0]
    if item.get("error"):
        return None, None, _sanitize_provider_error(symbol, str(item["error"]))
    df = chart_result_to_df(item.get("raw"))
    if df is None or len(df) == 0:
        return None, None, "No usable price candles"
    last = df.iloc[-1]
    try:
        price = float(last["close"])
    except (TypeError, ValueError):
        return None, None, "Invalid market price"
    if not (price > 0):
        return None, None, "Invalid market price"
    fetched_at = last["timestamp"]
    try:
        import pandas as pd
    except Exception:  # noqa: BLE001
        pd = None
    if pd is not None and isinstance(fetched_at, pd.Timestamp):
        fetched_at = fetched_at.to_pydatetime()
    if getattr(fetched_at, "tzinfo", None) is not None:
        fetched_at = fetched_at.astimezone(timezone.utc).replace(tzinfo=None)
    return price, fetched_at, None


async def validate_entry_quote(symbol: str, entry_price: float):
    price, fetched_at, error = await fetch_latest_quote(symbol)
    if error or price is None:
        return False, error or "Quote unavailable"
    now = datetime.utcnow()
    age = (now - fetched_at).total_seconds() if fetched_at is not None else None
    if age is not None and age > settings.MAX_QUOTE_AGE_SECONDS:
        return False, f"Quote is stale ({int(age)}s old)"
    if price <= 0:
        return False, "Invalid market price"
    deviation = abs(entry_price - price) / price
    if deviation > settings.MAX_ENTRY_PRICE_DEVIATION_PCT:
        return False, f"Entry price deviates {deviation:.2%} from latest quote"
    return True, None


async def resolve_market_exit_price(symbol: str) -> dict:
    """Resolve a server-side market price for closing a paper position.

    Returns a dict with keys ``price``, ``fetched_at``, ``source`` and
    ``error``. ``price`` is None when no usable price could be obtained or
    the latest available quote is too stale/invalid.
    """
    from datetime import timezone
    import math

    try:
        fetched = await fetch_all([symbol], interval="15m", rng="1d")
    except Exception as exc:  # noqa: BLE001
        return {"price": None, "fetched_at": None, "source": None, "error": _sanitize_provider_error(symbol, str(exc))}

    if not fetched:
        return {"price": None, "fetched_at": None, "source": None, "error": "No market data returned"}

    item = fetched[0]
    if item.get("error"):
        return {"price": None, "fetched_at": None, "source": None, "error": _sanitize_provider_error(symbol, str(item["error"]))}

    df = chart_result_to_df(item.get("raw"))
    if df is None or len(df) == 0:
        return {"price": None, "fetched_at": None, "source": None, "error": "No usable price candles"}

    last = df.iloc[-1]
    try:
        price = float(last["close"])
    except (TypeError, ValueError):
        return {"price": None, "fetched_at": None, "source": None, "error": "Invalid market price"}
    if not math.isfinite(price) or price <= 0:
        return {"price": None, "fetched_at": None, "source": None, "error": "Invalid market price"}

    fetched_at = last["timestamp"]
    try:
        import pandas as pd
    except Exception:  # noqa: BLE001
        pd = None
    if pd is not None and isinstance(fetched_at, pd.Timestamp):
        fetched_at = fetched_at.to_pydatetime()
    if getattr(fetched_at, "tzinfo", None) is not None:
        fetched_at = fetched_at.astimezone(timezone.utc).replace(tzinfo=None)

    now = datetime.utcnow()
    age_seconds = (now - fetched_at).total_seconds() if fetched_at is not None else None
    if age_seconds is not None and age_seconds > settings.MAX_MARKET_PRICE_AGE_SECONDS:
        return {
            "price": None,
            "fetched_at": fetched_at,
            "source": None,
            "error": f"Market price is stale ({int(age_seconds)}s old)",
        }

    slippage_bps = settings.EXIT_SLIPPAGE_BPS
    execution_price = price
    source = "MARKET_PRICE"
    if slippage_bps and slippage_bps > 0:
        execution_price = round(price * (1 - (slippage_bps / 10000.0)), 2)
        source = "MARKET_PRICE_WITH_SLIPPAGE"

    return {
        "price": execution_price,
        "fetched_at": fetched_at,
        "source": source,
        "error": None,
        "slippage_bps": slippage_bps if slippage_bps and slippage_bps > 0 else None,
        "raw_price": price,
    }


async def open_candidate_position(db: AsyncSession, candidate: dict, user_id: int) -> Position | None:
    """
    For DEVELOPING-tier cards, which aren't auto-persisted by the scanner
    (see services/scanner.py). Persists the candidate as a SignalHistory
    row at the moment someone chooses to act on it — so there's still a
    real audit trail, just created lazily instead of eagerly — then opens
    a position against it exactly like open_position() does.
    """
    from app.models.signal import SignalHistory

    record = SignalHistory(
        symbol=candidate["symbol"],
        asset_type=candidate["asset_type"],
        signal_type=candidate.get("signal_type", "BUY"),
        entry_price=candidate["entry_price"],
        stop_loss=candidate["stop_loss"],
        target=candidate["target"],
        atr_value=candidate["atr_value"],
        rsi_value=candidate.get("rsi_value"),
        vwap_value=candidate.get("vwap_value"),
        volume_ratio=candidate.get("volume_ratio"),
        rules_passed=candidate.get("rules_passed", []),
        sector_proxy=candidate.get("sector_proxy"),
        market_regime=candidate["market_regime"],
        strength_score=candidate.get("strength_score"),
        tier=candidate.get("tier", "DEVELOPING"),
    )
    db.add(record)
    await db.flush()  # assigns record.id without a full commit yet

    try:
        position = await open_position(db, record, user_id, commit=False)
    except HTTPException:
        await db.rollback()
        raise
    if position is None:
        await db.rollback()
        return None
    await db.commit()
    await db.refresh(position)
    await db.refresh(record)
    return position


async def open_position(
    db: AsyncSession,
    signal: SignalHistory,
    user_id: int,
    commit: bool = True,
) -> Position | None:
    direction = (signal.signal_type or "BUY").upper()
    if not validate_trade_levels(direction, signal.entry_price, signal.stop_loss, signal.target):
        return None

    portfolio = await get_or_create_portfolio(db, user_id, for_update=True)
    qty = risk_based_quantity(portfolio.available_capital, signal.entry_price, signal.stop_loss)
    if qty <= 0:
        return None

    cost = qty * signal.entry_price

    existing = await db.execute(
        select(Position)
        .where(
            Position.user_id == user_id,
            Position.symbol == signal.symbol,
            Position.status == "OPEN",
        )
        .with_for_update()
    )
    if existing.scalar_one_or_none() is not None:
        await db.rollback()
        raise HTTPException(status_code=409, detail="An OPEN position already exists for this symbol")

    result = await db.execute(
        update(Portfolio)
        .where(Portfolio.id == portfolio.id, Portfolio.available_capital >= cost)
        .values(available_capital=Portfolio.available_capital - cost)
    )
    if result.rowcount == 0:
        if commit:
            await db.commit()
        else:
            await db.flush()
        return None

    position = Position(
        user_id=user_id,
        signal_id=signal.id,
        symbol=signal.symbol,
        entry_price=signal.entry_price,
        quantity=qty,
        stop_loss=signal.stop_loss,
        target=signal.target,
        status="OPEN",
    )
    db.add(position)
    try:
        if commit:
            await db.commit()
        else:
            await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="An OPEN position already exists for this symbol")
    await db.refresh(position)
    return position


async def close_position(
    db: AsyncSession,
    position: Position,
    exit_price: float,
    outcome: str,
    price_source: str | None = None,
    price_fetched_at: datetime | None = None,
    slippage_bps: float | None = None,
) -> Position:
    is_sell = position.stop_loss > position.entry_price
    pnl = round(((position.entry_price - exit_price) if is_sell else (exit_price - position.entry_price)) * position.quantity, 2)
    position.exit_price = exit_price
    position.realized_pnl = pnl
    position.status = outcome
    position.closed_at = datetime.utcnow()
    position.exit_price_source = price_source
    position.exit_price_fetched_at = price_fetched_at
    position.exit_slippage_bps = slippage_bps

    portfolio = await get_or_create_portfolio(db, position.user_id)
    portfolio.available_capital += (position.quantity * exit_price)
    portfolio.total_realized_pnl += pnl
    portfolio.total_trades += 1
    if pnl > 0:
        portfolio.winning_trades += 1

    await db.commit()
    await db.refresh(position)
    return position


async def _close_position_atomic(db: AsyncSession, position: Position,
                                 exit_price: float, outcome: str,
                                 price_source: str | None = None,
                                 price_fetched_at: datetime | None = None,
                                 slippage_bps: float | None = None) -> bool:
    """Closes one position exactly once, however many scans race to do it.

    The guard is a single conditional UPDATE — `WHERE id = ? AND status =
    'OPEN'`. Under Postgres READ COMMITTED, a second concurrent transaction
    that blocked on this row re-evaluates the predicate against the committed
    version, matches nothing, and gets rowcount 0, so it returns False
    *without* crediting capital again. The portfolio is incremented in the
    same transaction with SQL-side arithmetic (`available_capital = 
    available_capital + ?`) rather than an in-Python read-modify-write, so two
    exits closed by different scans can't lose each other's credit either.
    """
    is_sell = position.stop_loss > position.entry_price
    pnl = round(((position.entry_price - exit_price) if is_sell else (exit_price - position.entry_price)) * position.quantity, 2)
    proceeds = position.quantity * exit_price
    closed_at = datetime.utcnow()

    result = await db.execute(
        update(Position)
        .where(Position.id == position.id, Position.status == "OPEN")
        .values(
            exit_price=exit_price,
            realized_pnl=pnl,
            status=outcome,
            closed_at=closed_at,
            exit_price_source=price_source,
            exit_price_fetched_at=price_fetched_at,
            exit_slippage_bps=slippage_bps,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        return False  # another scan already closed this position

    if position.user_id is None:
        owner_clause = Portfolio.id == PORTFOLIO_ID
    else:
        owner_clause = Portfolio.user_id == position.user_id
    await db.execute(
        update(Portfolio)
        .where(owner_clause)
        .values(
            available_capital=Portfolio.available_capital + proceeds,
            total_realized_pnl=Portfolio.total_realized_pnl + pnl,
            total_trades=Portfolio.total_trades + 1,
            winning_trades=Portfolio.winning_trades + (1 if pnl > 0 else 0),
            updated_at=closed_at,
        )
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return True


async def resolve_open_positions(db: AsyncSession, batch_15m: dict,
                                 now: datetime | None = None) -> list[dict]:
    """Called on each scan cycle with that cycle's freshly-fetched 15m data.

    Drives off the OPEN positions in the database (not off the watchlist or
    the signals from this scan), so a position can never be forgotten just
    because its symbol stopped appearing in a scan result. For each one:

      * target/stop-loss are checked intra-candle against high/low and
        filled at the exact level (see services/exit_logic.py — same rules
        as the backtester's _simulate_exit, except that live ties go to the
        stop-loss, the conservative assumption);
      * in the 15:15-15:29 IST band, anything still open is squared off at
        the latest candle's close, so no overnight gap can distort paper P&L.

    Must only be called inside market hours on fresh prices — scanner.py's
    is_market_open() guard is what enforces that.
    """
    now = now or datetime.now(IST)

    result = await db.execute(select(Position).where(Position.status == "OPEN"))
    open_positions = result.scalars().all()
    if not open_positions:
        return []

    # Only parse candles for symbols that actually have an open position —
    # the scan batch holds ~140 symbols and this runs on every cycle.
    wanted = {p.symbol for p in open_positions}
    prices = build_price_map({s: batch_15m[s] for s in wanted if s in batch_15m})
    if not prices:
        return []

    eod = is_eod_squareoff_window(now)
    closed: list[dict] = []

    for position in open_positions:
        candles = prices.get(position.symbol)
        if not candles:
            continue  # no fresh data for this symbol this cycle — try next scan

        is_sell = position.stop_loss > position.entry_price
        direction = "SELL" if is_sell else "BUY"
        hit = resolve_exit(candles, position.opened_at, position.target, position.stop_loss, direction)
        if hit:
            outcome, exit_price, exit_ts = hit
            price_source = "AUTO_EXIT"
        elif eod:
            tail = last_close(candles)
            if tail is None:
                continue
            exit_price = tail[0]
            outcome = "EOD_EXIT"
            exit_ts = tail[1]
            price_source = "EOD_SQUAREOFF"
        else:
            continue

        if not await _close_position_atomic(
            db, position, exit_price, outcome,
            price_source=price_source, price_fetched_at=exit_ts,
        ):
            continue  # already closed by a concurrent scan

        closed.append({
            "id": position.id,
            "symbol": position.symbol,
            "quantity": position.quantity,
            "exit_price": exit_price,
            "outcome": outcome,
            "realized_pnl": round(((position.entry_price - exit_price) if is_sell else (exit_price - position.entry_price)) * position.quantity, 2),
        })

    return closed
