from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ShadowLedgerEntryResponse(BaseModel):
    """Read-only view of one shadow-ledger row for the dashboard."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    signal_id: int | None
    symbol: str
    asset_type: str
    tier: str
    confidence_score: int | None
    rules_passed: list[str] | None
    market_regime: str | None

    entry_time: datetime
    entry_price: float
    stop_loss: float
    target_1: float

    exit_time: datetime | None
    exit_price: float | None
    exit_reason: str | None
    pnl: float | None
    pnl_pct: float | None
    holding_time_minutes: int | None

    status: str
    created_at: datetime


class ShadowLedgerListResponse(BaseModel):
    entries: list[ShadowLedgerEntryResponse]
    open_count: int
    closed_count: int
