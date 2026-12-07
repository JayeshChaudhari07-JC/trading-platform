"""Per-user OPEN-position uniqueness: remove the obsolete global symbol guard.

Revision ID: 0013_positions_per_user_unique
Revises: 0012_position_open_unique
Create Date: 2026-12-07

Migration 0009 (single-user era) created ``ux_positions_open_symbol``, a
GLOBAL unique index on ``positions(symbol) WHERE status = 'OPEN'``. That
index predates multi-user accounts (0011) and blocks two different users
from each holding an OPEN position in the same symbol, which violates the
per-account isolation rule.

Migration 0012 already added the correct per-user partial unique index
``uq_positions_user_symbol_open`` on ``(user_id, symbol) WHERE status =
'OPEN' AND user_id IS NOT NULL``. This migration keeps that index and
removes only the obsolete global one, so:

* User A can hold an OPEN position in RELIANCE.NS.
* User B can independently hold an OPEN position in RELIANCE.NS.
* User A cannot hold two OPEN RELIANCE.NS positions at once.

Legacy rows (``user_id IS NULL``) keep their own narrower unique index
(``ux_positions_open_symbol_legacy``) so the pre-multi-user single portfolio
still allows at most one OPEN position per symbol. No data is modified.
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_positions_per_user_unique"
down_revision = "0012_position_open_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # Pre-check: per-user duplicates must not exist before we rely solely on
    # the per-user index. (0012 already enforced this at its own upgrade, but
    # re-checking here makes a partial/failed 0012 upgrade impossible to mask.)
    duplicates = conn.execute(
        sa.text(
            "SELECT user_id, symbol, COUNT(*) AS n FROM positions "
            "WHERE status = 'OPEN' AND user_id IS NOT NULL "
            "GROUP BY user_id, symbol HAVING COUNT(*) > 1"
        )
    ).fetchall()
    if duplicates:
        pairs = ", ".join(f"({row[0]}, {row[1]})" for row in duplicates)
        raise RuntimeError(
            "Cannot drop ux_positions_open_symbol: duplicate OPEN positions "
            "exist for (user_id, symbol): " + pairs +
            ". Resolve duplicates manually before retrying this migration."
        )

    # Drop the obsolete single-user-era global index. IF EXISTS keeps this
    # idempotent if an operator already removed it manually.
    op.execute("DROP INDEX IF EXISTS ux_positions_open_symbol")

    # Legacy rows (user_id IS NULL) still represent the single pre-multi-user
    # portfolio and must keep at most one OPEN position per symbol. This
    # narrower index preserves that behaviour (and the existing app-level 409
    # path) without blocking two different accounts from holding the same
    # symbol. It is NOT the global index dropped above.
    legacy_duplicates = conn.execute(
        sa.text(
            "SELECT symbol, COUNT(*) AS n FROM positions "
            "WHERE status = 'OPEN' AND user_id IS NULL "
            "GROUP BY symbol HAVING COUNT(*) > 1"
        )
    ).fetchall()
    if legacy_duplicates:
        symbols = ", ".join(row[0] for row in legacy_duplicates)
        raise RuntimeError(
            "Cannot create ux_positions_open_symbol_legacy: duplicate OPEN "
            "legacy positions exist for: " + symbols +
            ". Resolve duplicates manually before retrying this migration."
        )
    op.execute(
        "CREATE UNIQUE INDEX ux_positions_open_symbol_legacy "
        "ON positions (symbol) WHERE status = 'OPEN' AND user_id IS NULL"
    )


def downgrade() -> None:
    conn = op.get_bind()

    # Recreating the global index requires that no two OPEN positions share a
    # symbol across the whole table (including legacy/unassigned rows).
    duplicates = conn.execute(
        sa.text(
            "SELECT symbol, COUNT(*) AS n FROM positions "
            "WHERE status = 'OPEN' GROUP BY symbol HAVING COUNT(*) > 1"
        )
    ).fetchall()
    if duplicates:
        symbols = ", ".join(row[0] for row in duplicates)
        raise RuntimeError(
            "Cannot recreate ux_positions_open_symbol: duplicate OPEN positions "
            "exist for: " + symbols +
            ". Resolve duplicates manually before retrying this migration."
        )

    op.execute("DROP INDEX IF EXISTS ux_positions_open_symbol_legacy")

    op.execute(
        "CREATE UNIQUE INDEX ux_positions_open_symbol ON positions (symbol) "
        "WHERE status = 'OPEN'"
    )
