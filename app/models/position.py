from sqlalchemy import String, Float, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime
from app.db.base import Base


class Position(Base):
    """A paper-trading position owned by exactly one account.

    ``user_id`` is NULL only for positions created before multi-user support;
    those are legacy rows and are never served to a normal user.
    """
    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signal_history.id"), nullable=True)

    symbol: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    target: Mapped[float] = mapped_column(Float, nullable=False)

    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)
    # OPEN | TARGET_HIT | SL_HIT | EOD_EXIT | MANUALLY_CLOSED

    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Execution metadata for market-sourced closes. NULL for legacy rows and
    # auto-exits that predate this field; auto-exits now populate source too.
    exit_price_source: Mapped[str | None] = mapped_column(String(40), nullable=True)
    exit_price_fetched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    exit_slippage_bps: Mapped[float | None] = mapped_column(Float, nullable=True)

    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
