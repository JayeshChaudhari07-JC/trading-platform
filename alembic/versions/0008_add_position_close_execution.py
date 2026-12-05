"""add position close execution metadata

Revision ID: 0008_position_close_execution
Revises: 0007_shadow_ledger_market_score
Create Date: 2026-12-05

"""

from alembic import op
import sqlalchemy as sa

revision = "0008_position_close_execution"
down_revision = "0007_shadow_ledger_market_score"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("positions", sa.Column("exit_price_source", sa.String(length=40), nullable=True))
    op.add_column("positions", sa.Column("exit_price_fetched_at", sa.DateTime(), nullable=True))
    op.add_column("positions", sa.Column("exit_slippage_bps", sa.Float(), nullable=True))


def downgrade():
    op.drop_column("positions", "exit_slippage_bps")
    op.drop_column("positions", "exit_price_fetched_at")
    op.drop_column("positions", "exit_price_source")