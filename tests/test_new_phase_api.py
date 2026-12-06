import os
import sys
import secrets
import asyncio

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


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


@pytest_asyncio.fixture
async def authed_client(configured_auth, monkeypatch):
    import app.main as main_mod
    monkeypatch.setattr(main_mod, "start_scheduler", lambda: None)
    monkeypatch.setattr(main_mod, "stop_scheduler", lambda: None)
    monkeypatch.setattr(main_mod, "_check_watchlist_health", lambda: None)
    from app.main import app
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        login = await client.post("/api/auth/login", json={"password": configured_auth},
                                  headers={"Origin": "http://testserver"})
        assert login.status_code == 200, login.text
        yield client


@pytest.mark.asyncio
async def test_market_intervals(authed_client):
    r = await authed_client.get("/api/market/intervals", headers={"Origin": "http://testserver"})
    assert r.status_code == 200
    assert "15m" in r.json()["intervals"]


@pytest.mark.asyncio
async def test_strategies_list(authed_client):
    r = await authed_client.get("/api/strategies/", headers={"Origin": "http://testserver"})
    assert r.status_code == 200
    assert r.json()["count"] >= 6


@pytest.mark.asyncio
async def test_watchlist_crud(authed_client, monkeypatch):
    # mock get_quote to avoid network
    async def fake_quote(symbol, interval="15m"):
        from app.services.market_data import Quote
        from datetime import datetime, timezone
        return Quote(symbol=symbol, last_price=100.0, change_pct=1.0, volume=1000,
                     timestamp="2024-01-01", fetched_at=datetime.now(timezone.utc),
                     source="live", is_stale=False)

    import app.api.watchlist as wl
    monkeypatch.setattr(wl, "get_quote", fake_quote)

    r = await authed_client.post("/api/watchlist/", json={"symbol": "TESTSYM.NS"},
                                 headers={"Origin": "http://testserver"})
    assert r.status_code == 200, r.text
    r = await authed_client.get("/api/watchlist/", headers={"Origin": "http://testserver"})
    assert r.status_code == 200
    assert any(i["symbol"] == "TESTSYM.NS" for i in r.json())
    r = await authed_client.delete("/api/watchlist/TESTSYM.NS", headers={"Origin": "http://testserver"})
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_alerts_crud(authed_client):
    r = await authed_client.post("/api/alerts/", json={"symbol": "RELIANCE.NS", "alert_type": "price",
                                                       "condition": "above", "threshold": 100.0},
                                 headers={"Origin": "http://testserver"})
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    r = await authed_client.get("/api/alerts/", headers={"Origin": "http://testserver"})
    assert r.status_code == 200
    r = await authed_client.post(f"/api/alerts/{aid}/toggle", headers={"Origin": "http://testserver"})
    assert r.status_code == 200
    r = await authed_client.delete(f"/api/alerts/{aid}", headers={"Origin": "http://testserver"})
    assert r.status_code == 200
