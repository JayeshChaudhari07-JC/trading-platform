from pydantic import BaseModel
from typing import Optional, Any


class IndicatorSnapshot(BaseModel):
    symbol: str
    interval: str
    source: str
    is_stale: bool = False
    timestamp: Optional[str] = None
    insufficient_history: bool = False
    indicators: dict[str, Any] = {}
    error: Optional[str] = None
