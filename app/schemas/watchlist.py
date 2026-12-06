from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime


class WatchlistItemOut(BaseModel):
    id: int
    symbol: str
    sort_order: int
    notes: Optional[str] = None
    added_at: Optional[datetime] = None


class WatchlistAddRequest(BaseModel):
    symbol: str
    notes: Optional[str] = None


class WatchlistReorderRequest(BaseModel):
    ordered_symbols: List[str]


class SymbolSearchResult(BaseModel):
    symbol: str
    valid: bool
    message: Optional[str] = None
