"""OAuth token lifecycle and signed broker trade webhooks.

Two boundaries are kept explicit and patchable:

* ``_refresh_token`` performs the provider refresh grant. Tokens are decrypted
  only inside :func:`refresh_if_needed`, immediately before the call, and the
  new values are written back as ciphertext.
* ``ingest_webhook`` refuses anything that is not signed with the broker's
  configured secret, bound to a connected link, and a trade in a verified
  provider status. Browser sessions are irrelevant here — a webhook has no
  cookie, and possession of the secret is the authorization.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth import AuthUser
from app.models.modules import Broker, BrokerAccount, BrokerWebhookEvent
from app.services import crypto
from app.services.audit import record
from app.services.brokers import BrokerError, _oauth_client_configured, record_trade

logger = logging.getLogger("nse_platform.broker_sync")

REFRESH_MARGIN_SECONDS = 300
LOCK_STALE_SECONDS = 60
WEBHOOK_VALID_STATUSES = {"executed", "filled", "complete", "completed", "settled", "traded"}


# --------------------------------------------------------------------------- #
# Token refresh
# --------------------------------------------------------------------------- #
async def _refresh_token(broker: Broker, refresh_token: str) -> dict:
    """Provider refresh grant. Patched in tests; one call per serialised refresh."""
    if not broker.oauth_token_url or not _oauth_client_configured(broker):
        raise BrokerError("Token refresh is not configured for this broker.", 503)
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            broker.oauth_token_url,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": settings.BROKER_OAUTH_CLIENT_ID,
                "client_secret": settings.BROKER_OAUTH_CLIENT_SECRET,
            },
            headers={"Accept": "application/json"},
        )
    if response.status_code in (400, 401, 403):
        raise BrokerError("The broker rejected the refresh token; reconnect required.", 401)
    if response.status_code >= 400:
        raise BrokerError("The broker token endpoint failed.", 502)
    payload = response.json()
    if not payload.get("access_token"):
        raise BrokerError("The broker refresh response contained no access token.", 502)
    return payload


async def refresh_if_needed(
    db: AsyncSession,
    link: BrokerAccount,
    broker: Broker | None = None,
    *,
    force: bool = False,
) -> BrokerAccount:
    """Refresh an access token shortly before it expires.

    A row lock serialises concurrent refreshes: the second caller re-reads the
    row after the first commits, sees the new expiry, and does not call the
    provider again. Failures set the connection to ``expired`` (reconnect) or
    keep a retryable ``last_error`` — the frontend only ever sees status.
    """
    broker = broker or await db.get(Broker, link.broker_id)
    if broker is None:
        raise BrokerError("Broker not found", 404)
    if link.status == "revoked":
        raise BrokerError("This account is disconnected. Reconnect it first.", 409)
    if link.status not in ("connected", "expired"):
        return link

    now = datetime.utcnow()
    due = (
        force
        or link.token_expires_at is None
        or link.token_expires_at <= now + timedelta(seconds=REFRESH_MARGIN_SECONDS)
    )
    if not due and link.status == "connected":
        return link

    locked = (
        await db.execute(select(BrokerAccount).where(BrokerAccount.id == link.id).with_for_update())
    ).scalar_one()
    now = datetime.utcnow()
    if (
        not force
        and locked.status == "connected"
        and locked.token_expires_at is not None
        and locked.token_expires_at > now + timedelta(seconds=REFRESH_MARGIN_SECONDS)
    ):
        return locked

    if not locked.refresh_token_enc:
        locked.status = "expired"
        locked.last_health_status = "expired"
        locked.last_error = "No refresh token is stored; the user must reconnect."
        record(db, None, "broker.refresh_unavailable", "broker_account", locked.id, {})
        await db.commit()
        return locked
    if not _oauth_client_configured(broker):
        raise BrokerError("Token refresh is not configured for this broker.", 503)

    try:
        refresh_plain = crypto.decrypt_secret(locked.refresh_token_enc)
    except crypto.VaultError:
        locked.status = "expired"
        locked.last_error = "Stored credentials could not be decrypted; reconnect required."
        record(db, None, "broker.refresh_failed", "broker_account", locked.id,
               {"reason": "decrypt_failed"})
        await db.commit()
        return locked

    locked.refresh_locked_at = now
    locked.refresh_attempts = (locked.refresh_attempts or 0) + 1
    try:
        payload = await _refresh_token(broker, refresh_plain)
    except BrokerError as exc:
        locked.refresh_locked_at = None
        locked.last_refresh_at = now
        if exc.status_code == 401:
            locked.status = "expired"
            locked.last_health_status = "expired"
            locked.last_error = "The broker revoked the authorization; reconnect the account."
        else:
            locked.last_error = exc.message[:300]
        record(db, None, "broker.refresh_failed", "broker_account", locked.id,
               {"status": locked.status, "error": exc.message[:120]})
        await db.commit()
        raise
    except Exception as exc:  # noqa: BLE001 - never log payload/token detail
        logger.warning("Broker token refresh failed: %s", type(exc).__name__)
        locked.refresh_locked_at = None
        locked.last_refresh_at = now
        locked.last_error = "Token refresh failed; it will be retried."
        record(db, None, "broker.refresh_failed", "broker_account", locked.id,
               {"error": type(exc).__name__})
        await db.commit()
        raise BrokerError("Could not reach the broker token endpoint.", 502) from None

    try:
        locked.access_token_enc = crypto.encrypt_secret(payload["access_token"])
        if payload.get("refresh_token"):
            locked.refresh_token_enc = crypto.encrypt_secret(payload["refresh_token"])
    except crypto.VaultError as exc:
        locked.refresh_locked_at = None
        await db.commit()
        raise BrokerError(str(exc), 503) from None

    expires_in = payload.get("expires_in")
    locked.token_expires_at = now + timedelta(seconds=int(expires_in)) if expires_in else None
    locked.status = "connected"
    locked.last_health_status = "ok"
    locked.last_health_at = now
    locked.last_refresh_at = now
    locked.refresh_locked_at = None
    locked.last_error = None
    record(db, None, "broker.token_refreshed", "broker_account", locked.id,
           {"expires_in": expires_in})
    await db.commit()
    await db.refresh(locked)
    return locked


# --------------------------------------------------------------------------- #
# Signed trade webhooks
# --------------------------------------------------------------------------- #
def sign_webhook(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 over ``timestamp + "." + raw_body``."""
    return hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def verify_webhook_signature(secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    if not secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs(int(datetime.utcnow().timestamp()) - ts) > settings.BROKER_WEBHOOK_MAX_SKEW_SECONDS:
        return False
    supplied = signature.strip()
    if supplied.startswith("sha256="):
        supplied = supplied[len("sha256="):]
    return hmac.compare_digest(sign_webhook(secret, timestamp, body), supplied)


async def set_webhook_secret(
    db: AsyncSession, admin: AuthUser, broker_id: int, secret: str | None
) -> Broker:
    broker = await db.get(Broker, broker_id)
    if broker is None:
        raise BrokerError("Broker not found", 404)
    clean = (secret or "").strip()
    if clean and len(clean) < 16:
        raise BrokerError("A webhook secret must be at least 16 characters.", 400)
    if not clean:
        broker.webhook_configured = False
        broker.webhook_secret_enc = None
        record(db, admin, "broker.webhook_disabled", "broker", broker.id, {})
        await db.commit()
        await db.refresh(broker)
        return broker
    try:
        broker.webhook_secret_enc = crypto.encrypt_secret(clean)
    except crypto.VaultError as exc:
        raise BrokerError(str(exc), 503) from None
    broker.webhook_configured = True
    record(db, admin, "broker.webhook_configured", "broker", broker.id, {})
    await db.commit()
    await db.refresh(broker)
    return broker


def _normalize_trade(raw: dict) -> tuple[dict | None, str | None]:
    if not isinstance(raw, dict):
        return None, "trade is not an object"
    ext_id = str(raw.get("external_trade_id") or raw.get("trade_id") or "").strip()
    if not ext_id or len(ext_id) > 120:
        return None, "missing external_trade_id"
    status = str(raw.get("status") or "").strip().lower()
    if status not in WEBHOOK_VALID_STATUSES:
        return None, f"trade {ext_id} is not in a verified status ({status or 'missing'})"
    symbol = str(raw.get("symbol") or "").strip().upper()[:40]
    if not symbol:
        return None, f"trade {ext_id} has no symbol"
    side = str(raw.get("side") or "BUY").strip().upper()
    if side not in ("BUY", "SELL"):
        return None, f"trade {ext_id} has an invalid side"
    try:
        quantity = int(raw.get("quantity") or 0)
        brokerage = int(raw.get("brokerage_paise") or 0)
        price = float(raw.get("price") or 0)
    except (TypeError, ValueError):
        return None, f"trade {ext_id} has non-numeric fields"
    if quantity < 0 or brokerage < 0 or price < 0:
        return None, f"trade {ext_id} has a negative field"
    try:
        executed_at = datetime.fromisoformat(str(raw.get("executed_at")).replace("Z", "+00:00"))
        if executed_at.tzinfo is not None:
            executed_at = executed_at.astimezone(tz=None).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None, f"trade {ext_id} has an invalid executed_at"
    return {
        "external_trade_id": ext_id,
        "symbol": symbol,
        "side": side,
        "quantity": quantity,
        "price": price,
        "brokerage_paise": brokerage,
        "executed_at": executed_at,
    }, None


async def ingest_webhook(
    db: AsyncSession,
    broker_code: str,
    raw_body: bytes,
    signature: str | None,
    timestamp: str | None,
) -> dict:
    """Verify and ingest one signed broker trade event.

    Duplicate events are acknowledged with zero writes; duplicate trades within
    an event are counted, not re-attributed. Nothing is credited unless the
    trade row was accepted and cashback is enabled.
    """
    broker = (
        await db.execute(select(Broker).where(Broker.code == broker_code))
    ).scalar_one_or_none()
    if broker is None:
        raise BrokerError("Unknown broker.", 404)
    if not broker.enabled or broker.maintenance:
        raise BrokerError("This broker integration is disabled.", 503)
    if not broker.webhook_configured or not broker.webhook_secret_enc:
        raise BrokerError("Trade webhooks are not configured for this broker.", 503)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BrokerError("Malformed webhook body.", 400) from None
    if not isinstance(payload, dict):
        raise BrokerError("Malformed webhook body.", 400)

    account_ref = str(payload.get("account_ref") or "").strip()
    event_id = str(payload.get("event_id") or "").strip()
    trades = payload.get("trades")
    if not account_ref or not event_id or not isinstance(trades, list) or not trades:
        raise BrokerError("event_id, account_ref and a non-empty trades list are required.", 400)
    if len(event_id) > 120 or len(account_ref) > 120 or len(trades) > 500:
        raise BrokerError("Webhook payload is too large.", 400)

    link = (
        await db.execute(
            select(BrokerAccount).where(
                BrokerAccount.broker_id == broker.id,
                BrokerAccount.external_account_ref == account_ref,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise BrokerError("No linked account matches this webhook.", 404)

    try:
        secret = crypto.decrypt_secret(broker.webhook_secret_enc)
    except crypto.VaultError:
        raise BrokerError("The webhook secret cannot be decrypted; reconfigure it.", 503) from None
    if not verify_webhook_signature(secret, timestamp or "", raw_body, signature or ""):
        raise BrokerError("Invalid webhook signature.", 401)

    existing = (
        await db.execute(
            select(BrokerWebhookEvent).where(
                BrokerWebhookEvent.broker_id == broker.id,
                BrokerWebhookEvent.event_id == event_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        await db.commit()
        return {
            "event_id": event_id,
            "duplicate_event": True,
            "accepted": 0,
            "duplicates": existing.duplicates,
            "rejected": [],
        }

    if link.status != "connected":
        raise BrokerError(
            "The broker account is not verified as connected; trades are not accepted.", 409
        )

    event = BrokerWebhookEvent(
        broker_id=broker.id, event_id=event_id, account_ref=account_ref, status="processing"
    )
    db.add(event)
    await db.flush()

    accepted = duplicates = 0
    rejected: list[dict] = []
    for raw in trades:
        normalized, problem = _normalize_trade(raw)
        if problem:
            rejected.append(
                {"external_trade_id": str(raw.get("external_trade_id") or ""), "reason": problem}
            )
            continue
        trade, created = await record_trade(
            db,
            broker_account_id=link.id,
            user_id=link.user_id,
            external_trade_id=normalized["external_trade_id"],
            symbol=normalized["symbol"],
            side=normalized["side"],
            quantity=normalized["quantity"],
            price=normalized["price"],
            brokerage_paise=normalized["brokerage_paise"],
            executed_at=normalized["executed_at"],
            source="webhook",
        )
        if not created:
            duplicates += 1
            continue
        accepted += 1
        try:
            from app.services.cashback import CashbackError, accrue_for_trade

            await accrue_for_trade(db, trade)
        except CashbackError as exc:
            rejected.append(
                {"external_trade_id": normalized["external_trade_id"], "reason": exc.message}
            )

    now = datetime.utcnow()
    event.accepted = accepted
    event.duplicates = duplicates
    event.rejected = len(rejected)
    event.status = "processed" if not rejected else "partial"
    event.detail = {"rejected": rejected[:20]} if rejected else None
    link.last_sync_at = now
    link.last_sync_status = "ok" if not rejected else "partial"
    link.last_sync_error = None
    record(db, None, "broker.webhook_processed", "broker_account", link.id,
           {"event_id": event_id, "accepted": accepted, "duplicates": duplicates,
            "rejected": len(rejected)})
    await db.commit()

    return {
        "event_id": event_id,
        "duplicate_event": False,
        "accepted": accepted,
        "duplicates": duplicates,
        "rejected": rejected,
    }
