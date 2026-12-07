"""Double-entry wallet ledger in integer paise.

Every financial movement is one balanced journal transaction: total debits equal
total credits. Balances are always derived from entries — there is no balance
column to drift out of sync.

Account codes used by this application:

``user_wallet``          the user's spendable platform balance
``cashback_expense``     source for cashback credits
``referral_expense``     source for referral rewards
``partner_expense``      source for partner commissions
``withdrawals_payable``  funds held for an approved withdrawal
``clearing``             generic suspense line for adjustments

This ledger is completely separate from the paper-trading ``portfolio`` table.
"""
from __future__ import annotations

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import WalletEntry, WalletTransaction
from app.services.audit import record

VALID_ACCOUNTS = {
    "user_wallet",
    "cashback_expense",
    "referral_expense",
    "partner_expense",
    "withdrawals_payable",
    "clearing",
}


class LedgerError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _validate(lines: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    if not lines:
        raise LedgerError("A journal transaction needs at least two lines.")
    debit = credit = 0
    cleaned: list[tuple[str, str, int]] = []
    for account, direction, amount in lines:
        if account not in VALID_ACCOUNTS:
            raise LedgerError(f"Unknown ledger account: {account}")
        if direction not in ("debit", "credit"):
            raise LedgerError("Direction must be debit or credit.")
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise LedgerError("Every ledger amount must be a positive integer in paise.")
        if direction == "debit":
            debit += amount
        else:
            credit += amount
        cleaned.append((account, direction, amount))
    if debit != credit:
        raise LedgerError("Journal transaction does not balance (debits != credits).")
    return cleaned


async def post(
    db: AsyncSession,
    *,
    user_id: int,
    kind: str,
    idempotency_key: str,
    lines: list[tuple[str, str, int]],
    reference_type: str | None = None,
    reference_id: str | int | None = None,
    memo: str | None = None,
    actor: AuthUser | None = None,
    commit: bool = True,
) -> tuple[WalletTransaction, bool]:
    """Post a balanced journal transaction.

    Returns ``(transaction, created)``. A replay of the same idempotency key
    returns the original transaction with ``created=False`` and writes nothing.
    """
    if not idempotency_key or len(idempotency_key) > 160:
        raise LedgerError("A valid idempotency key is required.")
    existing = (
        await db.execute(
            select(WalletTransaction).where(WalletTransaction.idempotency_key == idempotency_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    cleaned = _validate(lines)
    txn = WalletTransaction(
        user_id=user_id,
        kind=kind,
        status="posted",
        idempotency_key=idempotency_key,
        reference_type=reference_type,
        reference_id=None if reference_id is None else str(reference_id),
        memo=(memo or "")[:300] or None,
        created_by=getattr(actor, "id", None),
    )
    db.add(txn)
    try:
        await db.flush()
        for account, direction, amount in cleaned:
            db.add(
                WalletEntry(
                    transaction_id=txn.id,
                    user_id=user_id,
                    account=account,
                    direction=direction,
                    amount_paise=amount,
                )
            )
        record(
            db,
            actor,
            "wallet.post",
            "wallet_transaction",
            txn.id,
            {"kind": kind, "reference": f"{reference_type}:{reference_id}"},
        )
        if commit:
            await db.commit()
        else:
            await db.flush()
    except IntegrityError:
        await db.rollback()
        existing = (
            await db.execute(
                select(WalletTransaction).where(
                    WalletTransaction.idempotency_key == idempotency_key
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False
        raise LedgerError("Wallet transaction could not be recorded.", 409) from None
    return txn, True


async def balance(db: AsyncSession, user_id: int, account: str = "user_wallet") -> int:
    signed = case(
        (WalletEntry.direction == "credit", WalletEntry.amount_paise),
        else_=-WalletEntry.amount_paise,
    )
    # Every entry counts, including the original lines of a reversed journal:
    # a reversal is a second, opposite transaction, so the pair nets to zero.
    # Filtering out the original would double-count the correction.
    total = await db.scalar(
        select(func.coalesce(func.sum(signed), 0))
        .select_from(WalletEntry)
        .where(
            WalletEntry.user_id == user_id,
            WalletEntry.account == account,
        )
    )
    return int(total or 0)


async def entries(db: AsyncSession, user_id: int, limit: int = 100) -> list[WalletEntry]:
    result = await db.execute(
        select(WalletEntry)
        .where(WalletEntry.user_id == user_id)
        .order_by(WalletEntry.id.desc())
        .limit(max(1, min(limit, 500)))
    )
    return list(result.scalars().all())


async def transactions(db: AsyncSession, user_id: int, limit: int = 100) -> list[WalletTransaction]:
    result = await db.execute(
        select(WalletTransaction)
        .where(WalletTransaction.user_id == user_id)
        .order_by(WalletTransaction.id.desc())
        .limit(max(1, min(limit, 500)))
    )
    return list(result.scalars().all())


async def reverse(
    db: AsyncSession,
    *,
    user_id: int,
    original: WalletTransaction,
    reason: str,
    actor: AuthUser | None = None,
    commit: bool = True,
) -> WalletTransaction:
    """Post the exact opposite of ``original`` and mark it reversed."""
    rows = (
        await db.execute(
            select(WalletEntry).where(WalletEntry.transaction_id == original.id)
        )
    ).scalars().all()
    lines = [
        (row.account, "credit" if row.direction == "debit" else "debit", row.amount_paise)
        for row in rows
    ]
    txn, created = await post(
        db,
        user_id=user_id,
        kind=f"{original.kind}_reversal",
        idempotency_key=f"reversal:{original.id}",
        lines=lines,
        reference_type=original.reference_type,
        reference_id=original.reference_id,
        memo=reason[:300],
        actor=actor,
        commit=False,
    )
    if created:
        txn.reversal_of_id = original.id
        original.status = "reversed"
        if commit:
            await db.commit()
        else:
            await db.flush()
    return txn
