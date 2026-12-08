"""User-facing dispute submission and history.

A dispute is always scoped to the signed-in account: submitting for a referral,
commission or withdrawal the account does not own returns 404. Resolutions are
administrator-only and never mutate a ledger entry.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.schemas.modules import DisputeCreateRequest
from app.services import disputes as dispute_service

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


@router.get("")
async def my_disputes(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    rows = await dispute_service.list_own(db, user.id)
    return {
        "disputes": [dispute_service.public_dispute(d) for d in rows],
        "statuses": ["open", "under_review", "resolved", "rejected"],
    }


@router.post("")
async def open_dispute(
    payload: DisputeCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        row = await dispute_service.create(
            db,
            user,
            kind=payload.kind,
            subject_id=payload.subject_id,
            reason=payload.reason,
            evidence_ref=payload.evidence_ref,
        )
    except dispute_service.DisputeError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    return {"dispute": dispute_service.public_dispute(row)}
