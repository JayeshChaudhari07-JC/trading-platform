"""
Shared pytest fixtures. Uses a temporary file-based SQLite database (not
Postgres) so this test suite runs anywhere with no external service
required — production still uses Postgres via DATABASE_URL, this is
purely for fast, portable testing.

Set USE_EXTERNAL_DB=1 (or point DATABASE_URL at a postgres/postgresql URL)
to skip the SQLite bootstrap and run against an already-migrated database
(e.g. a disposable local PostgreSQL). In that mode no migrations are run
here; the database must already be at the expected Alembic revision.
"""
import os
import sys
import subprocess
import tempfile
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Import every model module up front, exactly like app/main.py does — a
# model with a ForeignKey to another table (e.g. shadow_ledger -> signal_history)
# only resolves correctly once ALL model modules have been imported at least
# once, regardless of which one a given test actually uses.
from app.models import signal, portfolio, position, price_cache, backtest, shadow_ledger  # noqa: F401,E402
from app.models import scan_snapshot, scan_attempt_status, scan_coordinator  # noqa: F401,E402
from app.models import user  # noqa: F401,E402
from app.models import modules  # noqa: F401,E402


def _use_external_db() -> bool:
    if os.environ.get("USE_EXTERNAL_DB") == "1":
        return True
    url = os.environ.get("DATABASE_URL", "")
    return url.startswith(("postgres://", "postgresql://", "postgresql+"))


@pytest.fixture(scope="session", autouse=True)
def _test_database_url():
    """Points DATABASE_URL at a fresh temp SQLite file and runs every
    migration against it before any test executes, unless an external
    (PostgreSQL) database is requested via USE_EXTERNAL_DB / DATABASE_URL.
    """
    if _use_external_db():
        yield os.environ["DATABASE_URL"]
        return

    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.remove(path)  # alembic/sqlalchemy create it fresh
    db_url = f"sqlite+aiosqlite:///{path}"
    os.environ["DATABASE_URL"] = db_url

    repo_root = os.path.join(os.path.dirname(__file__), "..")
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=repo_root, env={**os.environ, "DATABASE_URL": db_url}, check=True,
    )

    yield db_url

    if os.path.exists(path):
        os.remove(path)


@pytest_asyncio.fixture(autouse=True)
async def _capture_portfolio_baseline_once():
    """Capture the true pre-test portfolio/record baseline on the first test
    that runs, before any test has a chance to mutate shared state. Stored
    in tests.test_stage_c_api module globals when that module is loaded so
    Stage C cleanup restores to the genuine original values (preserving
    pre-existing data) instead of a value captured after earlier tests have
    already mutated the shared portfolio row.
    """
    try:
        import sys
        mod = (sys.modules.get("tests.test_stage_c_api")
               or sys.modules.get("test_stage_c_api"))
        if mod is None:
            try:
                import importlib
                mod = importlib.import_module("tests.test_stage_c_api")
            except Exception:
                try:
                    mod = importlib.import_module("test_stage_c_api")
                except Exception:
                    mod = None
        if mod is not None and not getattr(mod, "_BASELINE_CAPTURED", False):
            mod._BASELINE_CAPTURED = True
            from app.db.session import AsyncSessionLocal
            from app.services.paper_trading import get_or_create_portfolio
            from app.models.portfolio import Portfolio
            from app.models.position import Position
            from app.models.signal import SignalHistory
            from sqlalchemy import select
            async with AsyncSessionLocal() as s:
                await get_or_create_portfolio(s)
                await s.commit()
                p = (await s.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
                mod._BASELINE_PORTFOLIO = {
                    "available_capital": p.available_capital,
                    "total_realized_pnl": p.total_realized_pnl,
                    "total_trades": p.total_trades,
                    "winning_trades": p.winning_trades,
                    "virtual_capital": p.virtual_capital,
                }
                # Record IDs are captured lazily by Stage C on its first test,
                # after earlier (non-Stage-C) tests have finished mutating.
    except Exception:  # noqa: BLE001
        pass
    yield


@pytest_asyncio.fixture(autouse=True)
async def _dispose_async_engine():
    """Dispose the global SQLAlchemy async engine's connection pool after
    every test so pooled connections (bound to a now-closed event loop
    under asyncpg) are never reused across tests/loops.
    """
    yield
    try:
        from app.db.session import engine
        await engine.dispose()
    except Exception:  # noqa: BLE001
        pass


_BASELINE_CACHE = {"done": False, "ids": None, "portfolio": None}

@pytest_asyncio.fixture(autouse=True)
async def _auto_preserve_records():
    """Global safety net: capture the ORIGINAL (first-run) baseline IDs once,
    then after every test delete only records not in that baseline and restore
    the portfolio row. Uses a separate NullPool engine to avoid contaminating
    the pooled global engine."""
    global _BASELINE_CACHE

    models_to_track = []
    # Order: children before parents to satisfy FK constraints
    try:
        from app.models.shadow_ledger import ShadowLedgerEntry
        models_to_track.append(ShadowLedgerEntry)
    except Exception:
        pass
    try:
        from app.models.position import Position
        models_to_track.append(Position)
    except Exception:
        pass
    try:
        from app.models.backtest import BacktestTrade, BacktestRun
        models_to_track.append(BacktestTrade)
        models_to_track.append(BacktestRun)
    except Exception:
        pass
    try:
        from app.models.price_cache import PriceCache
        models_to_track.append(PriceCache)
    except Exception:
        pass
    try:
        from app.models.signal import SignalHistory
        models_to_track.append(SignalHistory)
    except Exception:
        pass
    try:
        from app.models.watchlist import WatchlistItem
        models_to_track.append(WatchlistItem)
    except Exception:
        pass
    try:
        from app.models.alert import Alert
        models_to_track.append(Alert)
    except Exception:
        pass
    try:
        from app.models.portfolio import Portfolio
        models_to_track.append(Portfolio)
    except Exception:
        pass
    try:
        from app.models.user import PasswordResetToken, UserSession
        models_to_track.append(PasswordResetToken)
        models_to_track.append(UserSession)
    except Exception:
        pass
    try:
        from app.models.user import User
        models_to_track.append(User)
    except Exception:
        pass

    engine = None
    # Capture original baseline once
    if not _BASELINE_CACHE["done"]:
        baseline_ids = {}
        baseline_portfolio = None
        try:
            from app.config import settings
            from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
            from sqlalchemy.pool import NullPool
            from app.models.portfolio import Portfolio
            from sqlalchemy import select
            engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
            SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with SessionLocal() as s:
                try:
                    from app.services.paper_trading import get_or_create_portfolio
                    p = await get_or_create_portfolio(s)
                    await s.commit()
                except Exception:
                    pass
                for m in models_to_track:
                    try:
                        rows = (await s.execute(select(m.id))).scalars().all()
                        baseline_ids[m] = set(rows)
                    except Exception:
                        baseline_ids[m] = set()
                try:
                    from app.services.paper_trading import get_or_create_portfolio
                    p = await get_or_create_portfolio(s)
                    await s.commit()
                    baseline_portfolio = {
                            "available_capital": p.available_capital,
                            "total_realized_pnl": p.total_realized_pnl,
                            "total_trades": p.total_trades,
                            "winning_trades": p.winning_trades,
                            "virtual_capital": p.virtual_capital,
                        }
                except Exception:
                    baseline_portfolio = None
            await engine.dispose()
            engine = None
        except Exception:
            baseline_ids = {}
            baseline_portfolio = None
            if engine is not None:
                try:
                    await engine.dispose()
                except Exception:
                    pass
                engine = None
        _BASELINE_CACHE["ids"] = {m: set(v) for m, v in baseline_ids.items()}
        _BASELINE_CACHE["portfolio"] = baseline_portfolio
        _BASELINE_CACHE["done"] = True

    baseline_ids = _BASELINE_CACHE["ids"]
    baseline_portfolio = _BASELINE_CACHE["portfolio"]

    yield

    # Teardown: delete new records, restore portfolio
    try:
        from app.config import settings
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
        from sqlalchemy.pool import NullPool
        from app.models.portfolio import Portfolio
        from sqlalchemy import delete, select, update
        engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
        SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with SessionLocal() as s:
            for m in models_to_track:
                try:
                    ids_now = set((await s.execute(select(m.id))).scalars().all())
                    base = baseline_ids.get(m, set()) if isinstance(baseline_ids, dict) else set()
                    new_ids = ids_now - base
                    if new_ids:
                        await s.execute(delete(m).where(m.id.in_(new_ids)))
                except Exception:
                    pass
            if baseline_portfolio is not None:
                try:
                    await s.execute(
                        update(Portfolio).where(Portfolio.id == 1).values(**baseline_portfolio)
                    )
                except Exception:
                    pass
            await s.commit()
        await engine.dispose()
    except Exception:
        if engine is not None:
            try:
                await engine.dispose()
            except Exception:
                pass

@pytest_asyncio.fixture
async def db_session():
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        yield session
