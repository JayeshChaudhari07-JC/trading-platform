"""Administrator overview, audit trail, reconciliation and notifications."""
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from tests.module_support import (
    ORIGIN,
    clean_modules,
    create_broker_link,
    fund_wallet,
    make_admin,
    set_module_config,
    wallet_balance,
)
from tests.multiuser_support import BASE_URL, async_register, configure_auth, random_email


@pytest.fixture
def configured_auth(monkeypatch):
    return configure_auth(monkeypatch)


@pytest_asyncio.fixture(autouse=True)
async def _clean():
    await clean_modules()
    yield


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


ADMIN_PATHS = [
    ("GET", "/api/admin/overview"),
    ("GET", "/api/admin/brokers"),
    ("GET", "/api/admin/cashback"),
    ("GET", "/api/admin/withdrawals"),
    ("GET", "/api/admin/bank-accounts"),
    ("GET", "/api/admin/referrals"),
    ("GET", "/api/admin/partners"),
    ("GET", "/api/admin/partner-commissions"),
    ("GET", "/api/admin/audit"),
    ("GET", "/api/admin/config"),
    ("GET", "/api/admin/reconciliation"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", ADMIN_PATHS)
async def test_every_admin_module_endpoint_requires_admin(client, account, method, path):
    response = await client.request(method, path)
    assert response.status_code == 403, path
    assert response.json()["detail"] == "Administrator access required."


@pytest.mark.asyncio
async def test_admin_writes_require_admin(client, account):
    assert (await client.patch("/api/admin/config", json={"key": "cashback", "value": {"enabled": True}}, headers=ORIGIN)).status_code == 403
    assert (await client.patch("/api/admin/brokers/1", json={"enabled": True}, headers=ORIGIN)).status_code == 403
    assert (await client.post("/api/admin/reconciliation", json={}, headers=ORIGIN)).status_code == 403
    assert (await client.post("/api/admin/cashback/1/review", json={"decision": "approve"}, headers=ORIGIN)).status_code == 403


@pytest.mark.asyncio
async def test_overview_reports_real_state_and_honest_blockers(client, account):
    await make_admin(account["id"])
    await create_broker_link(account["id"], status="pending_verification")
    await fund_wallet(account["id"], 12_345, "overview-1")

    response = await client.get("/api/admin/overview")
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["accounts"]["total"] >= 1
    assert data["accounts"]["admins"] >= 1
    assert data["brokers"]["catalogue"] >= 6
    assert data["brokers"]["connected_links"] == 0
    assert data["wallet"]["total_balances_paise"] >= 12_345
    assert data["system"]["database"] is True

    modules = {m["key"]: m for m in data["modules"]}
    assert modules["brokers"]["state"] == "blocked"
    assert modules["withdrawals"]["state"] == "blocked"
    assert modules["cashback"]["state"] == "disabled"
    assert modules["notifications"]["state"] == "in_app"

    warnings = " ".join(data["warnings"])
    assert "broker" in warnings.lower()
    assert "payout" in warnings.lower()


@pytest.mark.asyncio
async def test_config_changes_are_audited_and_effective(client, account):
    await make_admin(account["id"])
    before = (await client.get("/api/admin/config")).json()["config"]
    assert before["cashback"]["enabled"] is False

    updated = await client.patch(
        "/api/admin/config", json={"key": "cashback", "value": {"enabled": True, "rate_bps": 750}}, headers=ORIGIN
    )
    assert updated.status_code == 200
    assert updated.json()["value"]["enabled"] is True
    assert updated.json()["value"]["rate_bps"] == 750

    overview = (await client.get("/api/admin/overview")).json()
    assert {m["key"]: m for m in overview["modules"]}["cashback"]["state"] == "active"

    audit = (await client.get("/api/admin/audit")).json()["events"]
    assert any(e["action"] == "config.update" and e["actor_email"] == account["email"] for e in audit)

    unknown = await client.patch("/api/admin/config", json={"key": "nope", "value": {}}, headers=ORIGIN)
    assert unknown.status_code == 400


@pytest.mark.asyncio
async def test_broker_gate_change_is_audited_but_does_not_claim_a_connection(client, account):
    await make_admin(account["id"])
    brokers = (await client.get("/api/admin/brokers")).json()["brokers"]
    broker = next(b for b in brokers if b["code"] == "zerodha")

    patched = await client.patch(
        f"/api/admin/brokers/{broker['id']}", json={"enabled": True, "oauth_configured": True}, headers=ORIGIN
    )
    assert patched.status_code == 200
    body = patched.json()["broker"]
    # Local flags are set, but without the deployment's OAuth client the broker
    # must still be reported as blocked, not linkable.
    assert body["enabled"] is True
    assert body["linkable"] is False
    assert "BROKER_OAUTH_CLIENT_ID" in body["blocked_reason"]

    audit = (await client.get("/api/admin/audit")).json()["events"]
    assert any(e["action"] == "broker.registry_updated" for e in audit)


@pytest.mark.asyncio
async def test_user_search_and_pagination(client, account):
    await make_admin(account["id"])
    from app.main import app

    target_email = random_email("findme")
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as other:
        assert (await other.post(
            "/api/auth/register",
            json={"email": target_email, "password": "Correct-Horse-Battery-9"},
            headers=ORIGIN,
        )).status_code == 201

    found = (await client.get(f"/api/admin/users?search={target_email}")).json()
    assert found["total"] == 1
    assert found["items"][0]["email"] == target_email
    assert "password_hash" not in str(found)

    page = (await client.get("/api/admin/users?limit=1&offset=1")).json()
    assert page["limit"] == 1 and page["offset"] == 1
    assert len(page["items"]) <= 1


@pytest.mark.asyncio
async def test_reconciliation_matches_only_real_ledger_rows(client, account):
    from app.db.session import AsyncSessionLocal
    from app.services import ledger

    await make_admin(account["id"])
    await fund_wallet(account["id"], 25_000, "R1")

    now = datetime.utcnow()
    payload = {
        "source": "payment",
        "statement_ref": "STMT-1",
        "period_start": (now - timedelta(days=1)).isoformat(),
        "period_end": now.isoformat(),
        "opening_paise": 0,
        "closing_paise": 25_000,
        "rows": [
            {"ref": "R1", "amount_paise": 25_000},
            {"ref": "MISSING", "amount_paise": 9_999},
            {"ref": "R1", "amount_paise": 25_000},
        ],
    }
    imported = await client.post("/api/admin/reconciliation", json=payload, headers=ORIGIN)
    assert imported.status_code == 200, imported.text
    batch = imported.json()["batch"]
    items = imported.json()["items"]
    assert batch["status"] == "exceptions"
    statuses = [i["status"] for i in items]
    assert statuses.count("matched") == 1
    assert statuses.count("unmatched") == 1
    assert statuses.count("duplicate") == 1
    assert any(i["internal_ref"] and i["internal_ref"].startswith("wallet_transaction:") for i in items)

    cannot_close = await client.post(f"/api/admin/reconciliation/{batch['id']}/close", headers=ORIGIN)
    assert cannot_close.status_code == 409

    clean = await client.post(
        "/api/admin/reconciliation",
        json={**payload, "rows": [{"ref": "R1", "amount_paise": 25_000}]},
        headers=ORIGIN,
    )
    assert clean.status_code == 200
    assert clean.json()["batch"]["status"] == "matched"
    closed = await client.post(f"/api/admin/reconciliation/{clean.json()['batch']['id']}/close", headers=ORIGIN)
    assert closed.status_code == 200
    assert closed.json()["batch"]["status"] == "closed"

    no_statement = await client.post(
        "/api/admin/reconciliation", json={**payload, "rows": []}, headers=ORIGIN
    )
    assert no_statement.status_code == 422  # schema requires at least one row


@pytest.mark.asyncio
async def test_alert_evaluation_creates_one_notification_per_trigger(client, account, make_client):
    from app.db.session import AsyncSessionLocal
    from app.services import alerts as alert_service

    created = await client.post(
        "/api/alerts/",
        json={"symbol": "INFY.NS", "alert_type": "price", "condition": "above", "threshold": 100},
        headers=ORIGIN,
    )
    assert created.status_code == 200

    async with AsyncSessionLocal() as db:
        assert await alert_service.evaluate_alerts_for_symbol(db, "INFY.NS", 101.0) == 1
        # Same minute, already triggered: no duplicate notification.
        assert await alert_service.evaluate_alerts_for_symbol(db, "INFY.NS", 101.5) == 0

    listing = (await client.get("/api/notifications")).json()
    assert listing["unread"] == 1
    assert len(listing["notifications"]) == 1
    assert "INFY.NS" in listing["notifications"][0]["title"]
    assert listing["channels"]["in_app"] is True
    assert listing["channels"]["email"] is False
    assert listing["channels"]["push"] is False
    assert listing["channels"]["configured"] == {"email": False, "push": False}

    notification_id = listing["notifications"][0]["id"]
    assert (await client.post(f"/api/notifications/{notification_id}/read", headers=ORIGIN)).status_code == 200
    assert (await client.get("/api/notifications/unread-count")).json()["unread"] == 0

    other = await make_client()
    other_account = await async_register(other)
    assert (await other.post(f"/api/notifications/{notification_id}/read", headers=ORIGIN)).status_code == 404
    assert (await other.get("/api/notifications")).json()["notifications"] == []


@pytest.mark.asyncio
async def test_audit_log_survives_and_is_admin_only(client, account):
    await make_admin(account["id"])
    await set_module_config("cashback", {"enabled": True})
    events = (await client.get("/api/admin/audit")).json()["events"]
    assert events
    assert all("created_at" in e for e in events)
    # There is no route that edits or deletes audit rows.
    assert (await client.delete("/api/admin/audit", headers=ORIGIN)).status_code in (404, 405)
