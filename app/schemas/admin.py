from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel


class AdminUserOut(BaseModel):
    id: int
    email: str
    role: str
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    virtual_capital: Optional[float] = None
    available_capital: Optional[float] = None
    total_trades: Optional[int] = None


class AdminUserListResponse(BaseModel):
    items: list[AdminUserOut]
    total: int
    limit: int
    offset: int


class AdminUserUpdateRequest(BaseModel):
    role: Optional[Literal["user", "admin"]] = None
    is_active: Optional[bool] = None
