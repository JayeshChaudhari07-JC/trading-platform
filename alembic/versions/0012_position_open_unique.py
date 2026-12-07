"""Prevent duplicate OPEN positions per user (concurrency hardening).

Revision ID: 0012_position_open_unique
Revises: 0011_multiuser_accounts
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_position_open_unique"
down_revision = "0011_multiuser_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Partial unique index: at most one OPEN position per (user, symbol).
    # Legacy rows (user_id IS NULL) are excluded so pre-multi-user data is
    # not rejected. SQLite and PostgreSQL both support partial indexes.
    op.create_index(
        "uq_positions_user_symbol_open",
        "positions",
        ["user_id", "symbol"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN' AND user_id IS NOT NULL"),
        sqlite_where=sa.text("status = 'OPEN' AND user_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_positions_user_symbol_open", table_name="positions")
