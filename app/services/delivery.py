"""Email and push delivery adapters.

Both channels are optional and report one of four honest states per message:
``delivered``, ``failed``, ``disabled`` (user turned it off) or ``disabled``
(the deployment has no provider). In-app delivery never depends on either.

Nothing here logs a secret, a message body or a provider response. Errors are
recorded as their exception type only. Sending is idempotent at the notification
level: a message either has a final state or is retried a bounded number of
times, and a repeat dispatch of a delivered channel does nothing.
"""
from __future__ import annotations

import logging
import smtplib
from datetime import datetime
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.modules import Notification, NotificationPreference
from app.models.user import User

logger = logging.getLogger("nse_platform.delivery")

MAX_ATTEMPTS = 3


def email_configured() -> bool:
    return bool(settings.SMTP_HOST)


def push_configured() -> bool:
    return bool(settings.PUSH_PROVIDER and settings.PUSH_API_KEY and settings.PUSH_ENDPOINT)


def email_sender_configured() -> bool:
    return email_configured()


def _smtp_send(to_email: str, subject: str, body: str) -> None:
    """SMTP adapter. Patched in tests; never called without configuration."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.MAIL_FROM
    message["To"] = to_email
    message.set_content(body)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
        smtp.ehlo()
        if settings.SMTP_USE_TLS:
            smtp.starttls()
            smtp.ehlo()
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
        smtp.send_message(message)


def _http_push(user_id: int, title: str, body: str) -> None:
    """Push adapter (generic HTTPS endpoint). Patched in tests."""
    response = httpx.post(
        settings.PUSH_ENDPOINT,
        json={"user_id": user_id, "title": title, "body": body},
        headers={"Authorization": f"Bearer {settings.PUSH_API_KEY}"},
        timeout=10.0,
    )
    if response.status_code >= 400:
        raise RuntimeError("push provider rejected the message")


async def get_preferences(db: AsyncSession, user_id: int) -> dict:
    row = (
        await db.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == user_id)
        )
    ).scalar_one_or_none()
    if row is None:
        return {
            "in_app": True, "email": True, "push": True,
            "alert_enabled": True, "cashback_enabled": True, "referral_enabled": True,
            "withdrawal_enabled": True, "dispute_enabled": True,
        }
    return {
        "in_app": row.in_app,
        "email": row.email,
        "push": row.push,
        "alert_enabled": row.alert_enabled,
        "cashback_enabled": row.cashback_enabled,
        "referral_enabled": row.referral_enabled,
        "withdrawal_enabled": row.withdrawal_enabled,
        "dispute_enabled": row.dispute_enabled,
    }


def category_enabled(prefs: dict, kind: str) -> bool:
    mapping = {
        "alert": "alert_enabled",
        "cashback": "cashback_enabled",
        "referral": "referral_enabled",
        "commission": "referral_enabled",
        "withdrawal": "withdrawal_enabled",
        "dispute": "dispute_enabled",
    }
    key = mapping.get(kind, "alert_enabled")
    return bool(prefs.get(key, True))


async def update_preferences(db: AsyncSession, user_id: int, changes: dict) -> dict:
    allowed = {
        "in_app", "email", "push", "alert_enabled", "cashback_enabled",
        "referral_enabled", "withdrawal_enabled", "dispute_enabled",
    }
    row = (
        await db.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == user_id)
        )
    ).scalar_one_or_none()
    if row is None:
        row = NotificationPreference(user_id=user_id)
        db.add(row)
    for key, value in (changes or {}).items():
        if key in allowed and isinstance(value, bool):
            setattr(row, key, value)
    await db.commit()
    await db.refresh(row)
    return await get_preferences(db, user_id)


async def dispatch_notification(
    db: AsyncSession, notification: Notification, user: User, prefs: dict
) -> dict:
    """Best-effort delivery of the channels a user allows.

    Returns per-channel states. Already-final channels are left untouched, so a
    retry cannot send the same email or push twice.
    """
    result = {
        "email": notification.email_status,
        "push": notification.push_status,
    }
    if not category_enabled(prefs, notification.kind):
        notification.email_status = "disabled"
        notification.push_status = "disabled"
        await db.commit()
        return {"email": "disabled", "push": "disabled", "reason": "category"}

    notification.dispatch_attempts = (notification.dispatch_attempts or 0) + 1
    now = datetime.utcnow()

    if notification.email_status in ("pending", "failed"):
        if not prefs.get("email", True):
            notification.email_status = "disabled"
            notification.email_error = None
        elif not email_configured():
            notification.email_status = "disabled"
            notification.email_error = None
        else:
            try:
                _smtp_send(
                    user.email,
                    notification.title,
                    notification.body or notification.title,
                )
                notification.email_status = "delivered"
                notification.email_error = None
            except Exception as exc:  # noqa: BLE001 - type only, never content
                logger.warning("Email delivery failed: %s", type(exc).__name__)
                notification.email_status = (
                    "failed" if notification.dispatch_attempts < MAX_ATTEMPTS else "failed"
                )
                notification.email_error = type(exc).__name__[:200]

    if notification.push_status in ("pending", "failed"):
        if not prefs.get("push", True):
            notification.push_status = "disabled"
            notification.push_error = None
        elif not push_configured():
            notification.push_status = "disabled"
            notification.push_error = None
        else:
            try:
                _http_push(notification.user_id, notification.title, notification.body or "")
                notification.push_status = "delivered"
                notification.push_error = None
            except Exception as exc:  # noqa: BLE001
                logger.warning("Push delivery failed: %s", type(exc).__name__)
                notification.push_status = "failed"
                notification.push_error = type(exc).__name__[:200]

    if "delivered" in (notification.email_status, notification.push_status):
        notification.delivered_at = now
    await db.commit()
    result = {"email": notification.email_status, "push": notification.push_status}
    return result


async def dispatch_for_user(
    db: AsyncSession, user_id: int, limit: int = 20
) -> dict:
    user = await db.get(User, user_id)
    if user is None:
        return {"attempted": 0, "delivered": 0, "failed": 0, "disabled": 0}
    prefs = await get_preferences(db, user_id)
    rows = list(
        (
            await db.execute(
                select(Notification)
                .where(
                    Notification.user_id == user_id,
                    (
                        Notification.email_status.in_(("pending", "failed"))
                        | Notification.push_status.in_(("pending", "failed"))
                    ),
                )
                .order_by(Notification.id.desc())
                .limit(max(1, min(limit, 100)))
            )
        ).scalars().all()
    )
    counts = {"attempted": 0, "delivered": 0, "failed": 0, "disabled": 0}
    for row in rows:
        if row.dispatch_attempts >= MAX_ATTEMPTS:
            continue
        states = await dispatch_notification(db, row, user, prefs)
        counts["attempted"] += 1
        for state in states.values():
            if state in counts:
                counts[state] += 1
    return counts
