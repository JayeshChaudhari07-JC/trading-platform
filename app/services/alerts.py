"""Alert evaluation helpers.

Automatic delivery (email/push) is NOT implemented and requires an external
provider (SMTP is partially supported via app.services.mailer). This module
only evaluates stored alert conditions against a price and marks them
triggered, in-app. Delivery is reported as unavailable.
"""
from __future__ import annotations

import logging
from datetime import datetime
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alert import Alert

logger = logging.getLogger("nse_platform.alerts")


async def evaluate_alerts_for_symbol(db: AsyncSession, symbol: str, price: float) -> int:
    """Evaluate enabled alerts for a symbol against the given price.

    Marks matching alerts as triggered (triggered=True, triggered_at=now,
    last_value=price). Returns the number of alerts triggered.
    """
    if price is None:
        return 0
    result = await db.execute(
        select(Alert).where(Alert.symbol == symbol, Alert.enabled == True)  # noqa: E712
    )
    alerts = result.scalars().all()
    triggered_count = 0
    now = datetime.utcnow()
    for alert in alerts:
        match = False
        if alert.condition == "above" and alert.threshold is not None and price >= alert.threshold:
            match = True
        elif alert.condition == "below" and alert.threshold is not None and price <= alert.threshold:
            match = True
        elif alert.condition == "cross" and alert.threshold is not None:
            if alert.last_value is not None:
                if (alert.last_value < alert.threshold <= price) or (alert.last_value > alert.threshold >= price):
                    match = True
        alert.last_value = price
        if match and not alert.triggered:
            alert.triggered = True
            alert.triggered_at = now
            triggered_count += 1
            if alert.user_id is not None:
                from app.services import notifications

                await notifications.create(
                    db,
                    user_id=alert.user_id,
                    title=f"{alert.symbol} {alert.condition} {alert.threshold:g}",
                    body=f"Price alert triggered at {price:g}.",
                    kind="alert",
                    dedupe_key=f"alert:{alert.id}:{now:%Y%m%d%H%M}",
                    alert_id=alert.id,
                )
        elif not match:
            # reset triggered state when condition no longer holds
            alert.triggered = False
            alert.triggered_at = None
    await db.commit()
    return triggered_count
