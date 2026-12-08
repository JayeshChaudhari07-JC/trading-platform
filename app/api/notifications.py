"""Per-account in-app notification history."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.schemas.modules import NotificationPreferencesUpdate
from app.services import delivery as delivery_service
from app.services import notifications as notification_service

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(
    limit: int = 100,
    unread_only: bool = False,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    rows = await notification_service.list_for_user(db, user.id, limit, unread_only)
    return {
        "notifications": [notification_service.public_notification(n) for n in rows],
        "unread": await notification_service.unread_count(db, user.id),
        "channels": {
            **notification_service.channels_status(),
            "configured": {
                "email": delivery_service.email_configured(),
                "push": delivery_service.push_configured(),
            },
        },
    }


@router.get("/unread-count")
async def unread_count(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    return {"unread": await notification_service.unread_count(db, user.id)}


@router.post("/read-all")
async def read_all(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    return {"marked": await notification_service.mark_all_read(db, user.id)}


@router.post("/{notification_id}/read")
async def mark_read(
    notification_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    ok = await notification_service.mark_read(db, user.id, notification_id)
    if not ok:
        raise HTTPException(404, "Notification not found")
    return {"read": True}


@router.get("/preferences")
async def get_preferences(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    prefs = await delivery_service.get_preferences(db, user.id)
    return {
        "preferences": prefs,
        "configured": {
            "in_app": True,
            "email": delivery_service.email_configured(),
            "push": delivery_service.push_configured(),
        },
    }


@router.put("/preferences")
async def update_preferences(
    payload: NotificationPreferencesUpdate,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    prefs = await delivery_service.update_preferences(
        db, user.id, payload.model_dump(exclude_none=True)
    )
    return {"preferences": prefs}


@router.post("/dispatch")
async def dispatch_pending(
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Retry delivery for this user's pending/failed notifications.

    Delivery still obeys preferences and provider configuration; a channel that
    is turned off or unconfigured is reported as ``disabled``, never ``sent``.
    """
    return {"result": await delivery_service.dispatch_for_user(db, user.id, limit)}
