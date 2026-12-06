from sqlalchemy import JSON, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from app.db.base import Base


class ScanSnapshot(Base):
    __tablename__ = "scan_snapshot"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    scan_timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    market_regime: Mapped[str] = mapped_column(String(20), nullable=False)
    market_regime_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    total_scanned: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    diagnostics_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)