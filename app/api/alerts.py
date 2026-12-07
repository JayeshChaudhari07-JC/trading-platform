"""Per-account price/indicator alerts.

Every read and mutation is filtered by ``Alert.user_id``. A foreign alert id
answers 404 across all verbs, so ids cannot be probed for existence.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.alert import Alert
from app.schemas.alerts import AlertOut, AlertCreateRequest, AlertUpdateRequest

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


async def _owned_alert(db: AsyncSession, alert_id: int, user_id: int) -> Alert:
    result = await db.execute(
        select(Alert).where(Alert.id == alert_id, Alert.user_id == user_id)
    )
    alert = result.scalar_one_or_none()
    if alert is None:
        raise HTTPException(404, "Alert not found")
    return alert


@router.get("/", response_model=list[AlertOut])
async def list_alerts(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
    enabled_only: bool = False,
):
    q = select(Alert).where(Alert.user_id == user.id)
    if enabled_only:
        q = q.where(Alert.enabled == True)  # noqa: E712
    result = await db.execute(q.order_by(Alert.id.desc()))
    return result.scalars().all()


@router.post("/", response_model=AlertOut)
async def create_alert(
    payload: AlertCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    if payload.alert_type not in ("price", "indicator", "strategy"):
        raise HTTPException(400, "Invalid alert_type")
    if payload.condition not in ("above", "below", "cross"):
        raise HTTPException(400, "Invalid condition")
    symbol = payload.symbol.strip().upper()
    if not symbol:
        raise HTTPException(400, "Symbol required")
    alert = Alert(
        user_id=user.id,
        symbol=symbol,
        alert_type=payload.alert_type,
        condition=payload.condition,
        threshold=payload.threshold,
        indicator=payload.indicator,
        enabled=payload.enabled,
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)
    return alert


@router.patch("/{alert_id}", response_model=AlertOut)
async def update_alert(
    alert_id: int,
    payload: AlertUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    alert = await _owned_alert(db, alert_id, user.id)
    if payload.enabled is not None:
        alert.enabled = payload.enabled
    if payload.threshold is not None:
        alert.threshold = payload.threshold
    if payload.condition is not None:
        if payload.condition not in ("above", "below", "cross"):
            raise HTTPException(400, "Invalid condition")
        alert.condition = payload.condition
    alert.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(alert)
    return alert


@router.delete("/{alert_id}")
async def delete_alert(
    alert_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    alert = await _owned_alert(db, alert_id, user.id)
    await db.delete(alert)
    await db.commit()
    return {"deleted": alert_id}


@router.post("/{alert_id}/toggle", response_model=AlertOut)
async def toggle_alert(
    alert_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    alert = await _owned_alert(db, alert_id, user.id)
    alert.enabled = not alert.enabled
    alert.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(alert)
    return alert
