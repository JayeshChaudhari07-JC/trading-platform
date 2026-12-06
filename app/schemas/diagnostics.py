from pydantic import BaseModel
from datetime import datetime


class RuleDiagnostic(BaseModel):
    rule_id: str
    label: str
    passed: bool
    detail: str


class SymbolDiagnostic(BaseModel):
    symbol: str
    asset_type: str
    data_available: bool
    tier: str  # INSTITUTIONAL | DEVELOPING | WEAK | NO_DATA
    rules_passed_count: int
    total_rules: int
    in_time_window: bool
    time_window_detail: str
    rules: list[RuleDiagnostic]

    # Phase 2 additions — all optional, so a diagnostics dict built before
    # these fields existed still validates fine.
    market_regime_detail: dict | None = None
    pivot_levels: dict | None = None
    pivot_description: str | None = None
    confidence_breakdown: dict | None = None

    # Phase 3 additions — all optional
    relative_strength: dict | None = None
    sector_relative_strength: dict | None = None
    mtf_confirmation: dict | None = None


class DiagnosticsResponse(BaseModel):
    scan_timestamp: datetime | None
    market_regime: str
    market_regime_detail: dict | None = None
    diagnostics: list[SymbolDiagnostic]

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
    market_closed: bool = False
