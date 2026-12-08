"""Broker catalogue and per-user account linking.

Linking is only possible when the deployment has a real broker client. The
catalogue is always readable so users can see what would be supported and the
exact reason it is not linkable yet.
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.config import settings
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.modules import BrokerTrade
from app.schemas.modules import BrokerApiKeyRequest, BrokerLinkStartRequest
from app.services import broker_sync
from app.services import brokers as broker_service
from app.services.brokers import BrokerError

router = APIRouter(prefix="/api/brokers", tags=["brokers"])


def _raise(exc: BrokerError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message)


def _base_url(request: Request) -> str:
    if settings.APP_BASE_URL:
        return settings.APP_BASE_URL.rstrip("/")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


@router.post("/webhook/{broker_code}")
async def broker_webhook(
    broker_code: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Signed provider trade webhook. Authenticated by HMAC, not by a session.

    A browser cannot use this route to claim a trade: it has no webhook secret,
    and an unsigned or stale payload is rejected with 401 before any write.
    """
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(413, "Webhook payload too large")
    try:
        result = await broker_sync.ingest_webhook(
            db,
            broker_code,
            raw,
            request.headers.get("x-broker-signature"),
            request.headers.get("x-broker-timestamp"),
        )
    except BrokerError as exc:
        _raise(exc)
    return result


@router.post("/{link_id}/refresh")
async def refresh_link(
    link_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        link, broker = await broker_service.owned_link(db, link_id, user.id)
        refreshed = await broker_sync.refresh_if_needed(db, link, broker, force=True)
    except BrokerError as exc:
        _raise(exc)
    return {"link": broker_service.public_link(refreshed, broker), "refreshed": True}


@router.get("/catalog")
async def catalog(db: AsyncSession = Depends(get_db), _user: AuthUser = Depends(get_current_user)):
    rows = await broker_service.list_brokers(db)
    items = [broker_service.public_broker(b) for b in rows]
    return {
        "brokers": items,
        "providers": {
            "oauth_client_configured": bool(
                settings.BROKER_OAUTH_CLIENT_ID and settings.BROKER_OAUTH_CLIENT_SECRET
            ),
            "payout_provider_configured": bool(settings.PAYOUT_PROVIDER and settings.PAYOUT_API_KEY),
        },
        "linkable_count": sum(1 for b in items if b["linkable"]),
    }


@router.get("/links")
async def links(db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    rows = await broker_service.list_links(db, user.id)
    return {"links": [broker_service.public_link(link, broker) for link, broker in rows]}


@router.get("/trades")
async def attributed_trades(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    result = await db.execute(
        select(BrokerTrade)
        .where(BrokerTrade.user_id == user.id)
        .order_by(BrokerTrade.id.desc())
        .limit(max(1, min(limit, 300)))
    )
    rows = result.scalars().all()
    return {
        "trades": [
            {
                "id": t.id,
                "external_trade_id": t.external_trade_id,
                "symbol": t.symbol,
                "side": t.side,
                "quantity": t.quantity,
                "price": t.price,
                "brokerage_paise": t.brokerage_paise,
                "executed_at": t.executed_at.isoformat() if t.executed_at else None,
                "source": t.source,
            }
            for t in rows
        ],
        "count": len(rows),
    }


@router.post("/link/start")
async def link_start(
    payload: BrokerLinkStartRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    base = _base_url(request)
    redirect_uri = settings.BROKER_OAUTH_REDIRECT_URI or f"{base}/api/brokers/link/callback"
    try:
        url = await broker_service.start_oauth(db, user, payload.broker_id, redirect_uri)
    except BrokerError as exc:
        _raise(exc)
    return {"authorization_url": url, "redirect_uri": redirect_uri}


@router.post("/link/api-key")
async def link_api_key(
    payload: BrokerApiKeyRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        link = await broker_service.start_api_key(
            db, user, payload.broker_id, payload.api_key, payload.api_secret
        )
    except BrokerError as exc:
        _raise(exc)
    return {"link": link, "verification": "unverified"}


@router.get("/link/callback")
async def link_callback(
    request: Request,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """OAuth redirect target.

    The one-time ``state`` is the CSRF control here; it is bound to this user
    and expires in ten minutes. The browser is redirected back to the module
    page with a short status code, never with provider error text.
    """
    if error:
        return RedirectResponse("/app/broker-linking?link=denied", status_code=303)
    if not state:
        return RedirectResponse("/app/broker-linking?link=invalid_state", status_code=303)
    try:
        await broker_service.complete_oauth(db, user, state, code or "")
    except BrokerError as exc:
        code_name = "expired" if exc.status_code == 400 else "failed"
        return RedirectResponse(
            f"/app/broker-linking?link={code_name}&reason={quote(exc.message[:160])}",
            status_code=303,
        )
    return RedirectResponse("/app/broker-linking?link=connected", status_code=303)


@router.delete("/{link_id}/link")
async def unlink(
    link_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        link = await broker_service.revoke(db, user, link_id)
    except BrokerError as exc:
        _raise(exc)
    return {"unlinked": True, "link": link}


@router.post("/{link_id}/health")
async def health(
    link_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        return await broker_service.health_check(db, user, link_id)
    except BrokerError as exc:
        _raise(exc)
