"""Dispute records for referrals, partner commissions and withdrawals.

A dispute never edits the ledger. Resolution is a documented decision; any
financial correction is performed by the owning module's reversal workflow,
which posts compensating entries. Users only ever see their own disputes, and a
duplicate subject cannot be disputed twice by the same account.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import (
    Dispute,
    Partner,
    PartnerCommission,
    Referral,
    WithdrawalRequest,
)
from app.services.audit import record

KIND_SUBJECTS = {
    "referral": "referral",
    "commission": "partner_commission",
    "withdrawal": "withdrawal",
}
OPEN_STATUSES = ("open", "under_review")
REVIEW_STATUSES = ("under_review", "resolved", "rejected")


class DisputeError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def public_dispute(d: Dispute) -> dict:
    return {
        "id": d.id,
        "kind": d.kind,
        "subject_type": d.subject_type,
        "subject_id": d.subject_id,
        "reason": d.reason,
        "evidence_ref": d.evidence_ref,
        "status": d.status,
        "resolution_note": d.resolution_note,
        "resolved_at": d.resolved_at.isoformat() if d.resolved_at else None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
    }


async def _assert_owns(db: AsyncSession, user_id: int, kind: str, subject_id: int) -> None:
    if kind == "referral":
        row = await db.get(Referral, subject_id)
        if row is None or row.referrer_user_id != user_id:
            raise DisputeError("Referral not found.", 404)
    elif kind == "commission":
        partner = (
            await db.execute(select(Partner).where(Partner.user_id == user_id))
        ).scalar_one_or_none()
        row = await db.get(PartnerCommission, subject_id)
        if partner is None or row is None or row.partner_id != partner.id:
            raise DisputeError("Commission not found.", 404)
    else:
        row = await db.get(WithdrawalRequest, subject_id)
        if row is None or row.user_id != user_id:
            raise DisputeError("Withdrawal not found.", 404)


async def create(
    db: AsyncSession,
    user: AuthUser,
    *,
    kind: str,
    subject_id: int,
    reason: str,
    evidence_ref: str | None = None,
) -> Dispute:
    if kind not in KIND_SUBJECTS:
        raise DisputeError("Unknown dispute kind.", 400)
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise DisputeError("Describe the dispute in at least 10 characters.", 400)
    await _assert_owns(db, user.id, kind, subject_id)
    subject_type = KIND_SUBJECTS[kind]
    existing = (
        await db.execute(
            select(Dispute).where(
                Dispute.user_id == user.id,
                Dispute.subject_type == subject_type,
                Dispute.subject_id == str(subject_id),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = Dispute(
        user_id=user.id,
        kind=kind,
        subject_type=subject_type,
        subject_id=str(subject_id),
        reason=reason[:1000],
        evidence_ref=(evidence_ref or "").strip()[:300] or None,
        status="open",
    )
    db.add(row)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return (
            await db.execute(
                select(Dispute).where(
                    Dispute.user_id == user.id,
                    Dispute.subject_type == subject_type,
                    Dispute.subject_id == str(subject_id),
                )
            )
        ).scalar_one()
    record(db, user, "dispute.opened", "dispute", row.id,
           {"kind": kind, "subject_id": str(subject_id)})
    await db.commit()
    await db.refresh(row)
    return row


async def list_own(db: AsyncSession, user_id: int) -> list[Dispute]:
    return list(
        (
            await db.execute(
                select(Dispute).where(Dispute.user_id == user_id).order_by(Dispute.id.desc())
            )
        ).scalars().all()
    )


async def list_all(
    db: AsyncSession, status: str | None = None, limit: int = 200
) -> list[Dispute]:
    query = select(Dispute).order_by(Dispute.id.desc())
    if status:
        if status not in OPEN_STATUSES + ("resolved", "rejected"):
            raise DisputeError("Unknown dispute status.", 400)
        query = query.where(Dispute.status == status)
    return list((await db.execute(query.limit(max(1, min(limit, 500))))).scalars().all())


async def review(
    db: AsyncSession,
    admin: AuthUser,
    dispute_id: int,
    status: str,
    note: str | None,
) -> Dispute:
    if status not in REVIEW_STATUSES:
        raise DisputeError("Review status must be under_review, resolved or rejected.", 400)
    row = await db.get(Dispute, dispute_id)
    if row is None:
        raise DisputeError("Dispute not found.", 404)
    if row.status in ("resolved", "rejected"):
        raise DisputeError("This dispute is already closed.", 409)
    if status == "rejected" and not (note or "").strip():
        raise DisputeError("A rejection needs a resolution note.", 400)
    row.status = status
    if status in ("resolved", "rejected"):
        row.resolution_note = (note or "")[:1000] or None
        row.resolved_by = admin.id
        row.resolved_at = datetime.utcnow()
    elif note:
        row.resolution_note = note[:1000]
    record(db, admin, f"dispute.{status}", "dispute", row.id,
           {"note": (note or "")[:200]})
    await db.commit()
    await db.refresh(row)
    return row


async def summary(db: AsyncSession) -> dict:
    rows = (await db.execute(select(Dispute.status))).all()
    counts: dict[str, int] = {"open": 0, "under_review": 0, "resolved": 0, "rejected": 0}
    for (status,) in rows:
        counts[status] = counts.get(status, 0) + 1
    return counts
