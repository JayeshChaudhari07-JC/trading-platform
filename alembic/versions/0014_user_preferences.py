"""Add preferences JSON column to users for account settings.

Revision ID: 0014_user_preferences
Revises: 0013_positions_per_user_unique
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_user_preferences"
down_revision = "0013_positions_per_user_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("preferences", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "preferences")
