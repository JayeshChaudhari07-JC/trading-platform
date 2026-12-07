"""
APScheduler job — runs the scanner every SCAN_INTERVAL_MINUTES during NSE
cash market hours (Mon-Fri, 09:15-15:30 IST). In-process, no Redis needed
at this scale.
"""
import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz

from app.config import settings
from app.services.scanner import run_full_scan
from app.db.session import AsyncSessionLocal
from app.models.user import User
from sqlalchemy import select
from app.services.mailer import email_configured
import smtplib
from email.message import EmailMessage

IST = pytz.timezone("Asia/Kolkata")
scheduler = AsyncIOScheduler(timezone=IST)
logger = logging.getLogger("nse_platform.scheduler")


def _resolved_scan_interval() -> int:
    """Validate SCAN_INTERVAL_MINUTES against the cron minute field's limits.

    ``CronTrigger(minute="*/N")`` requires 1 <= N <= 59. A value of 0 or >= 60
    (or a non-int) raises ValueError at startup, so clamp to a safe default
    instead of crashing the whole service.
    """
    raw = settings.SCAN_INTERVAL_MINUTES
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 0
    if value < 1 or value > 59:
        logger.warning(
            "SCAN_INTERVAL_MINUTES=%r is outside the supported range (1-59); "
            "falling back to 5.", raw,
        )
        return 5
    return value


async def _daily_summary_job() -> None:
    """Best-effort daily summary at market close.

    Logs a summary and, when SMTP is configured, emails each active user.
    Delivery (email) requires SMTP_* env vars; without them only the log
    line is emitted and the job is a no-op for delivery.
    """
    from app.config import settings

    logger.info("Daily summary job triggered")
    if not email_configured():
        logger.info("Daily summary: SMTP not configured; skipping email delivery.")
        return
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(select(User).where(User.is_active.is_(True)))
            users = result.scalars().all()
        for u in users:
            try:
                message = EmailMessage()
                message["Subject"] = "JAYU Terminal — daily summary"
                message["From"] = settings.MAIL_FROM
                message["To"] = u.email
                message.set_content(
                    "Daily summary for your JAYU Terminal account.\n\n"
                    "Open the dashboard for full details.\n"
                )
                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
                    smtp.ehlo()
                    if settings.SMTP_USE_TLS:
                        smtp.starttls()
                        smtp.ehlo()
                    if settings.SMTP_USERNAME:
                        smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
                    smtp.send_message(message)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Daily summary email failed for %s: %s", u.email, type(exc).__name__)
    except Exception:
        logger.exception("Daily summary job failed")


def start_scheduler():
    interval = _resolved_scan_interval()
    scheduler.add_job(
        run_full_scan,
        trigger=CronTrigger(day_of_week="mon-fri", hour="9-15", minute=f"*/{interval}", timezone=IST),
        id="market_scanner",
        replace_existing=True,
        misfire_grace_time=60,
    )
    scheduler.add_job(
        _daily_summary_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=15, minute=30, timezone=IST),
        id="daily_summary",
        replace_existing=True,
        misfire_grace_time=300,
    )
    scheduler.start()


def stop_scheduler():
    scheduler.shutdown(wait=False)
