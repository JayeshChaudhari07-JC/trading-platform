"""In-app notification history.

Delivery is in-app only. Email and push require an external provider; the
interface reports honestly whether one is configured. A dedupe key makes
repeated alert evaluation idempotent, so one trigger never becomes ten rows.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.modules import Notification


def channels_status() -> dict:
    return {
        "in_app": True,
        "email": bool(settings.SMTP_HOST),
        "push": bool(settings.PUSH_PROVIDER and settings.PUSH_API_KEY),
    }


def public_notification(n: Notification) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "alert_id": n.alert_id,
        "read_at": n.read_at.isoformat() if n.read_at else None,
        "email_status": n.email_status,
        "push_status": n.push_status,
        "delivered_at": n.delivered_at.isoformat() if n.delivered_at else None,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


async def create(
    db: AsyncSession,
    *,
    user_id: int,
    title: str,
    body: str | None = None,
    kind: str = "alert",
    dedupe_key: str,
    alert_id: int | None = None,
) -> Notification | None:
    if not dedupe_key:
        return None
    # A user's channel/category preference is enforced before a row exists: a
    # disabled category must not even create an in-app notification.
    from app.services.delivery import category_enabled, get_preferences

    prefs = await get_preferences(db, user_id)
    if not prefs.get("in_app", True) or not category_enabled(prefs, kind):
        return None
    existing = (
        await db.execute(
            select(Notification).where(
                Notification.user_id == user_id, Notification.dedupe_key == dedupe_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = Notification(
        user_id=user_id,
        kind=kind,
        title=title[:160],
        body=(body or "")[:500] or None,
        alert_id=alert_id,
        dedupe_key=dedupe_key[:160],
    )
    db.add(row)
    try:
        await db.flush()
    except IntegrityError:
        # A concurrent evaluator inserted the same dedupe key first.
        await db.rollback()
        return (
            await db.execute(
                select(Notification).where(
                    Notification.user_id == user_id, Notification.dedupe_key == dedupe_key
                )
            )
        ).scalar_one_or_none()
    return row


async def list_for_user(
    db: AsyncSession, user_id: int, limit: int = 100, unread_only: bool = False
) -> list[Notification]:
    query = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    result = await db.execute(query.order_by(Notification.id.desc()).limit(max(1, min(limit, 300))))
    return list(result.scalars().all())


async def unread_count(db: AsyncSession, user_id: int) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        )
        or 0
    )


async def mark_read(db: AsyncSession, user_id: int, notification_id: int) -> bool:
    result = await db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user_id)
        .values(read_at=datetime.utcnow())
    )
    await db.commit()
    return bool(result.rowcount)


async def mark_all_read(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=datetime.utcnow())
    )
    await db.commit()
    return int(result.rowcount or 0)
