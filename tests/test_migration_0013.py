"""Automated migration tests for revision 0013 (per-user OPEN-position uniqueness).

These tests run against a FRESH, disposable database (SQLite by default, and
a pgserver-managed PostgreSQL when available) and exercise the pre-checks and
index changes introduced by migration 0013. They never touch the shared test
database or any real/production database.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text, inspect
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from alembic.config import Config
from alembic import command

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

REPO_ROOT = Path(__file__).resolve().parents[1]


def _alembic_cfg():
    from app.config import settings

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.DATABASE_URL)
    return cfg


def _upgrade(rev):
    command.upgrade(_alembic_cfg(), rev)


def _downgrade(rev):
    command.downgrade(_alembic_cfg(), rev)


async def _insert_user(engine, email):
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (email, password_hash, role, is_active, "
                "created_at, updated_at) VALUES (:e, 'hash', 'user', TRUE, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"e": email},
        )
        res = await conn.execute(
            text("SELECT id FROM users WHERE email = :e"), {"e": email}
        )
        return res.scalar_one()


async def _insert_position(engine, user_id, symbol, status="OPEN"):
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO positions (user_id, symbol, entry_price, quantity, "
                "stop_loss, target, status, opened_at) VALUES (:uid, :sym, 100.0, 1, "
                "95.0, 110.0, :st, CURRENT_TIMESTAMP)"
            ),
            {"uid": user_id, "sym": symbol, "st": status},
        )


async def _drop_index(engine, name):
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP INDEX IF EXISTS {name}"))


async def _index_names(engine):
    async with engine.connect() as conn:
        return await conn.run_sync(
            lambda c: [i["name"] for i in inspect(c).get_indexes("positions")]
        )


@pytest.fixture(params=["sqlite", "postgres"])
def migration_env(request):
    backend = request.param
    cleanup = []

    from app.config import settings

    prev_url = settings.DATABASE_URL
    prev_args = settings.DATABASE_CONNECT_ARGS
    prev_env = os.environ.get("DATABASE_URL")

    if backend == "sqlite":
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        raw = f"sqlite+aiosqlite:///{path}"
        normalized = raw
        connect_args = {}
        cleanup.append(lambda: os.remove(path) if os.path.exists(path) else None)
    else:
        try:
            from pgserver import get_server
        except Exception:
            pytest.skip("pgserver not available")
        import tempfile as _tf
        from pathlib import Path as _P

        d = _P(_tf.mkdtemp())
        srv = get_server(d, cleanup_mode="delete")
        raw = srv.get_uri()
        # pgserver hands out a unix-socket URL; keep it un-encoded (do not run
        # it through _normalize_database_url, which percent-encodes the query).
        normalized = raw.replace("postgresql://", "postgresql+asyncpg://", 1)
        connect_args = {}
        cleanup.append(lambda: srv.cleanup() if hasattr(srv, "cleanup") else None)

    settings.DATABASE_URL = normalized
    settings.DATABASE_CONNECT_ARGS = connect_args
    os.environ["DATABASE_URL"] = raw

    _upgrade("0012_position_open_unique")

    yield {"backend": backend, "url": normalized, "connect_args": connect_args}

    settings.DATABASE_URL = prev_url
    settings.DATABASE_CONNECT_ARGS = prev_args
    if prev_env is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = prev_env
    for c in cleanup:
        try:
            c()
        except Exception:
            pass


def _engine(env):
    return create_async_engine(env["url"], connect_args=env["connect_args"], poolclass=NullPool)


# ---------------------------------------------------------------------------
# Upgrade pre-checks
# ---------------------------------------------------------------------------


def test_upgrade_rejects_duplicate_nonnull_user_symbol(migration_env):
    env = migration_env
    engine = _engine(env)

    async def prep():
        await _drop_index(engine, "ux_positions_open_symbol")
        await _drop_index(engine, "uq_positions_user_symbol_open")
        uid = await _insert_user(engine, "dup-nonnull@example.com")
        await _insert_position(engine, uid, "DUPNN.NS")
        await _insert_position(engine, uid, "DUPNN.NS")

    asyncio.run(prep())

    try:
        _upgrade("0013_positions_per_user_unique")
    except Exception as ei:
        msg = str(ei)
        assert "duplicate OPEN positions" in msg or "Cannot drop" in msg
    else:
        raise AssertionError("expected migration to raise")

    asyncio.run(engine.dispose())


def test_upgrade_rejects_duplicate_legacy_null_symbols(migration_env):
    env = migration_env
    engine = _engine(env)

    async def prep():
        await _drop_index(engine, "ux_positions_open_symbol")
        await _insert_position(engine, None, "DUPLEG.NS")
        await _insert_position(engine, None, "DUPLEG.NS")

    asyncio.run(prep())

    try:
        _upgrade("0013_positions_per_user_unique")
    except Exception as ei:
        msg = str(ei)
        assert ("Cannot create ux_positions_open_symbol_legacy" in msg) or (
            "duplicate OPEN" in msg and "legacy" in msg.lower()
        )
    else:
        raise AssertionError("expected migration to raise")

    asyncio.run(engine.dispose())


# ---------------------------------------------------------------------------
# Downgrade pre-checks
# ---------------------------------------------------------------------------


def test_downgrade_rejects_cross_user_duplicate_symbols(migration_env):
    env = migration_env
    _upgrade("0013_positions_per_user_unique")
    engine = _engine(env)

    async def prep():
        u1 = await _insert_user(engine, "cross1@example.com")
        u2 = await _insert_user(engine, "cross2@example.com")
        await _insert_position(engine, u1, "CROSS.NS")
        await _insert_position(engine, u2, "CROSS.NS")

    asyncio.run(prep())

    try:
        _downgrade("0012_position_open_unique")
    except Exception as ei:
        msg = str(ei)
        assert ("Cannot recreate ux_positions_open_symbol" in msg) or (
            "duplicate OPEN positions" in msg
        )
    else:
        raise AssertionError("expected migration to raise")

    asyncio.run(engine.dispose())


def test_downgrade_rejects_legacy_conflicts(migration_env):
    env = migration_env
    _upgrade("0013_positions_per_user_unique")
    engine = _engine(env)

    async def prep():
        await _drop_index(engine, "ux_positions_open_symbol_legacy")
        await _insert_position(engine, None, "LEGCONF.NS")
        await _insert_position(engine, None, "LEGCONF.NS")

    asyncio.run(prep())

    try:
        _downgrade("0012_position_open_unique")
    except Exception as ei:
        msg = str(ei)
        assert ("Cannot recreate ux_positions_open_symbol" in msg) or (
            "duplicate OPEN positions" in msg
        )
    else:
        raise AssertionError("expected migration to raise")

    asyncio.run(engine.dispose())


# ---------------------------------------------------------------------------
# Index verification
# ---------------------------------------------------------------------------


def test_upgrade_index_state(migration_env):
    env = migration_env
    _upgrade("0013_positions_per_user_unique")
    engine = _engine(env)

    async def check():
        return await _index_names(engine)

    names = asyncio.run(check())
    assert "ux_positions_open_symbol" not in names
    assert "uq_positions_user_symbol_open" in names
    assert "ux_positions_open_symbol_legacy" in names

    asyncio.run(engine.dispose())


def test_downgrade_index_state(migration_env):
    env = migration_env
    _upgrade("0013_positions_per_user_unique")
    _downgrade("0012_position_open_unique")
    engine = _engine(env)

    async def check():
        return await _index_names(engine)

    names = asyncio.run(check())
    assert "ux_positions_open_symbol" in names
    assert "ux_positions_open_symbol_legacy" not in names
    assert "uq_positions_user_symbol_open" in names

    asyncio.run(engine.dispose())
