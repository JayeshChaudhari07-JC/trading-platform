"""Partner accounts and commission ledger.

A partner is a user with an approved partner profile. Commission is calculated
on referral rewards that were actually earned, never on signups or estimates.
A partner only ever sees rows whose ``partner_id`` belongs to their own profile.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import Partner, PartnerCommission, Referral
from app.services import ledger
from app.services.audit import get_config, record


class PartnerError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def public_partner(p: Partner, email: str | None = None) -> dict:
    return {
        "id": p.id,
        "user_id": p.user_id,
        "email": email,
        "display_name": p.display_name,
        "status": p.status,
        "commission_rate_bps": p.commission_rate_bps,
        "approved_at": p.approved_at.isoformat() if p.approved_at else None,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def public_commission(c: PartnerCommission) -> dict:
    return {
        "id": c.id,
        "partner_id": c.partner_id,
        "referral_id": c.referral_id,
        "source_ref": c.source_ref,
        "amount_paise": c.amount_paise,
        "status": c.status,
        "note": c.note,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


async def get_for_user(db: AsyncSession, user_id: int) -> Partner | None:
    return (
        await db.execute(select(Partner).where(Partner.user_id == user_id))
    ).scalar_one_or_none()


async def apply(db: AsyncSession, user: AuthUser, display_name: str | None) -> Partner:
    existing = await get_for_user(db, user.id)
    if existing is not None:
        if existing.status == "suspended":
            raise PartnerError("This partner account is suspended.", 403)
        return existing
    config = await get_config(db, "partners")
    partner = Partner(
        user_id=user.id,
        display_name=(display_name or user.email.split("@")[0])[:120],
        status="pending",
        commission_rate_bps=int(config.get("default_commission_bps") or 0),
    )
    db.add(partner)
    await db.flush()
    record(db, user, "partner.applied", "partner", partner.id, {})
    await db.commit()
    await db.refresh(partner)
    return partner


async def list_partners(db: AsyncSession, status: str | None = None) -> list[Partner]:
    query = select(Partner).order_by(Partner.id)
    if status:
        query = query.where(Partner.status == status)
    return list((await db.execute(query)).scalars().all())


async def review(
    db: AsyncSession,
    admin: AuthUser,
    partner_id: int,
    decision: str,
    commission_rate_bps: int | None = None,
) -> Partner:
    if decision not in ("approve", "suspend", "reject"):
        raise PartnerError("Decision must be approve, suspend or reject.")
    partner = await db.get(Partner, partner_id)
    if partner is None:
        raise PartnerError("Partner not found", 404)

    if decision == "approve":
        rate = partner.commission_rate_bps if commission_rate_bps is None else commission_rate_bps
        if not isinstance(rate, int) or not (0 <= rate <= 10_000):
            raise PartnerError("Commission rate must be between 0 and 10000 basis points.")
        config = await get_config(db, "partners")
        if not config.get("enabled"):
            raise PartnerError("The partner programme is disabled in module configuration.", 403)
        partner.status = "active"
        partner.commission_rate_bps = rate
        partner.approved_by = admin.id
        partner.approved_at = datetime.utcnow()
    else:
        partner.status = "suspended" if decision == "suspend" else "rejected"
    record(db, admin, f"partner.{partner.status}", "partner", partner.id,
           {"commission_rate_bps": partner.commission_rate_bps})
    await db.commit()
    await db.refresh(partner)
    return partner


async def commissions(
    db: AsyncSession, partner_id: int, status: str | None = None, limit: int = 200
) -> list[PartnerCommission]:
    query = (
        select(PartnerCommission)
        .where(PartnerCommission.partner_id == partner_id)
        .order_by(PartnerCommission.id.desc())
    )
    if status:
        query = query.where(PartnerCommission.status == status)
    return list((await db.execute(query.limit(max(1, min(limit, 500))))).scalars().all())


async def decide_commission(
    db: AsyncSession, admin: AuthUser, commission_id: int, decision: str, note: str | None = None
) -> PartnerCommission:
    if decision not in ("approve", "reject", "reverse"):
        raise PartnerError("Decision must be approve, reject or reverse.")
    commission = await db.get(PartnerCommission, commission_id)
    if commission is None:
        raise PartnerError("Commission not found", 404)
    partner = await db.get(Partner, commission.partner_id)
    if partner is None:
        raise PartnerError("Partner not found", 404)

    if decision == "approve":
        if commission.status != "pending":
            raise PartnerError("Only pending commissions can be approved.", 409)
        txn, _ = await ledger.post(
            db,
            user_id=partner.user_id,
            kind="partner_commission",
            idempotency_key=f"partner-commission:{commission.id}",
            lines=[
                ("partner_expense", "debit", commission.amount_paise),
                ("user_wallet", "credit", commission.amount_paise),
            ],
            reference_type="partner_commission",
            reference_id=commission.id,
            memo="Partner commission",
            actor=admin,
            commit=False,
        )
        commission.status = "approved"
        commission.note = (note or "")[:300] or None
        record(db, admin, "partner.commission_approved", "partner_commission", commission.id,
               {"amount_paise": commission.amount_paise, "wallet_transaction_id": txn.id})
    elif decision == "reject":
        if commission.status not in ("pending", "approved"):
            raise PartnerError("This commission can no longer be rejected.", 409)
        commission.status = "rejected"
        commission.note = (note or "")[:300] or None
        record(db, admin, "partner.commission_rejected", "partner_commission", commission.id, {})
    else:
        if commission.status != "approved":
            raise PartnerError("Only approved commissions can be reversed.", 409)
        original = (
            await db.execute(
                select(ledger.WalletTransaction).where(
                    ledger.WalletTransaction.idempotency_key
                    == f"partner-commission:{commission.id}"
                )
            )
        ).scalar_one_or_none()
        if original is not None and original.status == "posted":
            await ledger.reverse(
                db,
                user_id=partner.user_id,
                original=original,
                reason=f"Commission reversal: {note or 'operator correction'}",
                actor=admin,
                commit=False,
            )
        commission.status = "reversed"
        commission.note = (note or "")[:300] or None
        record(db, admin, "partner.commission_reversed", "partner_commission", commission.id, {})

    await db.commit()
    await db.refresh(commission)
    return commission


async def dashboard(db: AsyncSession, partner: Partner) -> dict:
    referrals = list(
        (
            await db.execute(
                select(Referral).where(Referral.referrer_user_id == partner.user_id)
            )
        ).scalars().all()
    )
    status_rows = (
        await db.execute(
            select(PartnerCommission.status, func.count(), func.coalesce(func.sum(PartnerCommission.amount_paise), 0))
            .where(PartnerCommission.partner_id == partner.id)
            .group_by(PartnerCommission.status)
        )
    ).all()
    by_status = {
        status: {"count": int(count), "amount_paise": int(total)}
        for status, count, total in status_rows
    }
    for key in ("pending", "approved", "rejected", "reversed"):
        by_status.setdefault(key, {"count": 0, "amount_paise": 0})
    return {
        "partner": public_partner(partner),
        "referrals": {
            "total": len(referrals),
            "qualified": sum(1 for r in referrals if r.status in ("qualified", "rewarded")),
            "rewarded": sum(1 for r in referrals if r.status == "rewarded"),
        },
        "commissions": by_status,
    }
