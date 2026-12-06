from fastapi import APIRouter, HTTPException, Query
from app.services.market_data import get_candles
from app.services.indicators_extra import latest_indicators, insufficient_history
from app.schemas.indicators import IndicatorSnapshot

router = APIRouter(prefix="/api/indicators", tags=["indicators"])


@router.get("/{symbol}", response_model=IndicatorSnapshot)
async def get_indicators(symbol: str, interval: str = Query("15m")):
    series = await get_candles(symbol, interval=interval)
    if series.error and not series.candles:
        return IndicatorSnapshot(symbol=symbol, interval=interval, source=series.source,
                                 is_stale=series.is_stale, error=series.error, indicators={})
    # Build df from candles
    import pandas as pd
    rows = [{"timestamp": c.timestamp, "open": c.open, "high": c.high,
             "low": c.low, "close": c.close, "volume": c.volume} for c in series.candles]
    df = pd.DataFrame(rows)
    insuf = insufficient_history(df, min_rows=30)
    snap = latest_indicators(df) if not insuf else {}
    return IndicatorSnapshot(
        symbol=symbol,
        interval=interval,
        source=series.source,
        is_stale=series.is_stale,
        timestamp=snap.get("timestamp") if snap else None,
        insufficient_history=insuf,
        indicators=snap if snap else {},
        error=series.error,
    )
