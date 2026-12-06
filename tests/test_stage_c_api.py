import os
import sys
import secrets
import asyncio
from datetime import datetime, timedelta

import pytest
import pytest_asyncio

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from httpx import AsyncClient, ASGITransport


# Test-record tracking and baseline capture. Cleanup is restricted to records
# created during this test run (tracked IDs) so pre-existing data is never
# touched. The portfolio is restored to its captured baseline, not to a
# hardcoded default.
_CREATED_SIGNAL_IDS: set = set()
_CREATED_POSITION_IDS: set = set()
_BASELINE_PORTFOLIO = None
_BASELINE_POSITION_IDS = set()
_BASELINE_SIGNAL_IDS = set()
_BASELINE_CAPTURED = False
_RECORD_BASELINE_CAPTURED = False


async def _ensure_baseline(db):
    global _BASELINE_PORTFOLIO, _BASELINE_POSITION_IDS, _BASELINE_SIGNAL_IDS, _BASELINE_CAPTURED, _RECORD_BASELINE_CAPTURED
    from app.models.portfolio import Portfolio
    from app.models.position import Position
    from app.models.signal import SignalHistory
    from sqlalchemy import select
    from app.services.paper_trading import get_or_create_portfolio

    await get_or_create_portfolio(db)
    await db.commit()
    if _BASELINE_PORTFOLIO is None:
        p = (await db.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
        _BASELINE_PORTFOLIO = {
            "available_capital": p.available_capital,
            "total_realized_pnl": p.total_realized_pnl,
            "total_trades": p.total_trades,
            "winning_trades": p.winning_trades,
            "virtual_capital": p.virtual_capital,
        }
    if not _RECORD_BASELINE_CAPTURED:
        _BASELINE_POSITION_IDS = set((await db.execute(select(Position.id))).scalars().all())
        _BASELINE_SIGNAL_IDS = set((await db.execute(select(SignalHistory.id))).scalars().all())
        _RECORD_BASELINE_CAPTURED = True
    _BASELINE_CAPTURED = True


async def _cleanup_test_records(db):
    """Remove only records created during this test run and restore the
    portfolio to its captured baseline. Never deletes pre-existing rows."""
    global _CREATED_SIGNAL_IDS, _CREATED_POSITION_IDS
    await _ensure_baseline(db)
    from app.models.position import Position
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio
    from sqlalchemy import delete, update, or_

    sig_ids = list(_CREATED_SIGNAL_IDS)
    pos_ids = list(_CREATED_POSITION_IDS)
    if sig_ids or pos_ids:
        conditions = []
        if sig_ids:
            conditions.append(Position.signal_id.in_(sig_ids))
        if pos_ids:
            conditions.append(Position.id.in_(pos_ids))
        if conditions:
            await db.execute(delete(Position).where(or_(*conditions)))
    if sig_ids:
        await db.execute(delete(SignalHistory).where(SignalHistory.id.in_(sig_ids)))
    if _BASELINE_PORTFOLIO is not None:
        await db.execute(
            update(Portfolio).where(Portfolio.id == 1).values(**_BASELINE_PORTFOLIO)
        )
    await db.commit()
    _CREATED_SIGNAL_IDS = set()
    _CREATED_POSITION_IDS = set()


async def _make_signal(symbol, direction="BUY", tier="INSTITUTIONAL",
                      entry=100.0, stop=95.0, target=110.0):
    from app.models.signal import SignalHistory
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as s:
        sig = SignalHistory(
            symbol=symbol, asset_type="STOCK", signal_type=direction,
            entry_price=entry, stop_loss=stop, target=target, atr_value=1.0,
            market_regime="BULLISH", tier=tier,
        )
        s.add(sig)
        await s.commit()
        await s.refresh(sig)
        _CREATED_SIGNAL_IDS.add(sig.id)
        return sig.id


@pytest.fixture
def configured_auth(monkeypatch):
    from app.config import settings
    from app.core.auth import clear_login_failures, hash_password

    password = secrets.token_urlsafe(24)
    monkeypatch.setattr(settings, "AUTH_PASSWORD_HASH", hash_password(password))
    monkeypatch.setattr(settings, "AUTH_SESSION_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    clear_login_failures("testclient")
    return password


@pytest_asyncio.fixture(autouse=True)
async def _autouse_reset():
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as s:
        await _cleanup_test_records(s)
    yield
    async with AsyncSessionLocal() as s:
        await _cleanup_test_records(s)


@pytest_asyncio.fixture
async def authed_client(configured_auth, monkeypatch):
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "start_scheduler", lambda: None)
    monkeypatch.setattr(main_mod, "stop_scheduler", lambda: None)
    monkeypatch.setattr(main_mod, "_check_watchlist_health", lambda: None)

    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        login = await client.post(
            "/api/auth/login",
            json={"password": configured_auth},
            headers={"Origin": "http://testserver"},
        )
        assert login.status_code == 200, login.text
        yield client


# ---------- Auth ----------

@pytest.mark.asyncio
async def test_auth_protected_access(authed_client):
    r = await authed_client.get("/api/portfolio/", headers={"Origin": "http://testserver"})
    assert r.status_code == 200

    from app.main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        r2 = await c.get("/api/portfolio/", headers={"Origin": "http://testserver"})
        assert r2.status_code == 401


# ---------- Valid entries ----------

@pytest.mark.asyncio
async def test_valid_buy_entry(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_id = await _make_signal("BUYVALID.NS", "BUY")
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "OPEN"
    assert data["symbol"] == "BUYVALID.NS"


@pytest.mark.asyncio
async def test_valid_sell_entry(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_id = await _make_signal("SELLVALID.NS", "SELL", entry=100.0, stop=105.0, target=90.0)
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "OPEN"
    assert data["symbol"] == "SELLVALID.NS"


# ---------- Invalid levels ----------

@pytest.mark.asyncio
async def test_invalid_buy_levels(authed_client):
    sig_id = await _make_signal("BADBUY.NS", "BUY", entry=100.0, stop=105.0, target=110.0)
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_invalid_sell_levels(authed_client):
    sig_id = await _make_signal("BADSELL.NS", "SELL", entry=100.0, stop=95.0, target=110.0)
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 400


# ---------- Quote validation ----------

@pytest.mark.asyncio
async def test_stale_quote_rejection(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return False, "Quote is stale (400s old)"

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_id = await _make_signal("STALE.NS", "BUY")
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 400
    assert "stale" in r.json()["detail"].lower()


@pytest.mark.asyncio
async def test_quote_deviation_rejection(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return False, "Entry price deviates 5.00% from latest quote"

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_id = await _make_signal("DEVIATION.NS", "BUY")
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 400
    assert "deviates" in r.json()["detail"].lower()


# ---------- Duplicate / concurrency ----------

@pytest.mark.asyncio
async def test_duplicate_open_symbol_409(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig1 = await _make_signal("DUP.NS", "BUY")
    r1 = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig1},
        headers={"Origin": "http://testserver"},
    )
    assert r1.status_code == 200, r1.text

    sig2 = await _make_signal("DUP.NS", "BUY")
    r2 = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig2},
        headers={"Origin": "http://testserver"},
    )
    assert r2.status_code == 409


@pytest.mark.asyncio
async def test_concurrent_same_symbol(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig1 = await _make_signal("RACE.NS", "BUY")
    sig2 = await _make_signal("RACE.NS", "BUY")

    r1, r2 = await asyncio.gather(
        authed_client.post("/api/portfolio/positions/open", json={"signal_id": sig1}, headers={"Origin": "http://testserver"}),
        authed_client.post("/api/portfolio/positions/open", json={"signal_id": sig2}, headers={"Origin": "http://testserver"}),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409], (r1.status_code, r1.text, r2.status_code, r2.text)


@pytest.mark.asyncio
async def test_concurrent_capital_reservation(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select, func
    from app.models.portfolio import Portfolio

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_ids = []
    for i in range(6):
        sid = await _make_signal(f"LIMIT{i}.NS", "BUY")
        sig_ids.append(sid)

    async def worker(sid):
        return await authed_client.post(
            "/api/portfolio/positions/open",
            json={"signal_id": sid},
            headers={"Origin": "http://testserver"},
        )

    responses = await asyncio.gather(*[worker(s) for s in sig_ids])
    successes = [r for r in responses if r.status_code == 200]
    rejected = [r for r in responses if r.status_code == 400]

    async with AsyncSessionLocal() as s:
        portfolio = (await s.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
        assert portfolio.available_capital >= 0
        pos_count = (await s.execute(select(func.count()).select_from(__import__("app.models.position", fromlist=["Position"]).Position))).scalar()
        # Account for any pre-existing positions rather than assuming an empty DB.
        assert (pos_count - len(_BASELINE_POSITION_IDS)) == len(successes)


# ---------- Failed entry ----------

@pytest.mark.asyncio
async def test_failed_entry_leaves_state(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select, func
    from app.models.portfolio import Portfolio
    from app.models.position import Position

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    # zero capital
    async with AsyncSessionLocal() as s:
        from sqlalchemy import update
        await s.execute(update(Portfolio).where(Portfolio.id == 1).values(available_capital=0.0))
        await s.commit()

    sig_id = await _make_signal("NOCAP.NS", "BUY")
    before_capital = 0.0
    from app.db.session import AsyncSessionLocal as _ALS
    async with _ALS() as _s:
        from sqlalchemy import select as _sel, func as _func
        from app.models.position import Position as _P
        before_positions = (await _s.execute(_sel(_func.count()).select_from(_P))).scalar()

    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 400

    async with AsyncSessionLocal() as s:
        portfolio = (await s.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
        assert portfolio.available_capital == before_capital
        pos_count = (await s.execute(select(func.count()).select_from(Position))).scalar()
        assert pos_count == before_positions


# ---------- Manual close ----------

@pytest.mark.asyncio
async def test_close_rejects_stale_quote(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_id = await _make_signal("CLOSESTALE.NS", "BUY")
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 200, r.text
    pos_id = r.json()["id"]

    async def fake_resolve(symbol):
        return {
            "price": 100.0, "source": "test",
            "fetched_at": datetime.utcnow() - timedelta(hours=1),
            "slippage_bps": None, "error": None,
        }

    monkeypatch.setattr(portfolio_api, "resolve_market_exit_price", fake_resolve)

    r2 = await authed_client.post(
        f"/api/portfolio/positions/{pos_id}/close",
        headers={"Origin": "http://testserver"},
    )
    assert r2.status_code == 400, r2.text
    assert "stale" in r2.json()["detail"].lower()


@pytest.mark.asyncio
async def test_close_rejects_unavailable_quote(authed_client, monkeypatch):
    from app.api import portfolio as portfolio_api

    async def fake_validate(symbol, entry):
        return True, None

    monkeypatch.setattr(portfolio_api, "validate_entry_quote", fake_validate)

    sig_id = await _make_signal("CLOSEUNAV.NS", "BUY")
    r = await authed_client.post(
        "/api/portfolio/positions/open",
        json={"signal_id": sig_id},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 200, r.text
    pos_id = r.json()["id"]

    async def fake_resolve(symbol):
        return {
            "price": None, "source": None,
            "fetched_at": None, "slippage_bps": None,
            "error": "no data",
        }

    monkeypatch.setattr(portfolio_api, "resolve_market_exit_price", fake_resolve)

    r2 = await authed_client.post(
        f"/api/portfolio/positions/{pos_id}/close",
        headers={"Origin": "http://testserver"},
    )
    assert r2.status_code == 503, r2.text


# ---------- Cleanup isolation regression ----------

@pytest.mark.asyncio
async def test_cleanup_preserves_preexisting_records(authed_client):
    from app.db.session import AsyncSessionLocal
    from app.models.signal import SignalHistory
    from app.models.position import Position
    from sqlalchemy import select, delete

    async with AsyncSessionLocal() as s:
        await _ensure_baseline(s)
        sentinel_sig = SignalHistory(
            symbol="SENTINEL.NS", asset_type="STOCK", signal_type="BUY",
            entry_price=100.0, stop_loss=95.0, target=110.0, atr_value=1.0,
            market_regime="BULLISH", tier="INSTITUTIONAL",
        )
        s.add(sentinel_sig)
        await s.commit()
        await s.refresh(sentinel_sig)
        sentinel_sig_id = sentinel_sig.id
        sentinel_pos = Position(
            signal_id=sentinel_sig_id, symbol="SENTINEL.NS",
            entry_price=100.0, quantity=1, stop_loss=95.0, target=110.0, status="OPEN",
        )
        s.add(sentinel_pos)
        await s.commit()
        await s.refresh(sentinel_pos)
        sentinel_pos_id = sentinel_pos.id

    tracked_sig_id = await _make_signal("TRACKED.NS", "BUY")

    async with AsyncSessionLocal() as s:
        await _cleanup_test_records(s)

    async with AsyncSessionLocal() as s:
        assert await s.get(SignalHistory, tracked_sig_id) is None
        assert await s.get(SignalHistory, sentinel_sig_id) is not None
        assert await s.get(Position, sentinel_pos_id) is not None

    # Leave the DB exactly as baseline.
    async with AsyncSessionLocal() as s:
        await s.execute(delete(Position).where(Position.id == sentinel_pos_id))
        await s.execute(delete(SignalHistory).where(SignalHistory.id == sentinel_sig_id))
        await s.commit()


# ---------- Baseline cleanup verification ----------

@pytest.mark.asyncio
async def test_z_baseline_restored(authed_client):
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select, func
    from app.models.position import Position
    from app.models.signal import SignalHistory
    from app.models.portfolio import Portfolio

    async with AsyncSessionLocal() as s:
        await _ensure_baseline(s)
        await _cleanup_test_records(s)
    async with AsyncSessionLocal() as s:
        pos_count = (await s.execute(select(func.count()).select_from(Position))).scalar()
        sig_count = (await s.execute(select(func.count()).select_from(SignalHistory))).scalar()
        portfolio = (await s.execute(select(Portfolio).where(Portfolio.id == 1))).scalar_one()
        # No tracked test records remain
        assert _CREATED_SIGNAL_IDS == set(), f"tracked signals remain: {_CREATED_SIGNAL_IDS}"
        assert _CREATED_POSITION_IDS == set(), f"tracked positions remain: {_CREATED_POSITION_IDS}"
        # Pre-existing baseline records are unchanged
        assert pos_count == len(_BASELINE_POSITION_IDS), f"positions changed: {pos_count} vs {len(_BASELINE_POSITION_IDS)}"
        assert sig_count == len(_BASELINE_SIGNAL_IDS), f"signals changed: {sig_count} vs {len(_BASELINE_SIGNAL_IDS)}"
        assert portfolio.available_capital == _BASELINE_PORTFOLIO["available_capital"]
        assert portfolio.total_trades == _BASELINE_PORTFOLIO["total_trades"]
