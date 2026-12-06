from fastapi import APIRouter, HTTPException, Query
from typing import Optional
from app.services.market_data import get_candles, get_quote, SUPPORTED_INTERVALS
from app.schemas.market import CandleSeriesOut, QuoteOut, CandleOut, SupportedIntervalsOut

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("/intervals", response_model=SupportedIntervalsOut)
async def supported_intervals():
    return SupportedIntervalsOut(intervals=list(SUPPORTED_INTERVALS))


@router.get("/candles/{symbol}", response_model=CandleSeriesOut)
async def get_candles_endpoint(
    symbol: str,
    interval: str = Query("15m"),
    range: Optional[str] = Query(None),
):
    if interval not in SUPPORTED_INTERVALS:
        raise HTTPException(400, f"Unsupported interval. Supported: {list(SUPPORTED_INTERVALS)}")
    series = await get_candles(symbol, interval=interval, rng=range)
    return CandleSeriesOut(
        symbol=series.symbol,
        interval=series.interval,
        source=series.source,
        is_stale=series.is_stale,
        fetched_at=series.fetched_at,
        candles=[CandleOut(**c.__dict__) for c in series.candles],
        error=series.error,
    )


@router.get("/quote/{symbol}", response_model=QuoteOut)
async def get_quote_endpoint(symbol: str, interval: str = Query("15m")):
    q = await get_quote(symbol, interval=interval)
    return QuoteOut(**q.__dict__)
