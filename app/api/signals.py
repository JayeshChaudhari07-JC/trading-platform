from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from datetime import datetime

from app.db.session import get_db
from app.models.signal import SignalHistory
from app.schemas.signal import SignalListResponse, SignalResponse, MarketStatusResponse
from app.schemas.diagnostics import DiagnosticsResponse
from app.services.scanner import (
    get_cached_scan,
    run_full_scan,
    get_market_status,
    get_cached_diagnostics,
    market_session_status,
    scan_is_stale,
    STALE_SCAN_THRESHOLD_SECONDS,
)
from app.core.websocket_manager import manager as ws_manager
from app.config import settings
from app.core.auth import (
    SESSION_COOKIE_NAME,
    is_same_origin,
)
from app.db.session import AsyncSessionLocal
from app.services.accounts import resolve_session

router = APIRouter(prefix="/api/signals", tags=["signals"])


def _scan_status_fields(cache: dict) -> dict:
    """Extract the unified scan-status contract fields from a cache/result dict."""
    import pytz
    from datetime import datetime as _dt

    IST = pytz.timezone("Asia/Kolkata")
    now = _dt.now(IST)
    ts = cache.get("scan_timestamp")
    from app.services.signal_engine import is_market_open as _imo
    market_open = _imo(now)

    scan_status = cache.get("scan_status")
    if scan_status is None:
        if cache.get("market_closed"):
            scan_status = "market_closed"
        elif ts is None:
            scan_status = "never_scanned"
        else:
            scan_status = "ok"

    stale = scan_is_stale(ts, now, market_open)
    return {
        "scan_status": scan_status,
        "scan_state": scan_status,
        "market_session": "OPEN" if market_open else "CLOSED",
        "market_session_status": "OPEN" if market_open else "CLOSED",
        "data_stale": stale,
        "is_stale": stale,
        "last_scan_timestamp": ts,
        "last_scan_at": ts,
        "stale_after_seconds": STALE_SCAN_THRESHOLD_SECONDS,
        "market_closed": bool(cache.get("market_closed", False)),
    }


def _to_signal_response(sig: dict, default_outcome: str = "OPEN") -> SignalResponse:
    extra = {k: v for k, v in sig.items() if k not in ("id", "outcome", "generated_at")}
    return SignalResponse(
        id=sig.get("id", 0),
        outcome=sig.get("outcome", default_outcome),
        generated_at=sig.get("generated_at", datetime.utcnow()),
        **extra,
    )


@router.get("/", response_model=SignalListResponse)
async def get_latest_signals():
    cache = get_cached_scan()
    fields = _scan_status_fields(cache)
    return SignalListResponse(
        scan_timestamp=cache.get("scan_timestamp"),
        market_regime=cache.get("market_regime", "UNKNOWN"),
        total_scanned=cache.get("total_scanned", 0),
        signals=[_to_signal_response(s) for s in cache.get("signals", [])],
        developing_signals=[_to_signal_response(s, default_outcome="CANDIDATE") for s in cache.get("developing_signals", [])],
        **fields,
    )


@router.post("/scan-now", response_model=SignalListResponse)
async def trigger_manual_scan():
    result = await run_full_scan()
    fields = _scan_status_fields(result)
    return SignalListResponse(
        scan_timestamp=result.get("scan_timestamp"),
        market_regime=result.get("market_regime", "UNKNOWN"),
        total_scanned=result.get("total_scanned", 0),
        signals=[_to_signal_response(s) for s in result.get("signals", [])],
        developing_signals=[_to_signal_response(s, default_outcome="CANDIDATE") for s in result.get("developing_signals", [])],
        **fields,
    )


@router.get("/history", response_model=list[SignalResponse])
async def get_signal_history(symbol: str | None = None, limit: int = 50, db: AsyncSession = Depends(get_db)):
    query = select(SignalHistory).order_by(desc(SignalHistory.generated_at)).limit(limit)
    if symbol:
        query = query.where(SignalHistory.symbol == symbol)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/market-status", response_model=MarketStatusResponse)
async def market_status():
    return MarketStatusResponse(**get_market_status())


@router.get("/diagnostics", response_model=DiagnosticsResponse)
async def get_diagnostics():
    """
    Full per-symbol, per-rule breakdown from the latest scan — including
    symbols that didn't qualify. This is what answers "why didn't anything
    fire today": every rule's pass/fail plus the exact numbers involved.
    """
    cache = get_cached_diagnostics()
    fields = _scan_status_fields(cache)
    payload = {
        "scan_timestamp": cache.get("scan_timestamp"),
        "market_regime": cache.get("market_regime", "UNKNOWN"),
        "market_regime_detail": cache.get("market_regime_detail"),
        "diagnostics": cache.get("diagnostics", []),
    }
    payload.update(fields)
    return DiagnosticsResponse(**payload)


@router.websocket("/ws")
async def signals_websocket(websocket: WebSocket):
    """Live signal stream, restricted to the caller's own authenticated session.

    The bearer token is resolved against the session table, so a revoked or
    expired session cannot keep an open socket alive across a logout.
    """
    if not settings.AUTH_SESSION_SECRET or not is_same_origin(
        websocket.headers.get("origin"),
        websocket.headers.get("host"),
    ):
        await websocket.close(code=1008)
        return

    async with AsyncSessionLocal() as session:
        user = await resolve_session(session, websocket.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        await websocket.close(code=1008)
        return

    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
