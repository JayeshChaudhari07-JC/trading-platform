"""Broker linking: catalogue, OAuth state, encrypted credentials, revocation.

The tests prove the honest-failure rules: a catalogue entry is not a
connection, unconfigured providers refuse to link, state is single-use, and no
token material ever reaches the API response.
"""
from datetime import datetime

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from tests.multiuser_support import BASE_URL, async_register, configure_auth, random_email

ORIGIN = {"Origin": BASE_URL}


@pytest.fixture
def configured_auth(monkeypatch):
    return configure_auth(monkeypatch)


@pytest_asyncio.fixture
async def make_client(configured_auth):
    from app.main import app

    opened = []

    async def _make():
        client = AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL)
        opened.append(client)
        return client

    yield _make
    for client in opened:
        await client.aclose()


@pytest_asyncio.fixture
async def client(make_client):
    return await make_client()


@pytest_asyncio.fixture
async def account(client):
    return await async_register(client)


async def _broker_id(code: str) -> int:
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker
    from app.services.brokers import ensure_catalogue

    async with AsyncSessionLocal() as db:
        await ensure_catalogue(db)
        return (await db.execute(select(Broker.id).where(Broker.code == code))).scalar_one()


async def _configure_broker(code: str, **values) -> int:
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker

    broker_id = await _broker_id(code)
    async with AsyncSessionLocal() as db:
        await db.execute(update(Broker).where(Broker.id == broker_id).values(**values))
        await db.commit()
    return broker_id


@pytest.mark.asyncio
async def test_catalogue_requires_authentication(make_client):
    anon = await make_client()
    assert (await anon.get("/api/brokers/catalog")).status_code == 401


async def _reset_brokers() -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker
    from app.services.brokers import ensure_catalogue

    async with AsyncSessionLocal() as db:
        await ensure_catalogue(db)
        await db.execute(
            update(Broker).values(
                enabled=False, maintenance=False,
                oauth_configured=False, api_key_configured=False,
            )
        )
        await db.commit()


@pytest.mark.asyncio
async def test_catalogue_entries_are_not_connections(client, account):
    await _reset_brokers()
    response = await client.get("/api/brokers/catalog")
    assert response.status_code == 200
    body = response.json()
    assert len(body["brokers"]) >= 6
    assert body["providers"]["oauth_client_configured"] is False
    for broker in body["brokers"]:
        assert broker["linkable"] is False
        assert broker["blocked_reason"]
        assert "enabled" in broker or broker["enabled"] is False
    assert body["linkable_count"] == 0


@pytest.mark.asyncio
async def test_link_start_refuses_when_client_is_not_configured(client, account):
    broker_id = await _configure_broker("zerodha", enabled=True, oauth_configured=True)
    response = await client.post("/api/brokers/link/start", json={"broker_id": broker_id}, headers=ORIGIN)
    assert response.status_code == 503
    assert "BROKER_OAUTH_CLIENT_ID" in response.json()["detail"]


@pytest.mark.asyncio
async def test_disabled_broker_is_rejected(client, account):
    await _reset_brokers()
    broker_id = await _broker_id("upstox")
    response = await client.post("/api/brokers/link/start", json={"broker_id": broker_id}, headers=ORIGIN)
    assert response.status_code == 409
    assert "disabled" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_full_oauth_flow_stores_encrypted_tokens_and_rejects_replay(
    client, account, monkeypatch
):
    from app.config import settings
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerAccount

    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_ID", "client-abc")
    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_SECRET", "secret-xyz")
    broker_id = await _configure_broker(
        "zerodha", enabled=True, maintenance=False, oauth_configured=True
    )

    calls = []

    async def fake_exchange(broker, code, redirect_uri, verifier):
        calls.append((code, verifier))
        return {
            "access_token": "access-token-plaintext",
            "refresh_token": "refresh-token-plaintext",
            "expires_in": 3600,
            "user_id": "AB1234",
            "scope": "holdings positions",
        }

    from app.services import brokers as broker_service

    monkeypatch.setattr(broker_service, "_exchange_code", fake_exchange)

    start = await client.post("/api/brokers/link/start", json={"broker_id": broker_id}, headers=ORIGIN)
    assert start.status_code == 200, start.text
    url = start.json()["authorization_url"]
    assert url.startswith("https://kite.zerodha.com/connect/login?")
    assert "code_challenge=" in url and "state=" in url and "code_challenge_method=S256" in url
    state = url.split("state=")[1].split("&")[0]

    callback = await client.get(f"/api/brokers/link/callback?state={state}&code=abc123")
    assert callback.status_code == 303
    assert callback.headers["location"] == "/app/broker-linking?link=connected"
    assert calls and calls[0][1], "PKCE verifier must be sent to the token endpoint"

    links = (await client.get("/api/brokers/links")).json()["links"]
    assert len(links) == 1
    link = links[0]
    assert link["status"] == "connected"
    assert link["broker_code"] == "zerodha"
    assert link["account_ref"] == "AB1234"
    assert link["consent_at"] and link["consent_version"]
    assert link["has_credentials"] is True
    # No token material is ever serialized.
    assert "access-token-plaintext" not in str(links)
    assert "refresh-token-plaintext" not in str(links)

    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(BrokerAccount))).scalars().one()
        assert row.access_token_enc and row.access_token_enc != "access-token-plaintext"
        assert row.refresh_token_enc and row.refresh_token_enc != "refresh-token-plaintext"
        from app.services import crypto

        assert crypto.decrypt_secret(row.access_token_enc) == "access-token-plaintext"

    replay = await client.get(f"/api/brokers/link/callback?state={state}&code=abc123")
    assert replay.status_code == 303
    assert "link=expired" in replay.headers["location"]


@pytest.mark.asyncio
async def test_callback_rejects_unknown_state_and_denied_consent(client, account, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_ID", "client-abc")
    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_SECRET", "secret-xyz")
    await _configure_broker("zerodha", enabled=True, oauth_configured=True)

    unknown = await client.get("/api/brokers/link/callback?state=forged&code=x")
    assert unknown.status_code == 303
    assert "link=" in unknown.headers["location"]
    assert "connected" not in unknown.headers["location"]

    denied = await client.get("/api/brokers/link/callback?error=access_denied")
    assert denied.status_code == 303
    assert "link=denied" in denied.headers["location"]


@pytest.mark.asyncio
async def test_api_key_link_stays_unverified_and_encrypts_secrets(client, account, monkeypatch):
    from app.config import settings
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerAccount

    broker_id = await _configure_broker(
        "angelone", enabled=True, api_key_configured=True
    )

    response = await client.post(
        "/api/brokers/link/api-key",
        json={"broker_id": broker_id, "api_key": "key-123456", "api_secret": "secret-98765"},
        headers=ORIGIN,
    )
    assert response.status_code == 200, response.text
    link = response.json()["link"]
    assert link["status"] == "pending_verification"
    assert response.json()["verification"] == "unverified"

    async with AsyncSessionLocal() as db:
        row = (await db.execute(
            select(BrokerAccount).where(BrokerAccount.id == link["id"])
        )).scalars().one()
        assert row.user_id == account["id"]
        assert row.access_token_enc != "key-123456"
        assert row.refresh_token_enc != "secret-98765"

    health = await client.post(f"/api/brokers/{link['id']}/health", headers=ORIGIN)
    assert health.status_code == 200
    assert health.json()["status"] == "unverified"
    assert "cannot be confirmed" in health.json()["detail"]

    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_ID", "client-abc")
    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_SECRET", "secret-xyz")
    oauth_broker = await _configure_broker("upstox", enabled=True, oauth_configured=True)
    wrong = await client.post(
        "/api/brokers/link/api-key",
        json={"broker_id": oauth_broker, "api_key": "key-123", "api_secret": "secret-123"},
        headers=ORIGIN,
    )
    assert wrong.status_code == 400


@pytest.mark.asyncio
async def test_revoke_clears_credentials_and_writes_audit(client, account, monkeypatch):
    from app.config import settings
    from app.db.session import AsyncSessionLocal
    from app.models.modules import AuditLog, BrokerAccount

    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_ID", "client-abc")
    monkeypatch.setattr(settings, "BROKER_OAUTH_CLIENT_SECRET", "secret-xyz")
    broker_id = await _configure_broker("zerodha", enabled=True, oauth_configured=True)

    async def fake_exchange(broker, code, redirect_uri, verifier):
        return {"access_token": "tok", "expires_in": 60, "user_id": "U1"}

    from app.services import brokers as broker_service

    monkeypatch.setattr(broker_service, "_exchange_code", fake_exchange)
    start = await client.post("/api/brokers/link/start", json={"broker_id": broker_id}, headers=ORIGIN)
    state = start.json()["authorization_url"].split("state=")[1].split("&")[0]
    await client.get(f"/api/brokers/link/callback?state={state}&code=ok")

    link_id = (await client.get("/api/brokers/links")).json()["links"][0]["id"]
    deleted = await client.delete(f"/api/brokers/{link_id}/link", headers=ORIGIN)
    assert deleted.status_code == 200
    assert deleted.json()["link"]["status"] == "revoked"
    assert deleted.json()["link"]["has_credentials"] is False

    async with AsyncSessionLocal() as db:
        row = (await db.execute(
            select(BrokerAccount).where(BrokerAccount.id == link_id)
        )).scalars().one()
        assert row.access_token_enc is None and row.refresh_token_enc is None
        actions = [a.action for a in (await db.execute(select(AuditLog))).scalars().all()]
        assert "broker.linked" in actions and "broker.revoked" in actions


@pytest.mark.asyncio
async def test_foreign_link_id_is_not_found(make_client, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerAccount

    other = await make_client()
    other_account = await async_register(other)
    broker_id = await _broker_id("dhan")
    async with AsyncSessionLocal() as db:
        link = BrokerAccount(user_id=other_account["id"], broker_id=broker_id, status="connected")
        db.add(link)
        await db.commit()
        await db.refresh(link)
        link_id = link.id

    assert (await client.delete(f"/api/brokers/{link_id}/link", headers=ORIGIN)).status_code == 404
    assert (await client.post(f"/api/brokers/{link_id}/health", headers=ORIGIN)).status_code == 404


@pytest.mark.asyncio
async def test_trade_attribution_is_idempotent(client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerAccount
    from app.services import brokers as broker_service

    broker_id = await _broker_id("dhan")
    async with AsyncSessionLocal() as db:
        link = BrokerAccount(
            user_id=account["id"], broker_id=broker_id, status="pending_verification"
        )
        db.add(link)
        await db.commit()
        await db.refresh(link)

        first, created = await broker_service.record_trade(
            db,
            broker_account_id=link.id,
            user_id=account["id"],
            external_trade_id="BRK-1",
            symbol="INFY.NS",
            brokerage_paise=2500,
            executed_at=datetime.utcnow(),
        )
        second, created_again = await broker_service.record_trade(
            db,
            broker_account_id=link.id,
            user_id=account["id"],
            external_trade_id="BRK-1",
            symbol="INFY.NS",
            brokerage_paise=2500,
            executed_at=datetime.utcnow(),
        )
        await db.commit()
        assert created is True and created_again is False
        assert first.id == second.id

    trades = await client.get("/api/brokers/trades")
    assert trades.status_code == 200
    assert trades.json()["count"] == 1
    assert trades.json()["trades"][0]["external_trade_id"] == "BRK-1"
