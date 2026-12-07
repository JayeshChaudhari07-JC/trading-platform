from sqlalchemy import Float, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from app.db.base import Base


class Portfolio(Base):
    """
    One paper-trading portfolio per account.

    ``user_id`` is NULL only for the pre-multi-user legacy row (id=1), which
    is preserved untouched and never attached to a new account automatically.
    """
    __tablename__ = "portfolio"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=True
    )
    virtual_capital: Mapped[float] = mapped_column(Float, default=500_000.0)
    available_capital: Mapped[float] = mapped_column(Float, default=500_000.0)
    total_realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    total_trades: Mapped[int] = mapped_column(Integer, default=0)
    winning_trades: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
