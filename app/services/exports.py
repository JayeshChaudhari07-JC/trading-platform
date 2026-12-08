"""Streaming CSV exports.

Every export opens its own session inside the generator: FastAPI closes
``yield`` dependencies before a streaming body is consumed, so sharing the
request session would read from a closed connection. Rows are fetched in
keyset batches, which keeps memory flat for large histories.

Cell values are escaped against spreadsheet formula injection. Amounts are
rendered as both integer paise (machine-readable) and a formatted INR string.
"""
from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.models.modules import (
    AuditLog,
    CashbackEntry,
    Partner,
    PartnerCommission,
    ReconciliationBatch,
    ReconciliationItem,
)

BATCH = 500


def safe_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def inr(paise: int | None) -> str:
    if paise is None:
        return ""
    sign = "-" if paise < 0 else ""
    whole, frac = divmod(abs(int(paise)), 100)
    return f"{sign}{whole:,}.{frac:02d}"


def iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


async def _stream(headers: list[str], batches: AsyncIterator[list[list[Any]]]) -> AsyncIterator[str]:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    yield buf.getvalue()
    buf.seek(0)
    buf.truncate(0)
    async for rows in batches:
        for row in rows:
            writer.writerow([safe_cell(c) for c in row])
        if buf.tell():
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)


async def _cashback_batches(user_id: int | None) -> AsyncIterator[list[list[Any]]]:
    from app.db.session import AsyncSessionLocal

    headers = [
        "id", "user_id", "symbol", "gross_brokerage_paise", "gross_brokerage_inr",
        "rate_bps", "amount_paise", "amount_inr", "status", "source_ref", "note",
        "reviewed_at", "wallet_transaction_id", "created_at",
    ]
    async with AsyncSessionLocal() as db:
        last = 0
        while True:
            q = select(CashbackEntry).where(CashbackEntry.id > last).order_by(CashbackEntry.id).limit(BATCH)
            if user_id is not None:
                q = q.where(CashbackEntry.user_id == user_id)
            rows = list((await db.execute(q)).scalars().all())
            if not rows:
                break
            last = rows[-1].id
            yield [
                [e.id, e.user_id, e.symbol, e.gross_brokerage_paise, inr(e.gross_brokerage_paise),
                 e.rate_bps, e.amount_paise, inr(e.amount_paise), e.status, e.source_ref,
                 e.note or "", iso(e.reviewed_at), e.wallet_transaction_id or "", iso(e.created_at)]
                for e in rows
            ]
            if len(rows) < BATCH:
                break


CASHBACK_HEADERS = [
    "id", "user_id", "symbol", "gross_brokerage_paise", "gross_brokerage_inr",
    "rate_bps", "amount_paise", "amount_inr", "status", "source_ref", "note",
    "reviewed_at", "wallet_transaction_id", "created_at",
]


def cashback_csv(user_id: int | None) -> AsyncIterator[str]:
    return _stream(CASHBACK_HEADERS, _cashback_batches(user_id))


async def _partner_batches(user_id: int) -> AsyncIterator[list[list[Any]]]:
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        partner = (
            await db.execute(select(Partner).where(Partner.user_id == user_id))
        ).scalar_one_or_none()
        if partner is None:
            return
        last = 0
        while True:
            rows = list(
                (
                    await db.execute(
                        select(PartnerCommission)
                        .where(PartnerCommission.partner_id == partner.id, PartnerCommission.id > last)
                        .order_by(PartnerCommission.id)
                        .limit(BATCH)
                    )
                ).scalars().all()
            )
            if not rows:
                break
            last = rows[-1].id
            yield [
                [c.id, c.source_ref, c.referral_id or "", c.amount_paise, inr(c.amount_paise),
                 c.status, c.note or "", iso(c.created_at), iso(c.updated_at)]
                for c in rows
            ]
            if len(rows) < BATCH:
                break


PARTNER_HEADERS = [
    "id", "source_ref", "referral_id", "amount_paise", "amount_inr",
    "status", "note", "created_at", "updated_at",
]


def partner_csv(user_id: int) -> AsyncIterator[str]:
    return _stream(PARTNER_HEADERS, _partner_batches(user_id))


async def _audit_batches() -> AsyncIterator[list[list[Any]]]:
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        last = 0
        while True:
            rows = list(
                (
                    await db.execute(
                        select(AuditLog).where(AuditLog.id > last).order_by(AuditLog.id).limit(BATCH)
                    )
                ).scalars().all()
            )
            if not rows:
                break
            last = rows[-1].id
            yield [
                [a.id, iso(a.created_at), a.actor_email or "", a.action, a.entity_type,
                 a.entity_id or "", a.detail or {}]
                for a in rows
            ]
            if len(rows) < BATCH:
                break


AUDIT_HEADERS = ["id", "created_at", "actor_email", "action", "entity_type", "entity_id", "detail"]


def audit_csv() -> AsyncIterator[str]:
    return _stream(AUDIT_HEADERS, _audit_batches())


async def _reconciliation_batches(batch_id: int | None) -> AsyncIterator[list[list[Any]]]:
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        last = 0
        while True:
            bq = (
                select(ReconciliationBatch)
                .where(ReconciliationBatch.id > last)
                .order_by(ReconciliationBatch.id)
                .limit(BATCH)
            )
            if batch_id is not None:
                bq = bq.where(ReconciliationBatch.id == batch_id)
            batches = list((await db.execute(bq)).scalars().all())
            if not batches:
                break
            last = batches[-1].id
            ids = [b.id for b in batches]
            items = list(
                (
                    await db.execute(
                        select(ReconciliationItem)
                        .where(ReconciliationItem.batch_id.in_(ids))
                        .order_by(ReconciliationItem.batch_id, ReconciliationItem.id)
                    )
                ).scalars().all()
            )
            by_batch: dict[int, list[ReconciliationItem]] = {}
            for item in items:
                by_batch.setdefault(item.batch_id, []).append(item)
            rows: list[list[Any]] = []
            for b in batches:
                for item in by_batch.get(b.id, [None]):
                    rows.append([
                        b.id, b.source, b.statement_ref or "", b.status, b.opening_paise,
                        inr(b.opening_paise), b.closing_paise, inr(b.closing_paise), iso(b.created_at),
                        getattr(item, "external_ref", ""), getattr(item, "amount_paise", ""),
                        inr(getattr(item, "amount_paise", None)), getattr(item, "status", ""),
                        getattr(item, "internal_ref", None) or "", getattr(item, "note", "") or "",
                    ])
            yield rows
            if len(batches) < BATCH:
                break


RECON_HEADERS = [
    "batch_id", "source", "statement_ref", "batch_status", "opening_paise", "opening_inr",
    "closing_paise", "closing_inr", "batch_created_at", "external_ref", "amount_paise",
    "amount_inr", "item_status", "internal_ref", "note",
]


def reconciliation_csv(batch_id: int | None = None) -> AsyncIterator[str]:
    return _stream(RECON_HEADERS, _reconciliation_batches(batch_id))


ADMIN_COMMISSION_HEADERS = [
    "id", "partner_id", "source_ref", "referral_id", "amount_paise", "amount_inr",
    "status", "note", "created_at", "updated_at",
]


async def _all_commissions_batches() -> AsyncIterator[list[list[Any]]]:
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        last = 0
        while True:
            rows = list(
                (
                    await db.execute(
                        select(PartnerCommission)
                        .where(PartnerCommission.id > last)
                        .order_by(PartnerCommission.id)
                        .limit(BATCH)
                    )
                ).scalars().all()
            )
            if not rows:
                break
            last = rows[-1].id
            yield [
                [c.id, c.partner_id, c.source_ref, c.referral_id or "", c.amount_paise,
                 inr(c.amount_paise), c.status, c.note or "", iso(c.created_at), iso(c.updated_at)]
                for c in rows
            ]
            if len(rows) < BATCH:
                break


def partner_commissions_csv() -> AsyncIterator[str]:
    return _stream(ADMIN_COMMISSION_HEADERS, _all_commissions_batches())
