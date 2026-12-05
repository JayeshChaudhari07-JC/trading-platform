from pydantic import BaseModel


class PerformanceResponse(BaseModel):
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    total_realized_pnl: float
    average_win: float | None = None
    average_loss: float | None = None
    profit_factor: float | None = None
    best_trade_pnl: float | None = None
    worst_trade_pnl: float | None = None
    max_drawdown_pct: float | None = None
    max_drawdown_amount: float | None = None