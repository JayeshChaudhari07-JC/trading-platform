"""
Writer for the Replay Shadow Ledger (app/models/shadow_ledger.py).

Every qualifying signal from a scan — INSTITUTIONAL (6/6) and DEVELOPING
(4-5/6) alike — gets one row here, independent of whether anyone ever opens
a paper position on it. Rows are then resolved to CLOSED by the same
intra-candle logic the visible portfolio uses (services/exit_logic.py), so
the "gold dataset" and the paper-trading record can never disagree about
what a trade did.

Deliberately invisible: nothing here touches Position or Portfolio, so the
ledger never spends virtual capital or changes anything on the dashboard.

Safety properties (this runs against the live production database):

  * No schema change. Every column written already exists (migrations 0004
    and 0007), so deploying this adds rows only — it never alters tables or
    touches existing paper-trading history.
  * Idempotent exits. An entry is closed with a conditional
    UPDATE ... WHERE status = 'OPEN', so overlapping cron triggers or a
    Render restart mid-scan cannot re-close a row or double-count its pnl.
  * No duplicate OPEN rows for a symbol: a fresh note on a symbol that is
    still being tracked is skipped rather than stacking a second open entry.
"""
from datetime import datetime

import pytz
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.shadow_ledger import ShadowLedgerEntry
from app.services.exit_logic import (
    build_price_map,
    is_eod_squareoff_window,
    last_close,
    resolve_exit,
)

IST = pytz.timezone("Asia/Kolkata")


async def log_shadow_signals(db: AsyncSession, signals: list[dict],
                             now: datetime | None = None) -> list[dict]:
    """Records one OPEN shadow entry per qualifying signal.

    `signals` are scanner payloads (qualified_signal / developing_signal),
    optionally carrying the persisted signal_history id. Returns a small
    summary per row written — callers log it, nothing depends on it.
    """
    if not signals:
        return []

    entry_time = datetime.utcnow()
    result = await db.execute(
        select(ShadowLedgerEntry.symbol).where(ShadowLedgerEntry.status == "OPEN")
    )
    open_symbols = set(result.scalars().all())

    created: list[dict] = []
    for sig in signals:
        symbol = sig.get("symbol")
        if not symbol or symbol in open_symbols:
            # Already tracking this symbol — one open row at a time keeps the
            # dataset clean when a signal repeats on consecutive scans.
            continue

        confidence = sig.get("strength_score")
        entry = ShadowLedgerEntry(
            signal_id=sig.get("id"),
            symbol=symbol,
            asset_type=sig.get("asset_type", "STOCK"),
            tier=sig.get("tier", "DEVELOPING"),
            confidence_score=int(round(confidence)) if confidence is not None else None,
            rules_passed=list(sig.get("rules_passed") or []),
            market_regime=sig.get("market_regime"),
            entry_time=entry_time,
            entry_price=sig["entry_price"],
            stop_loss=sig["stop_loss"],
            target_1=sig["target"],
            trend_score=sig.get("trend_score"),
            volume_score=sig.get("volume_score"),
            momentum_score=sig.get("momentum_score"),
            vwap_score=sig.get("vwap_score"),
            market_score=sig.get("market_score"),
            status="OPEN",
        )
        db.add(entry)
        open_symbols.add(symbol)
        created.append({"symbol": symbol, "tier": entry.tier, "signal_id": entry.signal_id})

    if created:
        await db.commit()
    return created


async def resolve_shadow_entries(db: AsyncSession, batch_15m: dict,
                                 now: datetime | None = None) -> list[dict]:
    """Closes OPEN ledger entries whose target/stop was hit in a fetched
    candle, plus an end-of-day square-off in the 15:15-15:29 IST window.

    Same rules as paper_trading.resolve_open_positions(): exact-level fills,
    stop-loss checked before target inside one bar (conservative tie-break),
    entry candle excluded. The backtester keeps its target-first ordering.

    Callers should only invoke this inside market hours (scanner.py's guard
    does that) — exits are meant to be evaluated on fresh prices only.
    """
    now = now or datetime.now(IST)

    result = await db.execute(
        select(ShadowLedgerEntry).where(ShadowLedgerEntry.status == "OPEN")
    )
    open_entries = result.scalars().all()
    if not open_entries:
        return []

    # Parse candles only for tracked symbols — the scan batch holds ~140.
    wanted = {e.symbol for e in open_entries}
    prices = build_price_map({s: batch_15m[s] for s in wanted if s in batch_15m})
    if not prices:
        return []

    eod = is_eod_squareoff_window(now)
    closed: list[dict] = []

    for entry in open_entries:
        candles = prices.get(entry.symbol)
        if not candles:
            continue

        hit = resolve_exit(candles, entry.entry_time, entry.target_1, entry.stop_loss)
        if hit:
            reason, price, exit_ts = hit
        elif eod:
            tail = last_close(candles)
            if tail is None:
                continue
            price, exit_ts = tail
            reason = "EOD_EXIT"
        else:
            continue

        pnl = round(price - entry.entry_price, 4)
        pnl_pct = round(pnl / entry.entry_price * 100, 4) if entry.entry_price else None
        holding_minutes = max(0, int((exit_ts - entry.entry_time).total_seconds() // 60))

        # Conditional UPDATE is the idempotency guard: a concurrent scan (or a
        # retry after a Render restart) that already closed this row updates
        # nothing here, so pnl is never counted twice.
        updated = await db.execute(
            update(ShadowLedgerEntry)
            .where(ShadowLedgerEntry.id == entry.id, ShadowLedgerEntry.status == "OPEN")
            .values(
                status="CLOSED",
                exit_time=exit_ts,
                exit_price=price,
                exit_reason=reason,
                pnl=pnl,
                pnl_pct=pnl_pct,
                holding_time_minutes=holding_minutes,
            )
            .execution_options(synchronize_session=False)
        )
        if updated.rowcount == 0:
            continue
        closed.append({
            "id": entry.id, "symbol": entry.symbol, "tier": entry.tier,
            "exit_reason": reason, "exit_price": price, "pnl": pnl, "pnl_pct": pnl_pct,
        })

    if closed:
        await db.commit()
    return closed
