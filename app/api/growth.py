"""Referral and partner endpoints, scoped to the authenticated account."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.schemas.modules import PartnerApplyRequest
from app.services import exports as export_service
from app.services import partners as partner_service
from app.services import referrals as referral_service
from app.services.audit import get_config

router = APIRouter(prefix="/api", tags=["growth"])


@router.get("/referrals")
async def my_referrals(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    code = await referral_service.ensure_code(db, user.id)
    referrals = await referral_service.list_for_referrer(db, user.id)
    config = await get_config(db, "referrals")
    return {
        "code": code.code,
        "active": code.active,
        "referrals": [
            referral_service.public_referral(r, referrer_email=user.email) for r in referrals
        ],
        "summary": await referral_service.summary(db, user_id=user.id),
        "config": {
            "enabled": bool(config.get("enabled")),
            "reward_paise": config.get("reward_paise", 0),
            "require_first_trade": bool(config.get("require_first_trade")),
        },
        "attribution_note": "A referral code can only be applied at registration, once per account.",
    }


@router.get("/partner")
async def my_partner(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    partner = await partner_service.get_for_user(db, user.id)
    config = await get_config(db, "partners")
    if partner is None:
        return {
            "partner": None,
            "programme": {"enabled": bool(config.get("enabled"))},
        }
    dashboard = await partner_service.dashboard(db, partner)
    rows = await partner_service.commissions(db, partner.id)
    dashboard["commissions_list"] = [partner_service.public_commission(c) for c in rows]
    dashboard["programme"] = {"enabled": bool(config.get("enabled"))}
    return dashboard


@router.post("/partner/apply")
async def apply_partner(
    payload: PartnerApplyRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        partner = await partner_service.apply(db, user, payload.display_name)
    except partner_service.PartnerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"partner": partner_service.public_partner(partner, user.email)}


@router.get("/partner/export.csv")
async def export_my_partner(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    """Commission history for the signed-in partner only. No cross-partner data."""
    partner = await partner_service.get_for_user(db, user.id)
    if partner is None:
        raise HTTPException(404, "No partner profile for this account")
    return StreamingResponse(
        export_service.partner_csv(user.id),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="partner-commissions.csv"',
            "Cache-Control": "no-store",
        },
    )
