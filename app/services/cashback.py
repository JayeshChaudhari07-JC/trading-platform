"""Cashback accrual, review and wallet credit.

Accrual only ever starts from a verified ``broker_trades`` row that came from a
broker sync or statement import. There is no endpoint that accepts a made-up
trade, and no cashback exists for paper-trading activity.

Lifecycle: ``pending → approved → paid`` (paid = credited to the platform
wallet, *not* a bank payout) or ``pending → rejected``. A paid entry can be
reversed, which posts an opposite ledger transaction.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import BrokerAccount, BrokerTrade, CashbackEntry
from app.services import ledger
from app.services.audit import get_config, record


class CashbackError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def public_entry(e: CashbackEntry) -> dict:
    return {
        "id": e.id,
        "user_id": e.user_id,
        "broker_account_id": e.broker_account_id,
        "source_ref": e.source_ref,
        "symbol": e.symbol,
        "gross_brokerage_paise": e.gross_brokerage_paise,
        "rate_bps": e.rate_bps,
        "amount_paise": e.amount_paise,
        "status": e.status,
        "note": e.note,
        "reviewed_at": e.reviewed_at.isoformat() if e.reviewed_at else None,
        "wallet_transaction_id": e.wallet_transaction_id,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


async def accrue_for_trade(
    db: AsyncSession, trade: BrokerTrade, actor: AuthUser | None = None
) -> CashbackEntry | None:
    """Create a pending cashback entry for one verified trade, once.

    Returns ``None`` when cashback is disabled, the trade is below the minimum,
    or the accrual already exists (idempotent by ``source_ref``).
    """
    config = await get_config(db, "cashback")
    source_ref = f"broker_trade:{trade.id}"
    existing = (
        await db.execute(
            select(CashbackEntry).where(CashbackEntry.source_ref == source_ref)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    if not config.get("enabled"):
        return None
    rate_bps = int(config.get("rate_bps") or 0)
    minimum = int(config.get("min_brokerage_paise") or 0)
    if rate_bps <= 0 or trade.brokerage_paise < minimum:
        return None

    link = await db.get(BrokerAccount, trade.broker_account_id)
    if link is None or link.status not in ("connected", "pending_verification"):
        raise CashbackError("The broker link for this trade is not active.", 409)

    amount = (trade.brokerage_paise * rate_bps) // 10_000
    if amount <= 0:
        return None
    entry = CashbackEntry(
        user_id=trade.user_id,
        broker_account_id=trade.broker_account_id,
        broker_trade_id=trade.id,
        source_ref=source_ref,
        symbol=trade.symbol,
        gross_brokerage_paise=trade.brokerage_paise,
        rate_bps=rate_bps,
        amount_paise=amount,
        status="pending",
    )
    db.add(entry)
    await db.flush()
    record(
        db,
        actor,
        "cashback.accrued",
        "cashback_entry",
        entry.id,
        {"amount_paise": amount, "source_ref": source_ref},
    )
    return entry


async def list_entries(
    db: AsyncSession, user_id: int | None = None, status: str | None = None, limit: int = 200
) -> list[CashbackEntry]:
    query = select(CashbackEntry).order_by(CashbackEntry.id.desc())
    if user_id is not None:
        query = query.where(CashbackEntry.user_id == user_id)
    if status:
        query = query.where(CashbackEntry.status == status)
    result = await db.execute(query.limit(max(1, min(limit, 500))))
    return list(result.scalars().all())


async def owned_entry(db: AsyncSession, entry_id: int, user_id: int) -> CashbackEntry:
    entry = (
        await db.execute(
            select(CashbackEntry).where(
                CashbackEntry.id == entry_id, CashbackEntry.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise CashbackError("Cashback entry not found", 404)
    return entry


async def review(
    db: AsyncSession, admin: AuthUser, entry_id: int, decision: str, note: str | None = None
) -> CashbackEntry:
    if decision not in ("approve", "reject"):
        raise CashbackError("Decision must be approve or reject.")
    entry = await db.get(CashbackEntry, entry_id)
    if entry is None:
        raise CashbackError("Cashback entry not found", 404)
    if entry.status != "pending":
        raise CashbackError("Only pending cashback can be reviewed.", 409)
    entry.status = "approved" if decision == "approve" else "rejected"
    entry.note = (note or "")[:300] or None
    entry.reviewed_by = admin.id
    entry.reviewed_at = datetime.utcnow()
    record(
        db,
        admin,
        f"cashback.{entry.status}",
        "cashback_entry",
        entry.id,
        {"amount_paise": entry.amount_paise},
    )
    await db.commit()
    await db.refresh(entry)
    return entry


async def pay_to_wallet(db: AsyncSession, admin: AuthUser, entry_id: int) -> CashbackEntry:
    """Credit approved cashback to the user's platform wallet (not a bank payout)."""
    entry = await db.get(CashbackEntry, entry_id)
    if entry is None:
        raise CashbackError("Cashback entry not found", 404)
    if entry.status != "approved":
        raise CashbackError("Only approved cashback can be credited.", 409)
    txn, created = await ledger.post(
        db,
        user_id=entry.user_id,
        kind="cashback_credit",
        idempotency_key=f"cashback:{entry.id}",
        lines=[
            ("cashback_expense", "debit", entry.amount_paise),
            ("user_wallet", "credit", entry.amount_paise),
        ],
        reference_type="cashback",
        reference_id=entry.id,
        memo=f"Cashback {entry.source_ref}",
        actor=admin,
        commit=False,
    )
    entry.status = "paid"
    entry.wallet_transaction_id = txn.id
    record(
        db,
        admin,
        "cashback.credited",
        "cashback_entry",
        entry.id,
        {"amount_paise": entry.amount_paise, "wallet_transaction_id": txn.id},
    )
    await db.commit()
    await db.refresh(entry)
    return entry


async def reverse_entry(
    db: AsyncSession, admin: AuthUser, entry_id: int, note: str | None = None
) -> CashbackEntry:
    entry = await db.get(CashbackEntry, entry_id)
    if entry is None:
        raise CashbackError("Cashback entry not found", 404)
    if entry.status not in ("approved", "paid"):
        raise CashbackError("Only approved or paid cashback can be reversed.", 409)
    if entry.status == "paid" and entry.wallet_transaction_id:
        original = await db.get(ledger.WalletTransaction, entry.wallet_transaction_id)
        if original is not None and original.status == "posted":
            await ledger.reverse(
                db,
                user_id=entry.user_id,
                original=original,
                reason=f"Cashback reversal: {note or 'operator correction'}",
                actor=admin,
                commit=False,
            )
    entry.status = "reversed"
    entry.note = (note or "")[:300] or None
    entry.reviewed_by = admin.id
    entry.reviewed_at = datetime.utcnow()
    record(db, admin, "cashback.reversed", "cashback_entry", entry.id, {"note": note})
    await db.commit()
    await db.refresh(entry)
    return entry


async def summary(db: AsyncSession, user_id: int | None = None) -> dict:
    query = select(CashbackEntry.status, func.count(), func.coalesce(func.sum(CashbackEntry.amount_paise), 0))
    if user_id is not None:
        query = query.where(CashbackEntry.user_id == user_id)
    rows = (await db.execute(query.group_by(CashbackEntry.status))).all()
    by_status = {status: {"count": int(count), "amount_paise": int(total)} for status, count, total in rows}
    for key in ("pending", "approved", "rejected", "paid", "reversed"):
        by_status.setdefault(key, {"count": 0, "amount_paise": 0})
    return {"by_status": by_status}
