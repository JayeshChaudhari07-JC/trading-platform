"""Broker catalogue, linking, consent and credential lifecycle.

Honest capability model
-----------------------
A catalogue row is **not** a connection. Linking is only possible when:

1. the broker is enabled and not in maintenance;
2. the broker's integration type is marked configured by an administrator;
3. the deployment environment actually holds the OAuth client (or API-key
   issuer) for that broker.

Until all three are true, ``/link/start`` answers 503 with the missing
dependency named. Nothing is ever marked ``connected`` without a real token
exchange against the broker's token endpoint.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth import AuthUser
from app.models.modules import Broker, BrokerAccount, BrokerLinkState, BrokerTrade
from app.services import crypto
from app.services.audit import record

logger = logging.getLogger("nse_platform.brokers")

LINK_STATE_TTL_SECONDS = 600

CATALOGUE = [
    {
        "code": "zerodha",
        "name": "Zerodha Kite Connect",
        "category": "discount",
        "description": "Kite Connect is Zerodha's developer API. Linking uses OAuth with scoped access tokens.",
        "website": "https://kite.trade/",
        "auth_type": "oauth",
        "oauth_authorize_url": "https://kite.zerodha.com/connect/login",
        "oauth_token_url": "https://api.kite.trade/session/token",
        "api_base_url": "https://api.kite.trade",
        "markets": ["NSE", "BSE", "MCX"],
        "capabilities": ["holdings", "positions", "order_history", "trade_history"],
    },
    {
        "code": "upstox",
        "name": "Upstox Pro API",
        "category": "discount",
        "description": "Upstox uses an OAuth 2.0 authorisation-code flow with a short-lived access token and refresh token.",
        "website": "https://upstox.com/developer/api-documentation/",
        "auth_type": "oauth",
        "oauth_authorize_url": "https://api.upstox.com/v2/login/authorization/dialog",
        "oauth_token_url": "https://api.upstox.com/v2/login/authorization/token",
        "api_base_url": "https://api.upstox.com/v2",
        "markets": ["NSE", "BSE", "MCX"],
        "capabilities": ["holdings", "positions", "order_history", "trade_history"],
    },
    {
        "code": "angelone",
        "name": "Angel One SmartAPI",
        "category": "full_service",
        "description": "SmartAPI issues per-user API keys validated by TOTP login. Requires the broker's API-key issuer.",
        "website": "https://smartapi.angelone.in/",
        "auth_type": "api_key",
        "oauth_authorize_url": None,
        "oauth_token_url": None,
        "api_base_url": "https://apiconnect.angelone.in",
        "markets": ["NSE", "BSE", "MCX"],
        "capabilities": ["holdings", "positions", "order_history"],
    },
    {
        "code": "dhan",
        "name": "Dhan API",
        "category": "discount",
        "description": "Dhan issues user access tokens through its developer portal; linking is API-key based.",
        "website": "https://dhanhq.co/docs/v2/",
        "auth_type": "api_key",
        "oauth_authorize_url": None,
        "oauth_token_url": None,
        "api_base_url": "https://api.dhan.co/v2",
        "markets": ["NSE", "BSE"],
        "capabilities": ["holdings", "positions", "trade_history"],
    },
    {
        "code": "icici",
        "name": "ICICI Direct Breeze",
        "category": "full_service",
        "description": "Breeze Connect uses OAuth with per-app API keys and a daily session token.",
        "website": "https://api.icicidirect.com/breezeapi/",
        "auth_type": "oauth",
        "oauth_authorize_url": "https://api.icicidirect.com/apiuser/login",
        "oauth_token_url": "https://api.icicidirect.com/breezeapi/api/v1/customerdetails",
        "api_base_url": "https://api.icicidirect.com/breezeapi/api/v1",
        "markets": ["NSE", "BSE"],
        "capabilities": ["holdings", "positions", "order_history"],
    },
    {
        "code": "groww",
        "name": "Groww Trading API",
        "category": "discount",
        "description": "Groww's partner API requires an approved partner agreement; access is not self-service.",
        "website": "https://groww.in/",
        "auth_type": "oauth",
        "oauth_authorize_url": None,
        "oauth_token_url": None,
        "api_base_url": None,
        "markets": ["NSE", "BSE"],
        "capabilities": ["holdings", "positions"],
    },
]


class BrokerError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def ensure_catalogue(db: AsyncSession) -> None:
    """Idempotently seed the registry. Never overwrites operator changes."""
    existing = {b.code for b in (await db.execute(select(Broker))).scalars().all()}
    added = False
    for item in CATALOGUE:
        if item["code"] in existing:
            continue
        db.add(Broker(**item, enabled=False, maintenance=False))
        added = True
    if added:
        await db.commit()


def _oauth_client_configured(broker: Broker) -> bool:
    return bool(
        broker.oauth_configured
        and settings.BROKER_OAUTH_CLIENT_ID
        and settings.BROKER_OAUTH_CLIENT_SECRET
    )


def _api_client_configured(broker: Broker) -> bool:
    return bool(broker.api_key_configured)


def availability(broker: Broker) -> tuple[bool, str]:
    """Return ``(linkable, reason)`` with the exact missing dependency."""
    if not broker.enabled:
        return False, "This broker is disabled by the operator."
    if broker.maintenance:
        return False, "This broker integration is in maintenance."
    if broker.auth_type == "oauth" and not _oauth_client_configured(broker):
        return False, (
            "OAuth client credentials are not configured for this broker. "
            "Set BROKER_OAUTH_CLIENT_ID and BROKER_OAUTH_CLIENT_SECRET and mark the "
            "broker configured in admin broker management."
        )
    if broker.auth_type == "api_key" and not _api_client_configured(broker):
        return False, (
            "API-key verification is not configured for this broker. The broker's "
            "API-key issuer must be provisioned before accounts can be linked."
        )
    return True, ""


def public_broker(b: Broker) -> dict:
    linkable, reason = availability(b)
    return {
        "id": b.id,
        "code": b.code,
        "name": b.name,
        "category": b.category,
        "description": b.description,
        "website": b.website,
        "auth_type": b.auth_type,
        "markets": b.markets or [],
        "capabilities": b.capabilities or [],
        "enabled": b.enabled,
        "maintenance": b.maintenance,
        "oauth_configured": bool(b.oauth_configured),
        "api_key_configured": bool(b.api_key_configured),
        "webhook_configured": bool(b.webhook_configured),
        "linkable": linkable,
        "blocked_reason": reason or None,
    }


def public_link(link: BrokerAccount, broker: Broker | None = None) -> dict:
    """Link representation with no token material whatsoever."""
    return {
        "id": link.id,
        "broker_id": link.broker_id,
        "broker_code": broker.code if broker else None,
        "broker_name": broker.name if broker else None,
        "status": link.status,
        "account_ref": link.external_account_ref,
        "scopes": link.scopes,
        "consent_version": link.consent_version,
        "consent_at": link.consent_at.isoformat() if link.consent_at else None,
        "token_expires_at": link.token_expires_at.isoformat() if link.token_expires_at else None,
        "has_credentials": bool(link.access_token_enc or link.refresh_token_enc),
        "last_health_at": link.last_health_at.isoformat() if link.last_health_at else None,
        "last_health_status": link.last_health_status,
        "last_error": link.last_error,
        "token_valid": bool(
            link.access_token_enc
            and (link.token_expires_at is None or link.token_expires_at > datetime.utcnow())
        ) if link.status == "connected" else False,
        "last_refresh_at": link.last_refresh_at.isoformat() if link.last_refresh_at else None,
        "last_sync_at": link.last_sync_at.isoformat() if link.last_sync_at else None,
        "last_sync_status": link.last_sync_status,
        "last_sync_error": link.last_sync_error,
        "created_at": link.created_at.isoformat() if link.created_at else None,
    }


async def list_brokers(db: AsyncSession) -> list[Broker]:
    await ensure_catalogue(db)
    result = await db.execute(select(Broker).order_by(Broker.name))
    return list(result.scalars().all())


async def get_broker(db: AsyncSession, broker_id: int) -> Broker:
    broker = await db.get(Broker, broker_id)
    if broker is None:
        raise BrokerError("Broker not found", 404)
    return broker


async def get_broker_by_code(db: AsyncSession, code: str) -> Broker:
    broker = (
        await db.execute(select(Broker).where(Broker.code == code))
    ).scalar_one_or_none()
    if broker is None:
        raise BrokerError("Broker not found", 404)
    return broker


async def list_links(db: AsyncSession, user_id: int) -> list[tuple[BrokerAccount, Broker]]:
    rows = (
        await db.execute(
            select(BrokerAccount, Broker)
            .join(Broker, Broker.id == BrokerAccount.broker_id)
            .where(BrokerAccount.user_id == user_id)
            .order_by(BrokerAccount.id)
        )
    ).all()
    return [(link, broker) for link, broker in rows]


async def owned_link(db: AsyncSession, link_id: int, user_id: int) -> tuple[BrokerAccount, Broker]:
    row = (
        await db.execute(
            select(BrokerAccount, Broker)
            .join(Broker, Broker.id == BrokerAccount.broker_id)
            .where(BrokerAccount.id == link_id, BrokerAccount.user_id == user_id)
        )
    ).first()
    if row is None:
        raise BrokerError("Linked account not found", 404)
    return row[0], row[1]


async def start_oauth(
    db: AsyncSession, user: AuthUser, broker_id: int, redirect_uri: str
) -> str:
    broker = await get_broker(db, broker_id)
    ok, reason = availability(broker)
    if not ok:
        raise BrokerError(reason, 503 if broker.enabled else 409)
    if broker.auth_type != "oauth":
        raise BrokerError("This broker does not use an OAuth flow.", 400)

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).decode().rstrip("=")
    db.add(
        BrokerLinkState(
            state=state,
            user_id=user.id,
            broker_id=broker.id,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            expires_at=datetime.utcnow() + timedelta(seconds=LINK_STATE_TTL_SECONDS),
        )
    )
    record(db, user, "broker.link_started", "broker", broker.id, {"mode": "oauth"})
    await db.commit()

    params = {
        "client_id": settings.BROKER_OAUTH_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{broker.oauth_authorize_url}?{urlencode(params)}"


async def start_api_key(
    db: AsyncSession, user: AuthUser, broker_id: int, api_key: str, api_secret: str
) -> dict:
    """Store API-key credentials encrypted, never as plaintext.

    The resulting link is ``pending_verification`` — it is *not* a connected
    account until a broker-specific health client confirms it, which this build
    does not ship. Connected status is therefore never fabricated here.
    """
    broker = await get_broker(db, broker_id)
    ok, reason = availability(broker)
    if not ok:
        raise BrokerError(reason, 503 if broker.enabled else 409)
    if broker.auth_type != "api_key":
        raise BrokerError("This broker does not use API-key linking.", 400)
    if not api_key.strip() or not api_secret.strip():
        raise BrokerError("An API key and secret are required.")

    try:
        access_enc = crypto.encrypt_secret(api_key.strip())
        refresh_enc = crypto.encrypt_secret(api_secret.strip())
    except crypto.VaultError as exc:
        raise BrokerError(str(exc), 503) from None

    link = (
        await db.execute(
            select(BrokerAccount).where(
                BrokerAccount.user_id == user.id, BrokerAccount.broker_id == broker.id
            )
        )
    ).scalar_one_or_none()
    if link is None:
        link = BrokerAccount(user_id=user.id, broker_id=broker.id)
        db.add(link)
    link.status = "pending_verification"
    link.access_token_enc = access_enc
    link.refresh_token_enc = refresh_enc
    link.external_account_ref = crypto.mask(api_key.strip())
    link.token_expires_at = None
    link.consent_version = "2026-12"
    link.consent_at = datetime.utcnow()
    link.last_health_status = "unverified"
    link.last_error = None
    record(db, user, "broker.link_pending", "broker", broker.id, {"mode": "api_key"})
    await db.commit()
    await db.refresh(link)
    return public_link(link, broker)


async def _exchange_code(broker: Broker, code: str, redirect_uri: str, verifier: str) -> dict:
    """Exchange an authorisation code at the broker's token endpoint.

    Split out so a deployment can substitute a broker-specific client. It is
    never called when the OAuth client is unconfigured.
    """
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            broker.oauth_token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": settings.BROKER_OAUTH_CLIENT_ID,
                "client_secret": settings.BROKER_OAUTH_CLIENT_SECRET,
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
        )
    if response.status_code >= 400:
        raise BrokerError("The broker rejected the authorization code.", 502)
    payload = response.json()
    if not payload.get("access_token"):
        raise BrokerError("The broker response contained no access token.", 502)
    return payload


async def complete_oauth(
    db: AsyncSession, user: AuthUser, state: str, code: str
) -> dict:
    now = datetime.utcnow()
    row = (
        await db.execute(select(BrokerLinkState).where(BrokerLinkState.state == state))
    ).scalar_one_or_none()
    if row is None or row.user_id != user.id:
        raise BrokerError("This link request is invalid. Start the link again.", 400)
    if row.used_at is not None:
        raise BrokerError("This link request was already used.", 400)
    if row.expires_at <= now:
        raise BrokerError("This link request expired. Start the link again.", 400)
    if not code:
        raise BrokerError("The broker did not return an authorization code.", 400)

    broker = await get_broker(db, row.broker_id)
    ok, reason = availability(broker)
    if not ok:
        raise BrokerError(reason, 503)

    try:
        payload = await _exchange_code(
            broker, code, row.redirect_uri or "", row.code_verifier or ""
        )
    except BrokerError:
        row.used_at = now
        await db.commit()
        raise
    except Exception as exc:  # noqa: BLE001 — network failures must not leak detail
        logger.warning("Broker token exchange failed: %s", exc)
        row.used_at = now
        await db.commit()
        raise BrokerError("Could not reach the broker token endpoint.", 502) from None

    try:
        access_enc = crypto.encrypt_secret(payload["access_token"])
        refresh_enc = (
            crypto.encrypt_secret(payload["refresh_token"])
            if payload.get("refresh_token")
            else None
        )
    except crypto.VaultError as exc:
        row.used_at = now
        await db.commit()
        raise BrokerError(str(exc), 503) from None

    link = (
        await db.execute(
            select(BrokerAccount).where(
                BrokerAccount.user_id == user.id, BrokerAccount.broker_id == broker.id
            )
        )
    ).scalar_one_or_none()
    if link is None:
        link = BrokerAccount(user_id=user.id, broker_id=broker.id)
        db.add(link)

    expires_in = payload.get("expires_in")
    link.status = "connected"
    link.access_token_enc = access_enc
    link.refresh_token_enc = refresh_enc
    link.token_expires_at = (
        now + timedelta(seconds=int(expires_in)) if expires_in else None
    )
    link.external_account_ref = payload.get("user_id") or payload.get("account_id")
    link.scopes = payload.get("scope")
    link.consent_version = "2026-12"
    link.consent_at = link.consent_at or now
    link.last_health_at = now
    link.last_health_status = "ok"
    link.last_error = None
    row.used_at = now
    record(
        db,
        user,
        "broker.linked",
        "broker_account",
        None,
        {"broker": broker.code, "consent_version": link.consent_version},
    )
    await db.commit()
    await db.refresh(link)
    return public_link(link, broker)


async def revoke(db: AsyncSession, user: AuthUser, link_id: int) -> dict:
    link, broker = await owned_link(db, link_id, user.id)
    had_credentials = bool(link.access_token_enc or link.refresh_token_enc)
    link.status = "revoked"
    link.access_token_enc = None
    link.refresh_token_enc = None
    link.token_expires_at = None
    link.last_health_status = "revoked"
    link.last_error = None
    record(
        db,
        user,
        "broker.revoked",
        "broker_account",
        link.id,
        {"broker": broker.code, "credentials_cleared": had_credentials},
    )
    await db.commit()
    await db.refresh(link)
    return public_link(link, broker)


async def health_check(db: AsyncSession, user: AuthUser, link_id: int) -> dict:
    """Check what can be checked locally — never invent broker reachability."""
    link, broker = await owned_link(db, link_id, user.id)
    now = datetime.utcnow()
    if link.status == "revoked":
        status, note = "revoked", "This account is disconnected."
    elif link.status == "pending_verification":
        status, note = "unverified", (
            "Credentials are stored encrypted but no broker verification client is "
            "configured, so the connection cannot be confirmed."
        )
    elif link.status == "connected":
        if link.token_expires_at and link.token_expires_at <= now + timedelta(seconds=300):
            from app.services.broker_sync import refresh_if_needed

            link = await refresh_if_needed(db, link, broker)
            now = datetime.utcnow()
        if link.status == "expired":
            status, note = "expired", (
                "The broker authorization expired or was revoked. Reconnect the account."
            )
        elif link.token_expires_at and link.token_expires_at <= now:
            if link.refresh_token_enc and _oauth_client_configured(broker):
                status, note = "expired", "The access token expired and must be refreshed."
            else:
                status, note = "expired", "The access token expired and cannot be refreshed."
        else:
            status, note = "ok", "Token is present and unexpired. Live broker reachability is not probed."
    else:
        status, note = link.status, link.last_error or "No active connection."

    link.last_health_at = now
    link.last_health_status = status
    record(db, user, "broker.health_check", "broker_account", link.id, {"status": status})
    await db.commit()
    await db.refresh(link)
    return {"link": public_link(link, broker), "status": status, "detail": note}


async def record_trade(
    db: AsyncSession,
    *,
    broker_account_id: int,
    user_id: int,
    external_trade_id: str,
    symbol: str,
    brokerage_paise: int,
    executed_at: datetime,
    side: str = "BUY",
    quantity: int = 0,
    price: float = 0.0,
    source: str = "broker_api",
) -> tuple[BrokerTrade, bool]:
    """Record an external trade exactly once.

    Callers are broker sync jobs and statement imports. There is no HTTP route
    that forwards arbitrary browser input here.
    """
    existing = (
        await db.execute(
            select(BrokerTrade).where(
                BrokerTrade.broker_account_id == broker_account_id,
                BrokerTrade.external_trade_id == external_trade_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    trade = BrokerTrade(
        broker_account_id=broker_account_id,
        user_id=user_id,
        external_trade_id=external_trade_id,
        symbol=symbol,
        side=side,
        quantity=quantity,
        price=price,
        brokerage_paise=brokerage_paise,
        executed_at=executed_at,
        source=source,
    )
    db.add(trade)
    await db.flush()
    return trade, True
