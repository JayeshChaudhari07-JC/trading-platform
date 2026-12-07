"""Paper portfolio endpoints, strictly scoped to the authenticated account.

Every query carries ``Position.user_id == current_user.id`` (or
``Portfolio.user_id``) so one account can never observe or close another's
positions. Closing someone else's position id yields 404, not 403, so the API
does not confirm that the id exists.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from datetime import datetime

from app.api.deps import get_current_user
from sqlalchemy import delete as sql_delete
from app.config import settings
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.position import Position
from app.models.signal import SignalHistory
from app.schemas.portfolio import (
    PortfolioResponse,
    OpenPositionRequest,
    OpenCandidateRequest,
    PositionResponse,
    PortfolioValuationResponse,
    PositionValuationResponse,
)
from app.services.data_fetcher import fetch_all
from app.services.indicators import chart_result_to_df
from app.services.market_data import _sanitize_provider_error
from app.services.paper_trading import (
    open_position,
    _close_position_atomic,
    get_or_create_portfolio,
    open_candidate_position,
    resolve_market_exit_price,
    validate_trade_levels,
    validate_entry_quote,
)

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/", response_model=PortfolioResponse)
async def get_portfolio(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    portfolio = await get_or_create_portfolio(db, user.id)

    open_result = await db.execute(
        select(Position).where(Position.status == "OPEN", Position.user_id == user.id)
    )
    open_positions = open_result.scalars().all()

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    closed_result = await db.execute(
        select(Position).where(
            Position.status != "OPEN",
            Position.closed_at >= today_start,
            Position.user_id == user.id,
        )
    )
    closed_today = closed_result.scalars().all()

    win_rate = (portfolio.winning_trades / portfolio.total_trades * 100) if portfolio.total_trades else 0.0

    return PortfolioResponse(
        virtual_capital=portfolio.virtual_capital,
        available_capital=portfolio.available_capital,
        total_realized_pnl=portfolio.total_realized_pnl,
        total_trades=portfolio.total_trades,
        winning_trades=portfolio.winning_trades,
        win_rate_pct=round(win_rate, 1),
        open_positions=open_positions,
        closed_positions_today=closed_today,
    )


@router.get("/history", response_model=list[PositionResponse])
async def get_trade_history(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Closed paper trades for this account, newest first."""
    limit = max(1, min(limit, 500))
    result = await db.execute(
        select(Position)
        .where(Position.status != "OPEN", Position.user_id == user.id)
        .order_by(desc(Position.closed_at), desc(Position.id))
        .limit(limit)
    )
    return result.scalars().all()


@router.post("/positions/open", response_model=PositionResponse)
async def open_new_position(
    payload: OpenPositionRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    result = await db.execute(select(SignalHistory).where(SignalHistory.id == payload.signal_id))
    signal = result.scalar_one_or_none()
    if signal is None:
        raise HTTPException(404, "Signal not found")

    if (signal.tier or "").upper() != "INSTITUTIONAL":
        raise HTTPException(403, "Only institutional signals can be entered as paper positions")
    direction = (signal.signal_type or "BUY").upper()
    if not validate_trade_levels(direction, signal.entry_price, signal.stop_loss, signal.target):
        raise HTTPException(400, "Invalid trade levels or risk/reward")
    ok, message = await validate_entry_quote(signal.symbol, signal.entry_price)
    if not ok:
        raise HTTPException(400, message or "Invalid entry quote")

    try:
        position = await open_position(db, signal, user.id)
    except HTTPException:
        raise
    if position is None:
        raise HTTPException(400, "Insufficient available capital for this position")
    return position


@router.post("/positions/open-candidate", response_model=PositionResponse)
async def open_candidate(
    payload: OpenCandidateRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """
    Opens a paper position directly from a DEVELOPING-tier card's computed
    values. This is the only path that writes a developing-tier signal to
    signal_history — it's created lazily, at the moment someone acts on it.
    """
    data = payload.model_dump()
    direction = (data.get("signal_type") or "BUY").upper()
    entry = float(data["entry_price"])
    stop = float(data["stop_loss"])
    target = float(data["target"])
    if not validate_trade_levels(direction, entry, stop, target):
        raise HTTPException(400, "Invalid trade levels or risk/reward")
    ok, message = await validate_entry_quote(data["symbol"], entry)
    if not ok:
        raise HTTPException(400, message or "Invalid entry quote")

    position = await open_candidate_position(db, data, user.id)
    if position is None:
        raise HTTPException(400, "Insufficient available capital for this position")
    return position


@router.get("/valuation", response_model=PortfolioValuationResponse)
async def get_portfolio_valuation(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Mark-to-market valuation of this account's open paper positions."""
    result = await db.execute(
        select(Position).where(Position.status == "OPEN", Position.user_id == user.id)
    )
    open_positions = result.scalars().all()

    symbols = list(dict.fromkeys(p.symbol for p in open_positions))
    price_map: dict[str, float] = {}
    error_map: dict[str, str] = {}
    if symbols:
        fetched = await fetch_all(symbols, interval="15m", rng="1d")
        for item in fetched:
            symbol = item["symbol"]
            df = chart_result_to_df(item.get("raw"))
            if df is None or len(df) == 0:
                raw_err = item.get("error")
                error_map[symbol] = _sanitize_provider_error(symbol, raw_err) if raw_err else "No price data available"
                continue
            price_map[symbol] = round(float(df.iloc[-1]["close"]), 2)

    valuations: list[PositionValuationResponse] = []
    total_unrealized = 0.0
    with_price = 0
    for position in open_positions:
        current_price = price_map.get(position.symbol)
        if current_price is None:
            valuations.append(PositionValuationResponse(
                id=position.id,
                symbol=position.symbol,
                quantity=position.quantity,
                entry_price=position.entry_price,
                price_available=False,
                price_error=error_map.get(position.symbol, "Price unavailable"),
            ))
            continue

        unrealized = round((current_price - position.entry_price) * position.quantity, 2)
        cost_basis = position.entry_price * position.quantity
        unrealized_pct = round((unrealized / cost_basis) * 100, 2) if cost_basis else 0.0
        total_unrealized += unrealized
        with_price += 1
        valuations.append(PositionValuationResponse(
            id=position.id,
            symbol=position.symbol,
            quantity=position.quantity,
            entry_price=position.entry_price,
            current_price=current_price,
            unrealized_pnl=unrealized,
            unrealized_pnl_pct=unrealized_pct,
            price_available=True,
        ))

    return PortfolioValuationResponse(
        open_positions=valuations,
        total_unrealized_pnl=round(total_unrealized, 2),
        positions_with_price=with_price,
    )


async def _close_position_at_market(
    position_id: int, db: AsyncSession, user_id: int
) -> Position:
    result = await db.execute(
        select(Position).where(Position.id == position_id, Position.user_id == user_id)
    )
    position = result.scalar_one_or_none()
    if position is None:
        raise HTTPException(404, "Position not found")
    if position.status != "OPEN":
        raise HTTPException(400, "Position already closed")

    resolution = await resolve_market_exit_price(position.symbol)
    if resolution["price"] is None:
        raise HTTPException(503, resolution["error"] or "Market price unavailable")
    fetched_at = resolution.get("fetched_at")
    if fetched_at is not None:
        age = (datetime.utcnow() - fetched_at).total_seconds()
        if age > settings.MAX_QUOTE_AGE_SECONDS:
            raise HTTPException(400, f"Quote is stale ({int(age)}s old)")

    closed = await _close_position_atomic(
        db,
        position,
        float(resolution["price"]),
        "MANUALLY_CLOSED",
        price_source=resolution["source"],
        price_fetched_at=resolution["fetched_at"],
        slippage_bps=resolution.get("slippage_bps"),
    )
    if not closed:
        raise HTTPException(status_code=400, detail="Position already closed")

    await db.refresh(position)
    # First verified closed trade qualifies a pending referral. Never let a
    # referral problem fail the user's close.
    try:
        from app.services.referrals import qualify

        await qualify(db, user_id)
    except Exception:  # noqa: BLE001 - a referral problem must not fail the close
        import logging

        logging.getLogger("nse_platform.portfolio").exception(
            "Referral qualification failed for user %s", user_id
        )
    return position


@router.post("/positions/{position_id}/close", response_model=PositionResponse)
async def close_existing_position(
    position_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Close an open paper position at the server-resolved market price.

    The endpoint intentionally does not accept an exit price from the client.
    Any legacy ``exit_price`` query parameter is ignored.
    """
    return await _close_position_at_market(position_id, db, user.id)


@router.post("/positions/{position_id}/close-at-market", response_model=PositionResponse)
async def close_position_at_market(
    position_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Explicit alias for the server-side market close path."""
    return await _close_position_at_market(position_id, db, user.id)


@router.get("/export")
async def export_portfolio(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Export this account's portfolio summary, positions and trade history as JSON."""
    portfolio = await get_or_create_portfolio(db, user.id)
    pos_result = await db.execute(
        select(Position).where(Position.user_id == user.id).order_by(Position.id.desc())
    )
    positions = pos_result.scalars().all()
    return {
        "exported_at": datetime.utcnow().isoformat(),
        "user_id": user.id,
        "portfolio": {
            "virtual_capital": portfolio.virtual_capital,
            "available_capital": portfolio.available_capital,
            "total_realized_pnl": portfolio.total_realized_pnl,
            "total_trades": portfolio.total_trades,
            "winning_trades": portfolio.winning_trades,
        },
        "positions": [
            {
                "id": p.id,
                "symbol": p.symbol,
                "status": p.status,
                "entry_price": p.entry_price,
                "stop_loss": p.stop_loss,
                "target": p.target,
                "quantity": p.quantity,
                "realized_pnl": p.realized_pnl,
                "opened_at": p.opened_at.isoformat() if p.opened_at else None,
                "closed_at": p.closed_at.isoformat() if p.closed_at else None,
                "exit_price": p.exit_price,
                "outcome": p.outcome,
            }
            for p in positions
        ],
    }


@router.post("/reset")
async def reset_portfolio(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Reset this account's paper portfolio after strong confirmation.

    Requires the confirmation phrase 'RESET MY PORTFOLIO' in the JSON body.
    Revokes nothing; the account stays signed in.
    """
    payload = None
    try:
        payload = await request.json()
    except Exception:
        payload = None
    confirmation = (payload or {}).get("confirmation") if isinstance(payload, dict) else None
    if confirmation != "RESET MY PORTFOLIO":
        raise HTTPException(400, "Confirmation phrase required: 'RESET MY PORTFOLIO'")

    # delete positions
    await db.execute(sql_delete(Position).where(Position.user_id == user.id))
    portfolio = await get_or_create_portfolio(db, user.id)
    portfolio.virtual_capital = settings.DEFAULT_VIRTUAL_CAPITAL
    portfolio.available_capital = settings.DEFAULT_VIRTUAL_CAPITAL
    portfolio.total_realized_pnl = 0.0
    portfolio.total_trades = 0
    portfolio.winning_trades = 0
    portfolio.updated_at = datetime.utcnow()
    await db.commit()
    return {"reset": True, "detail": "Portfolio reset to initial virtual capital."}
