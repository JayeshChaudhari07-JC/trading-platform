from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from app.db.base import Base


class ScanAttemptStatus(Base):
    __tablename__ = "scan_attempt_status"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    attempted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    market_closed: Mapped[bool] = mapped_column(Boolean, default=False)
    error_detail: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    is_market_open: Mapped[bool] = mapped_column(Boolean, nullable=False)
    data_stale: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)