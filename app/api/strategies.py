from fastapi import APIRouter
from typing import Any

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


STRATEGIES: list[dict[str, Any]] = [
    {
        "id": "ema_crossover",
        "name": "EMA Crossover",
        "description": "Fast EMA crosses above slow EMA for a BUY; below for a SELL.",
        "parameters": {"fast": 9, "slow": 21},
        "outputs": ["BUY", "SELL", "NO_TRADE"],
        "risk_management": "ATR-based stop loss and target.",
    },
    {
        "id": "rsi_reversal",
        "name": "RSI Reversal",
        "description": "RSI exits oversold (<30) for BUY, exits overbought (>70) for SELL.",
        "parameters": {"oversold": 30, "overbought": 70, "window": 14},
        "outputs": ["BUY", "SELL", "NO_TRADE"],
        "risk_management": "ATR-based stop loss and target.",
    },
    {
        "id": "macd_confirmation",
        "name": "MACD Confirmation",
        "description": "MACD line crosses signal line with histogram confirmation.",
        "parameters": {"fast": 12, "slow": 26, "signal": 9},
        "outputs": ["BUY", "SELL", "NO_TRADE"],
        "risk_management": "ATR-based stop loss and target.",
    },
    {
        "id": "vwap_strategy",
        "name": "VWAP Strategy",
        "description": "Price reclaim of session VWAP with hold confirmation.",
        "parameters": {"hold_candles": 2},
        "outputs": ["BUY", "SELL", "NO_TRADE"],
        "risk_management": "ATR-based stop loss and target.",
    },
    {
        "id": "supertrend_trend",
        "name": "Supertrend Trend-Following",
        "description": "Follow Supertrend direction flips.",
        "parameters": {"period": 10, "multiplier": 3.0},
        "outputs": ["BUY", "SELL", "NO_TRADE"],
        "risk_management": "Supertrend line as trailing stop.",
    },
    {
        "id": "atr_risk",
        "name": "ATR-Based Risk Management",
        "description": "Position sizing and stop/target from ATR.",
        "parameters": {"sl_multiple": 1.0, "target_multiple": 1.5},
        "outputs": ["ENTRY", "STOP", "TARGET"],
        "risk_management": "Risk/reward validation.",
    },
]


@router.get("/")
async def list_strategies():
    return {"strategies": STRATEGIES, "count": len(STRATEGIES)}


@router.get("/{strategy_id}")
async def get_strategy(strategy_id: str):
    for s in STRATEGIES:
        if s["id"] == strategy_id:
            return s
    return {"error": "not found"}
