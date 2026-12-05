"""Regression tests for asyncpg-compatible database URL normalization.

Covers Neon pooled URLs (sslmode + channel_binding) and existing formats
(SQLite, standard PostgreSQL) so they keep working after the compatibility fix.
"""


NEON_RAW = (
    "postgresql://user:secret@ep-example-pooler.neon.tech/neondb"
    "?sslmode=require&channel_binding=require"
)


def _imports():
    from app.config import (
        _database_connect_args,
        _normalize_database_url,
        Settings,
    )
    return _normalize_database_url, _database_connect_args, Settings


def test_neon_pooled_url_strips_incompatible_params():
    normalize, _, _ = _imports()
    normalized = normalize(NEON_RAW)
    assert "sslmode" not in normalized
    assert "channel_binding" not in normalized
    assert normalized.startswith("postgresql+asyncpg://")


def test_neon_pooled_url_connect_args():
    _, connect_args, _ = _imports()
    assert connect_args(NEON_RAW) == {"ssl": "require"}


def test_sqlite_url_unchanged():
    normalize, connect_args, _ = _imports()
    raw = "sqlite+aiosqlite:///tmp/test.db"
    assert normalize(raw) == raw
    assert connect_args(raw) == {}


def test_standard_postgresql_url_normalized():
    normalize, connect_args, _ = _imports()
    raw = "postgresql://user:pass@localhost:5432/appdb"
    assert normalize(raw) == "postgresql+asyncpg://user:pass@localhost:5432/appdb"
    assert connect_args(raw) == {}


def test_postgres_scheme_normalized():
    normalize, _, _ = _imports()
    raw = "postgres://user:pass@localhost:5432/appdb"
    assert normalize(raw) == "postgresql+asyncpg://user:pass@localhost:5432/appdb"


def test_asyncpg_url_unchanged():
    normalize, connect_args, _ = _imports()
    raw = "postgresql+asyncpg://user:pass@localhost:5432/appdb"
    assert normalize(raw) == raw
    assert connect_args(raw) == {}


def test_settings_integration_neon():
    _, _, Settings = _imports()
    s = Settings(DATABASE_URL=NEON_RAW)
    assert "sslmode" not in s.DATABASE_URL
    assert "channel_binding" not in s.DATABASE_URL
    assert s.DATABASE_CONNECT_ARGS == {"ssl": "require"}


def test_settings_integration_sqlite():
    _, _, Settings = _imports()
    raw = "sqlite+aiosqlite:///tmp/test.db"
    s = Settings(DATABASE_URL=raw)
    assert s.DATABASE_URL == raw
    assert s.DATABASE_CONNECT_ARGS == {}
