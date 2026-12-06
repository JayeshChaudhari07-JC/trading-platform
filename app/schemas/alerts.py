from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class AlertOut(BaseModel):
    id: int
    symbol: str
    alert_type: str
    condition: str
    threshold: Optional[float] = None
    indicator: Optional[str] = None
    enabled: bool
    triggered: bool
    triggered_at: Optional[datetime] = None
    last_value: Optional[float] = None
    created_at: Optional[datetime] = None


class AlertCreateRequest(BaseModel):
    symbol: str
    alert_type: str = "price"
    condition: str = "above"
    threshold: Optional[float] = None
    indicator: Optional[str] = None
    enabled: bool = True


class AlertUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    threshold: Optional[float] = None
    condition: Optional[str] = None
