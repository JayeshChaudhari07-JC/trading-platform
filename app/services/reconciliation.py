"""Statement import and reconciliation against the internal ledger.

There is no generated statement and no simulated match. An administrator
supplies the provider's rows (reference + amount); each row is compared with a
real ``wallet_transactions`` row by reference. Rows that do not exist internally
stay ``unmatched`` and the batch is marked ``exceptions`` — that is the correct
result when the two books disagree.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import ReconciliationBatch, ReconciliationItem, WalletTransaction
from app.services.audit import record

VALID_SOURCES = ("broker", "payment")


class ReconciliationError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def public_batch(b: ReconciliationBatch) -> dict:
    return {
        "id": b.id,
        "source": b.source,
        "statement_ref": b.statement_ref,
        "period_start": b.period_start.isoformat() if b.period_start else None,
        "period_end": b.period_end.isoformat() if b.period_end else None,
        "opening_paise": b.opening_paise,
        "closing_paise": b.closing_paise,
        "status": b.status,
        "closed_at": b.closed_at.isoformat() if b.closed_at else None,
        "note": b.note,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def public_item(i: ReconciliationItem) -> dict:
    return {
        "id": i.id,
        "batch_id": i.batch_id,
        "external_ref": i.external_ref,
        "amount_paise": i.amount_paise,
        "internal_ref": i.internal_ref,
        "status": i.status,
        "note": i.note,
    }


async def create_batch(
    db: AsyncSession,
    admin: AuthUser,
    *,
    source: str,
    statement_ref: str | None,
    period_start: datetime,
    period_end: datetime,
    opening_paise: int,
    closing_paise: int,
    rows: list[dict],
) -> tuple[ReconciliationBatch, list[ReconciliationItem]]:
    if source not in VALID_SOURCES:
        raise ReconciliationError("Source must be 'broker' or 'payment'.")
    if period_end < period_start:
        raise ReconciliationError("The statement period ends before it starts.")
    if not rows:
        raise ReconciliationError(
            "A statement with at least one row is required. Reconciliation cannot be "
            "performed without an external statement."
        )
    if len(rows) > 2000:
        raise ReconciliationError("A batch may contain at most 2000 rows.")

    normalised: list[tuple[str, int, str | None]] = []
    seen: set[str] = set()
    for raw in rows:
        ref = str((raw or {}).get("ref") or "").strip()[:120]
        amount = (raw or {}).get("amount_paise")
        note = (raw or {}).get("note")
        if not ref:
            raise ReconciliationError("Every statement row needs a reference.")
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise ReconciliationError(f"Row {ref}: amount_paise must be an integer.")
        normalised.append((ref, amount, (str(note)[:300] if note else None)))
        seen.add(ref)

    internal = {}
    refs = [ref for ref, _, _ in normalised]
    for chunk_start in range(0, len(refs), 500):
        chunk = refs[chunk_start : chunk_start + 500]
        found = (
            await db.execute(
                select(WalletTransaction).where(
                    (WalletTransaction.reference_id.in_(chunk))
                    | (WalletTransaction.idempotency_key.in_(chunk))
                )
            )
        ).scalars().all()
        for txn in found:
            if txn.reference_id:
                internal.setdefault(txn.reference_id, txn)
            internal.setdefault(txn.idempotency_key, txn)

    batch = ReconciliationBatch(
        source=source,
        statement_ref=(statement_ref or "")[:120] or None,
        period_start=period_start,
        period_end=period_end,
        opening_paise=int(opening_paise or 0),
        closing_paise=int(closing_paise or 0),
        status="draft",
        created_by=admin.id,
    )
    db.add(batch)
    await db.flush()

    items: list[ReconciliationItem] = []
    duplicates = unmatched = matched = 0
    counted: set[str] = set()
    for ref, amount, note in normalised:
        if ref in counted:
            duplicates += 1
            status = "duplicate"
            internal_ref = None
        else:
            counted.add(ref)
            txn = internal.get(ref)
            if txn is None:
                unmatched += 1
                status = "unmatched"
                internal_ref = None
            else:
                matched += 1
                status = "matched"
                internal_ref = f"wallet_transaction:{txn.id}"
        item = ReconciliationItem(
            batch_id=batch.id,
            external_ref=ref,
            amount_paise=amount,
            internal_ref=internal_ref,
            status=status,
            note=note,
        )
        db.add(item)
        items.append(item)

    batch.status = "matched" if duplicates == 0 and unmatched == 0 else "exceptions"
    batch.note = (
        f"{matched} matched, {unmatched} unmatched, {duplicates} duplicate"
    )[:300]
    record(
        db,
        admin,
        "reconciliation.imported",
        "reconciliation_batch",
        batch.id,
        {
            "source": source,
            "matched": matched,
            "unmatched": unmatched,
            "duplicates": duplicates,
            "statement_ref": batch.statement_ref,
        },
    )
    await db.commit()
    await db.refresh(batch)
    return batch, items


async def list_batches(db: AsyncSession, limit: int = 100) -> list[ReconciliationBatch]:
    return list(
        (
            await db.execute(
                select(ReconciliationBatch).order_by(ReconciliationBatch.id.desc()).limit(limit)
            )
        ).scalars().all()
    )


async def batch_items(db: AsyncSession, batch_id: int) -> list[ReconciliationItem]:
    return list(
        (
            await db.execute(
                select(ReconciliationItem)
                .where(ReconciliationItem.batch_id == batch_id)
                .order_by(ReconciliationItem.id)
            )
        ).scalars().all()
    )


async def close_batch(
    db: AsyncSession, admin: AuthUser, batch_id: int, note: str | None = None
) -> ReconciliationBatch:
    batch = await db.get(ReconciliationBatch, batch_id)
    if batch is None:
        raise ReconciliationError("Batch not found", 404)
    if batch.status == "closed":
        raise ReconciliationError("Batch is already closed.", 409)
    items = await batch_items(db, batch_id)
    if any(i.status != "matched" for i in items):
        raise ReconciliationError(
            "This batch still has unmatched, duplicate or exception rows.", 409
        )
    batch.status = "closed"
    batch.closed_at = datetime.utcnow()
    batch.note = (note or batch.note or "")[:300] or None
    record(db, admin, "reconciliation.closed", "reconciliation_batch", batch.id, {})
    await db.commit()
    await db.refresh(batch)
    return batch
