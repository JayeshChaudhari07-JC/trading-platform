"""Read-only API for the Replay Shadow Ledger.

Deliberately read-only: the ledger is written exclusively by
services/shadow_ledger.py inside the scan cycle, so exposing it here cannot
create, close or otherwise mutate an entry — it only lets the dashboard show
what the scanner already recorded.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.shadow_ledger import ShadowLedgerEntry
from app.schemas.shadow_ledger import ShadowLedgerListResponse

router = APIRouter(prefix="/api/shadow-ledger", tags=["shadow-ledger"])

MAX_LIMIT = 500


@router.get("/", response_model=ShadowLedgerListResponse)
async def get_shadow_ledger(
    limit: int = Query(200, ge=1, le=MAX_LIMIT),
    db: AsyncSession = Depends(get_db),
):
    """Newest entries first, with open/closed counts across the whole table."""
    result = await db.execute(
        select(ShadowLedgerEntry)
        .order_by(desc(ShadowLedgerEntry.entry_time), desc(ShadowLedgerEntry.id))
        .limit(limit)
    )
    entries = result.scalars().all()

    open_count = await db.scalar(
        select(func.count()).select_from(ShadowLedgerEntry).where(ShadowLedgerEntry.status == "OPEN")
    )
    closed_count = await db.scalar(
        select(func.count()).select_from(ShadowLedgerEntry).where(ShadowLedgerEntry.status != "OPEN")
    )

    return ShadowLedgerListResponse(
        entries=entries,
        open_count=open_count or 0,
        closed_count=closed_count or 0,
    )
