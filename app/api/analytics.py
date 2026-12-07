from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.position import Position
from app.schemas.analytics import PerformanceResponse

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/performance", response_model=PerformanceResponse)
async def get_performance(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    """Aggregate performance metrics from closed paper trades.

    All values are derived from stored realized P&L. No synthetic or
    projected data is returned.
    """
    result = await db.execute(
        select(Position)
        .where(Position.status != "OPEN", Position.user_id == user.id)
        .order_by(Position.closed_at, Position.id)
    )
    closed = result.scalars().all()

    pnls = [float(p.realized_pnl or 0.0) for p in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]

    total_pnl = round(sum(pnls), 2)
    win_rate = (len(wins) / len(pnls) * 100) if pnls else 0.0

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else None

    # Drawdown is computed on the cumulative realized-P&L curve, in trade order.
    cumulative = 0.0
    peak = 0.0
    max_dd_amount = 0.0
    for pnl in pnls:
        cumulative += pnl
        peak = max(peak, cumulative)
        max_dd_amount = max(max_dd_amount, peak - cumulative)
    max_dd_pct = None
    if peak > 0:
        max_dd_pct = round((max_dd_amount / peak) * 100, 2)

    return PerformanceResponse(
        total_trades=len(pnls),
        winning_trades=len(wins),
        losing_trades=len(losses),
        win_rate_pct=round(win_rate, 1),
        total_realized_pnl=total_pnl,
        average_win=round(sum(wins) / len(wins), 2) if wins else None,
        average_loss=round(sum(losses) / len(losses), 2) if losses else None,
        profit_factor=profit_factor,
        best_trade_pnl=round(max(pnls), 2) if pnls else None,
        worst_trade_pnl=round(min(pnls), 2) if pnls else None,
        max_drawdown_pct=max_dd_pct,
        max_drawdown_amount=round(max_dd_amount, 2) if pnls else None,
    )