"""stage b scan snapshot and position guard

Revision ID: 0009_stage_b_position_guard
Revises: 0008_position_close_execution
Create Date: 2026-12-06

"""
from alembic import op
import sqlalchemy as sa

revision = "0009_stage_b_position_guard"
down_revision = "0008_position_close_execution"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    duplicates = conn.execute(
        sa.text(
            "SELECT symbol, COUNT(*) AS n FROM positions "
            "WHERE status = 'OPEN' GROUP BY symbol HAVING COUNT(*) > 1"
        )
    ).fetchall()
    if duplicates:
        symbols = ", ".join(row[0] for row in duplicates)
        raise RuntimeError(
            "Cannot create ux_positions_open_symbol: duplicate OPEN positions exist for: "
            + symbols
            + ". Resolve duplicates manually before retrying this migration."
        )

    op.create_table(
        "scan_snapshot",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scan_timestamp", sa.DateTime(), nullable=False),
        sa.Column("market_regime", sa.String(length=20), nullable=False),
        sa.Column("market_regime_detail", sa.JSON(), nullable=True),
        sa.Column("total_scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("diagnostics_payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_table(
        "scan_attempt_status",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("market_closed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_detail", sa.String(length=1000), nullable=True),
        sa.Column("is_market_open", sa.Boolean(), nullable=False),
        sa.Column("data_stale", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_table(
        "scan_coordinator",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("lock_token", sa.String(length=64), nullable=True),
        sa.Column("locked_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
    )

    op.execute("INSERT INTO scan_coordinator (id) VALUES (1)")
    op.execute(
        "INSERT INTO scan_attempt_status (id, attempted_at, status, market_closed, is_market_open, data_stale) "
        "VALUES (1, CURRENT_TIMESTAMP, 'never_scanned', FALSE, FALSE, TRUE)"
    )

    op.execute(
        "CREATE UNIQUE INDEX ux_positions_open_symbol ON positions (symbol) WHERE status = 'OPEN'"
    )


def downgrade():
    op.execute("DROP INDEX IF EXISTS ux_positions_open_symbol")
    op.drop_table("scan_coordinator")
    op.drop_table("scan_attempt_status")
    op.drop_table("scan_snapshot")