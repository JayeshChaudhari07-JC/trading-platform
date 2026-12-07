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


def start_scheduler():
    interval = _resolved_scan_interval()
    scheduler.add_job(
        run_full_scan,
        trigger=CronTrigger(day_of_week="mon-fri", hour="9-15", minute=f"*/{interval}", timezone=IST),
        id="market_scanner",
        replace_existing=True,
        misfire_grace_time=60,
    )
    scheduler.start()


def stop_scheduler():
    scheduler.shutdown(wait=False)
