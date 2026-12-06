from pydantic import BaseModel, ConfigDict
from datetime import datetime


class SignalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    asset_type: str
    signal_type: str
    entry_price: float
    stop_loss: float
    target: float
    atr_value: float
    rsi_value: float | None
    vwap_value: float | None
    volume_ratio: float | None
    rules_passed: list[str]
    sector_proxy: str | None
    market_regime: str
    strength_score: int | None
    outcome: str
    generated_at: datetime
    tier: str = "INSTITUTIONAL"
    rules_passed_count: int = 6

    # Phase 2 additions — all optional with safe defaults, so any existing
    # code constructing a SignalResponse without them still works.
    trend_score: float | None = None
    volume_score: float | None = None
    momentum_score: float | None = None
    vwap_score: float | None = None
    market_score: float | None = None
    market_regime_detail: str | None = None

    # Phase 3 additions
    mtf_confirmed: bool | None = None
    sector_relative_strength_pct: float | None = None


class SignalListResponse(BaseModel):
    scan_timestamp: datetime | None
    market_regime: str
    total_scanned: int
    signals: list[SignalResponse]
    developing_signals: list[SignalResponse] = []

    # Unified scan-status contract (Stage A). All optional with safe defaults so
    # older clients / cached payloads keep validating.
    scan_status: str = "never_scanned"  # ok | market_closed | upstream_failed | never_scanned
    scan_state: str = "never_scanned"
    market_session: str = "CLOSED"  # OPEN | CLOSED
    market_session_status: str = "CLOSED"
    data_stale: bool = False
    is_stale: bool = False
    last_scan_timestamp: datetime | None = None
    last_scan_at: datetime | None = None
    stale_after_seconds: int = 900


class MarketStatusResponse(BaseModel):
    is_market_open: bool
    is_signal_window: bool
    market_regime: str
    server_time_ist: datetime

    # Unified scan-status contract (Stage A).
    scan_status: str = "never_scanned"
    scan_state: str = "never_scanned"
    market_session: str = "CLOSED"
    market_session_status: str = "CLOSED"
    data_stale: bool = False
    is_stale: bool = False
    last_scan_timestamp: datetime | None = None
    last_scan_at: datetime | None = None
    stale_after_seconds: int = 900
