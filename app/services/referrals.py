"""Referral codes, attribution, qualification and rewards.

Abuse controls enforced here:

* a code can never be applied to the account that owns it (self-referral);
* each referred account can be attributed exactly once (unique constraint);
* a code can only be applied within the first 24 hours of the new account;
* the reward requires a verified first closed paper trade, not just a signup;
* only an administrator can release the reward, and it lands in the wallet
  ledger (never as a real-money payout).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import Partner, PartnerCommission, Referral, ReferralCode
from app.models.user import User
from app.services import ledger
from app.services.audit import get_config, record

ATTRIBUTION_WINDOW = timedelta(hours=24)
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no ambiguous characters


class ReferralError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def ensure_code(db: AsyncSession, user_id: int) -> ReferralCode:
    existing = (
        await db.execute(select(ReferralCode).where(ReferralCode.user_id == user_id))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    for _ in range(5):
        code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        clash = (
            await db.execute(select(ReferralCode).where(ReferralCode.code == code))
        ).scalar_one_or_none()
        if clash is not None:
            continue
        row = ReferralCode(user_id=user_id, code=code, active=True)
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row
    raise ReferralError("Could not allocate a referral code. Try again.", 503)


async def attribute(
    db: AsyncSession, referred_user_id: int, code: str, created_at: datetime | None = None
) -> Referral | None:
    """Attach a new account to a referrer. Invalid codes are ignored quietly.

    Registration must not fail (or leak whether a code exists) because of a bad
    referral code, so this returns ``None`` instead of raising for user input.
    """
    code = (code or "").strip().upper()
    if not code:
        return None
    config = await get_config(db, "referrals")
    if not config.get("enabled", True):
        return None
    row = (
        await db.execute(
            select(ReferralCode).where(ReferralCode.code == code, ReferralCode.active.is_(True))
        )
    ).scalar_one_or_none()
    if row is None or row.user_id == referred_user_id:
        return None
    already = (
        await db.execute(select(Referral).where(Referral.referred_user_id == referred_user_id))
    ).scalar_one_or_none()
    if already is not None:
        return None
    referred = await db.get(User, referred_user_id)
    if referred is None:
        return None
    if (created_at or referred.created_at or datetime.utcnow()) < datetime.utcnow() - ATTRIBUTION_WINDOW:
        return None

    referral = Referral(
        referrer_user_id=row.user_id,
        referred_user_id=referred_user_id,
        code=code,
        status="pending",
        reward_paise=int(config.get("reward_paise") or 0),
    )
    db.add(referral)
    record(
        db,
        None,
        "referral.attributed",
        "referral",
        None,
        {"referrer_user_id": row.user_id, "referred_user_id": referred_user_id},
    )
    await db.flush()
    return referral


async def qualify(db: AsyncSession, referred_user_id: int) -> Referral | None:
    """Mark a pending referral qualified after verified platform activity."""
    config = await get_config(db, "referrals")
    referral = (
        await db.execute(
            select(Referral).where(
                Referral.referred_user_id == referred_user_id, Referral.status == "pending"
            )
        )
    ).scalar_one_or_none()
    if referral is None:
        return None
    if not config.get("enabled", True):
        return None
    referral.status = "qualified"
    referral.qualified_at = datetime.utcnow()
    referral.reward_paise = int(config.get("reward_paise") or referral.reward_paise or 0)
    record(db, None, "referral.qualified", "referral", referral.id, {"referred_user_id": referred_user_id})
    await _accrue_partner_commission(db, referral)
    await db.commit()
    await db.refresh(referral)
    return referral


async def _accrue_partner_commission(db: AsyncSession, referral: Referral) -> None:
    config = await get_config(db, "partners")
    if not config.get("enabled"):
        return
    partner = (
        await db.execute(
            select(Partner).where(
                Partner.user_id == referral.referrer_user_id, Partner.status == "active"
            )
        )
    ).scalar_one_or_none()
    if partner is None or partner.commission_rate_bps <= 0:
        return
    source_ref = f"referral:{referral.id}"
    existing = (
        await db.execute(
            select(PartnerCommission).where(PartnerCommission.source_ref == source_ref)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    amount = (referral.reward_paise * partner.commission_rate_bps) // 10_000
    if amount <= 0:
        return
    db.add(
        PartnerCommission(
            partner_id=partner.id,
            referral_id=referral.id,
            source_ref=source_ref,
            amount_paise=amount,
            status="pending",
        )
    )
    await db.flush()


async def list_for_referrer(db: AsyncSession, user_id: int) -> list[Referral]:
    result = await db.execute(
        select(Referral).where(Referral.referrer_user_id == user_id).order_by(Referral.id.desc())
    )
    return list(result.scalars().all())


async def list_all(db: AsyncSession, status: str | None = None, limit: int = 200) -> list[Referral]:
    query = select(Referral).order_by(Referral.id.desc())
    if status:
        query = query.where(Referral.status == status)
    return list((await db.execute(query.limit(max(1, min(limit, 500))))).scalars().all())


async def review(
    db: AsyncSession, admin: AuthUser, referral_id: int, decision: str, note: str | None = None
) -> Referral:
    """Approve (reward) or reject a qualified referral."""
    if decision not in ("approve", "reject", "reverse"):
        raise ReferralError("Decision must be approve, reject or reverse.")
    referral = await db.get(Referral, referral_id)
    if referral is None:
        raise ReferralError("Referral not found", 404)

    if decision == "approve":
        if referral.status != "qualified":
            raise ReferralError("Only qualified referrals can be rewarded.", 409)
        if referral.reward_paise <= 0:
            raise ReferralError("This referral has no configured reward.", 409)
        txn, _ = await ledger.post(
            db,
            user_id=referral.referrer_user_id,
            kind="referral_reward",
            idempotency_key=f"referral:{referral.id}",
            lines=[
                ("referral_expense", "debit", referral.reward_paise),
                ("user_wallet", "credit", referral.reward_paise),
            ],
            reference_type="referral",
            reference_id=referral.id,
            memo="Referral reward",
            actor=admin,
            commit=False,
        )
        referral.status = "rewarded"
        referral.rewarded_at = datetime.utcnow()
        referral.note = (note or "")[:300] or None
        record(db, admin, "referral.rewarded", "referral", referral.id,
               {"amount_paise": referral.reward_paise, "wallet_transaction_id": txn.id})
    elif decision == "reject":
        if referral.status not in ("pending", "qualified"):
            raise ReferralError("This referral can no longer be rejected.", 409)
        referral.status = "rejected"
        referral.note = (note or "")[:300] or None
        record(db, admin, "referral.rejected", "referral", referral.id, {"note": note})
    else:  # reverse
        if referral.status not in ("rewarded", "qualified"):
            raise ReferralError("Only rewarded or qualified referrals can be reversed.", 409)
        if referral.status == "rewarded":
            original = (
                await db.execute(
                    select(ledger.WalletTransaction).where(
                        ledger.WalletTransaction.idempotency_key == f"referral:{referral.id}"
                    )
                )
            ).scalar_one_or_none()
            if original is not None and original.status == "posted":
                await ledger.reverse(
                    db,
                    user_id=referral.referrer_user_id,
                    original=original,
                    reason=f"Referral reversal: {note or 'operator correction'}",
                    actor=admin,
                    commit=False,
                )
        referral.status = "reversed"
        referral.note = (note or "")[:300] or None
        record(db, admin, "referral.reversed", "referral", referral.id, {"note": note})

    await db.commit()
    await db.refresh(referral)
    return referral


def public_referral(r: Referral, referrer_email: str | None = None, referred_email: str | None = None) -> dict:
    return {
        "id": r.id,
        "code": r.code,
        "status": r.status,
        "reward_paise": r.reward_paise,
        "referrer_user_id": r.referrer_user_id,
        "referred_user_id": r.referred_user_id,
        "referrer_email": referrer_email,
        "referred_email": referred_email,
        "qualified_at": r.qualified_at.isoformat() if r.qualified_at else None,
        "rewarded_at": r.rewarded_at.isoformat() if r.rewarded_at else None,
        "note": r.note,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


async def summary(db: AsyncSession, user_id: int | None = None) -> dict:
    query = select(Referral.status, func.count())
    if user_id is not None:
        query = query.where(Referral.referrer_user_id == user_id)
    rows = (await db.execute(query.group_by(Referral.status))).all()
    by_status = {status: int(count) for status, count in rows}
    for key in ("pending", "qualified", "rewarded", "rejected", "reversed"):
        by_status.setdefault(key, 0)
    return {"by_status": by_status, "total": sum(by_status.values())}
