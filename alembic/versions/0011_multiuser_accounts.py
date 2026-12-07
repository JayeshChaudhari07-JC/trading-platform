"""Multi-user accounts schema + per-user data ownership.

Revision ID: 0011_multiuser_accounts
Revises: 0010_add_watchlist_alerts
Create Date: 2026-12-06

SAFETY: this migration is additive and non-destructive. It creates the
identity tables and adds a NULLABLE ``user_id`` to user-owned tables. It does
NOT backfill or assign a single existing row to a new account. Rows that
predate this migration keep ``user_id = NULL`` and are treated as *legacy,
unassigned* data: visible to admins for review and never returned to a normal
user. Assignment is a separate, explicit operator action
(scripts/manage_users.py assign-legacy --email ... --confirm).
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_multiuser_accounts"
down_revision = "0010_add_watchlist_alerts"
branch_labels = None
depends_on = None


def _user_id_column():
    """Owner column for an existing table.

    PostgreSQL gets a real FK with ON DELETE CASCADE. SQLite (used only for the
    disposable test database) cannot ALTER-ADD a constraint, so it gets the
    same nullable column without the constraint; application queries enforce
    ownership regardless of the backend.
    """
    if op.get_bind().dialect.name == "sqlite":
        return sa.Column("user_id", sa.Integer(), nullable=True)
    return sa.Column(
        "user_id",
        sa.Integer(),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False, server_default="user"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_token_hash", "user_sessions", ["token_hash"], unique=True)
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])
    op.create_index(
        "ix_password_reset_tokens_token_hash",
        "password_reset_tokens",
        ["token_hash"],
        unique=True,
    )

    # Ownership columns. Nullable on purpose: existing data is preserved as
    # unassigned legacy data rather than silently attributed to a new user.
    op.add_column("portfolio", _user_id_column())
    op.create_index("ix_portfolio_user_id", "portfolio", ["user_id"], unique=True)

    op.add_column("positions", _user_id_column())
    op.create_index("ix_positions_user_id", "positions", ["user_id"])

    # watchlist_items needs more than an added column: 0010 declared
    # symbol UNIQUE at the column level, which creates an implicitly named
    # constraint that differs per backend and cannot be dropped portably.
    # Rebuild the table with per-user uniqueness instead. Existing rows are
    # copied with user_id = NULL (unassigned legacy data).
    op.create_table(
        "watchlist_items_new",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.String(length=200), nullable=True),
        sa.Column("added_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.execute(
        "INSERT INTO watchlist_items_new "
        "(id, user_id, symbol, sort_order, notes, added_at, updated_at) "
        "SELECT id, NULL, symbol, sort_order, notes, added_at, updated_at "
        "FROM watchlist_items"
    )
    op.drop_table("watchlist_items")
    op.rename_table("watchlist_items_new", "watchlist_items")
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "SELECT setval(pg_get_serial_sequence('watchlist_items', 'id'), "
            "COALESCE((SELECT MAX(id) FROM watchlist_items), 1))"
        )
    op.create_index("ix_watchlist_items_user_id", "watchlist_items", ["user_id"])
    op.create_index("ix_watchlist_items_symbol", "watchlist_items", ["symbol"])
    op.create_index(
        "uq_watchlist_user_symbol",
        "watchlist_items",
        ["user_id", "symbol"],
        unique=True,
    )

    op.add_column("alerts", _user_id_column())
    op.create_index("ix_alerts_user_id", "alerts", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_alerts_user_id", table_name="alerts")
    op.drop_column("alerts", "user_id")

    # Restore the 0010 shape (no user_id, globally unique symbol). This fails
    # loudly if two accounts currently watch the same symbol, rather than
    # silently deleting one account's row; resolve duplicates first.
    op.create_table(
        "watchlist_items_old",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=20), nullable=False, unique=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.String(length=200), nullable=True),
        sa.Column("added_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.execute(
        "INSERT INTO watchlist_items_old "
        "(id, symbol, sort_order, notes, added_at, updated_at) "
        "SELECT id, symbol, sort_order, notes, added_at, updated_at FROM watchlist_items"
    )
    op.drop_table("watchlist_items")
    op.rename_table("watchlist_items_old", "watchlist_items")
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "SELECT setval(pg_get_serial_sequence('watchlist_items', 'id'), "
            "COALESCE((SELECT MAX(id) FROM watchlist_items), 1))"
        )
    op.create_index("ix_watchlist_items_symbol", "watchlist_items", ["symbol"], unique=True)

    op.drop_index("ix_positions_user_id", table_name="positions")
    op.drop_column("positions", "user_id")

    op.drop_index("ix_portfolio_user_id", table_name="portfolio")
    op.drop_column("portfolio", "user_id")

    op.drop_index("ix_password_reset_tokens_token_hash", table_name="password_reset_tokens")
    op.drop_index("ix_password_reset_tokens_user_id", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")

    op.drop_index("ix_user_sessions_expires_at", table_name="user_sessions")
    op.drop_index("ix_user_sessions_token_hash", table_name="user_sessions")
    op.drop_index("ix_user_sessions_user_id", table_name="user_sessions")
    op.drop_table("user_sessions")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
