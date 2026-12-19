"""External cron trigger for the market scanner.

On hosts that sleep when idle (Render free plan), the in-process scheduler
cannot wake the instance at market open. An external cron calls
``POST /api/cron/scan`` every few minutes during market hours with the header
``X-Cron-Secret: <SCAN_CRON_SECRET>``. The route is outside the browser
session check (see app/main.py) and authenticates with that shared secret.

Fails closed: when SCAN_CRON_SECRET is unset the route returns 404.
"""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Header, HTTPException

from app.config import settings
from app.services.scanner import get_market_status, run_full_scan

router = APIRouter(prefix="/api/cron", tags=["cron"])


@router.post("/scan")
async def cron_scan(x_cron_secret: str | None = Header(default=None)):
    secret = settings.SCAN_CRON_SECRET
    if not secret:
        raise HTTPException(404, "Not found")
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret, secret):
        raise HTTPException(401, "Invalid cron secret.")

    result = await run_full_scan()
    status = get_market_status()
    return {
        "scan_status": result.get("scan_status"),
        "market_session": status.get("market_session"),
        "scan_timestamp": result.get("scan_timestamp"),
        "total_scanned": result.get("total_scanned", 0),
        "signals": len(result.get("signals", [])),
        "developing_signals": len(result.get("developing_signals", [])),
    }
