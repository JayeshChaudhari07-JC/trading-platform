from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime


class CandleOut(BaseModel):
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: int


class CandleSeriesOut(BaseModel):
    symbol: str
    interval: str
    source: str  # live | cached | stale | delayed
    is_stale: bool
    fetched_at: Optional[datetime] = None
    candles: List[CandleOut] = []
    error: Optional[str] = None


class QuoteOut(BaseModel):
    symbol: str
    last_price: Optional[float] = None
    change_pct: Optional[float] = None
    volume: Optional[int] = None
    timestamp: Optional[str] = None
    fetched_at: Optional[datetime] = None
    source: str
    is_stale: bool = False
    error: Optional[str] = None


class SupportedIntervalsOut(BaseModel):
    intervals: List[str]
