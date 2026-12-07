"""Referral attribution, rewards and the partner commission ledger."""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from tests.module_support import (
    ORIGIN,
    clean_modules,
    make_admin,
    set_module_config,
    wallet_balance,
)
from tests.multiuser_support import (
    BASE_URL,
    DEFAULT_PASSWORD,
    async_register,
    configure_auth,
    random_email,
)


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


async def _register_with_code(make_client, code: str | None) -> tuple[AsyncClient, dict]:
    client = await make_client()
    email = random_email("referred")
    payload = {"email": email, "password": DEFAULT_PASSWORD}
    if code:
        payload["referral_code"] = code
    response = await client.post("/api/auth/register", json=payload, headers=ORIGIN)
    assert response.status_code == 201, response.text
    client.headers["X-CSRF-Token"] = client.cookies.get("csrf_token")
    return client, {
        "email": email,
        "id": response.json()["user"]["id"],
        "password": DEFAULT_PASSWORD,
    }


@pytest.mark.asyncio
async def test_referral_code_is_stable_and_unique(make_client, client, account):
    first = await client.get("/api/referrals")
    assert first.status_code == 200
    code = first.json()["code"]
    assert len(code) == 8
    assert (await client.get("/api/referrals")).json()["code"] == code

    other = await make_client()
    other_account = await async_register(other)
    other_code = (await other.get("/api/referrals")).json()["code"]
    assert other_code != code


@pytest.mark.asyncio
async def test_registration_with_code_attributes_once(make_client, client, account):
    code = (await client.get("/api/referrals")).json()["code"]
    referred_client, referred = await _register_with_code(make_client, code)

    mine = (await client.get("/api/referrals")).json()
    assert mine["summary"]["total"] == 1
    assert mine["referrals"][0]["status"] == "pending"
    assert mine["referrals"][0]["referred_user_id"] == referred["id"]

    # The referred account cannot see the referrer's list, only its own code.
    theirs = (await referred_client.get("/api/referrals")).json()
    assert theirs["code"] != code
    assert theirs["summary"]["total"] == 0
    assert theirs["referrals"] == []


@pytest.mark.asyncio
async def test_self_referral_and_invalid_codes_are_ignored(make_client, client, account):
    code = (await client.get("/api/referrals")).json()["code"]

    # Re-registering the same email is rejected; self-referral is tested by a
    # new account that passes the code of an account it does not own only.
    # The service blocks referrer == referred, so use a direct service check
    # after creating an account with an unknown code.
    _, stranger = await _register_with_code(make_client, "NOSUCHCD")
    assert (await client.get("/api/referrals")).json()["summary"]["total"] == 0

    from app.db.session import AsyncSessionLocal
    from app.services import referrals as referral_service

    async with AsyncSessionLocal() as db:
        assert await referral_service.attribute(db, account["id"], code) is None


@pytest.mark.asyncio
async def test_duplicate_attribution_is_ignored(make_client, client, account):
    code = (await client.get("/api/referrals")).json()["code"]
    _, referred = await _register_with_code(make_client, code)

    from app.db.session import AsyncSessionLocal
    from app.services import referrals as referral_service

    async with AsyncSessionLocal() as db:
        # A second write for the same referred account is ignored (and the
        # unique constraint would reject it anyway).
        assert await referral_service.attribute(db, referred["id"], code) is None


@pytest.mark.asyncio
async def test_qualification_and_admin_reward(client, account):
    from app.db.session import AsyncSessionLocal
    from app.services import referrals as referral_service

    await set_module_config("referrals", {"enabled": True, "reward_paise": 10_000, "require_first_trade": True})
    code = (await client.get("/api/referrals")).json()["code"]
    # Register the referred account through the same ASGI app.
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as referred_client:
        response = await referred_client.post(
            "/api/auth/register",
            json={"email": random_email("qual"), "password": DEFAULT_PASSWORD, "referral_code": code},
            headers=ORIGIN,
        )
        assert response.status_code == 201
        referred_id = response.json()["user"]["id"]

    async with AsyncSessionLocal() as db:
        qualified = await referral_service.qualify(db, referred_id)
        assert qualified is not None and qualified.status == "qualified"
        referral_id = qualified.id

    # Not an administrator yet.
    assert (await client.get("/api/admin/referrals")).status_code == 403
    await make_admin(account["id"])

    pending = (await client.get("/api/admin/referrals")).json()
    assert pending["referrals"][0]["status"] == "qualified"

    rewarded = await client.post(
        f"/api/admin/referrals/{referral_id}/review",
        json={"decision": "approve"},
        headers=ORIGIN,
    )
    assert rewarded.status_code == 200, rewarded.text
    assert rewarded.json()["referral"]["status"] == "rewarded"
    assert await wallet_balance(account["id"]) == 10_000

    reversed_resp = await client.post(
        f"/api/admin/referrals/{referral_id}/review",
        json={"decision": "reverse", "note": "duplicate account"},
        headers=ORIGIN,
    )
    assert reversed_resp.status_code == 200
    assert reversed_resp.json()["referral"]["status"] == "reversed"
    assert await wallet_balance(account["id"]) == 0


@pytest.mark.asyncio
async def test_referral_reward_cannot_skip_qualification(client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Referral

    await make_admin(account["id"])
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as other:
        reg = await other.post(
            "/api/auth/register",
            json={"email": random_email("pending-ref"), "password": DEFAULT_PASSWORD},
            headers=ORIGIN,
        )
        other_id = reg.json()["user"]["id"]

    async with AsyncSessionLocal() as db:
        row = Referral(referrer_user_id=account["id"], referred_user_id=other_id,
                       code="X", status="pending", reward_paise=100)
        db.add(row)
        await db.commit()
        await db.refresh(row)
        referral_id = row.id

    response = await client.post(
        f"/api/admin/referrals/{referral_id}/review",
        json={"decision": "approve"},
        headers=ORIGIN,
    )
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_partner_application_approval_and_commission(make_client, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import PartnerCommission
    from app.services import referrals as referral_service

    await set_module_config("partners", {"enabled": True, "default_commission_bps": 2000})
    await set_module_config("referrals", {"enabled": True, "reward_paise": 10_000})

    applied = await client.post("/api/partner/apply", json={"display_name": "Growth Desk"}, headers=ORIGIN)
    assert applied.status_code == 200
    assert applied.json()["partner"]["status"] == "pending"

    dashboard_before = (await client.get("/api/partner")).json()
    assert dashboard_before["partner"]["status"] == "pending"

    await make_admin(account["id"])
    await client.get("/api/admin/partners")
    partner_id = (await client.get("/api/admin/partners")).json()["partners"][0]["id"]

    approved = await client.post(
        f"/api/admin/partners/{partner_id}/review",
        json={"decision": "approve", "commission_rate_bps": 2000},
        headers=ORIGIN,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["partner"]["status"] == "active"
    assert approved.json()["partner"]["commission_rate_bps"] == 2000

    # A qualified referral creates a partner commission (20% of the reward).
    code = (await client.get("/api/referrals")).json()["code"]
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as referred_client:
        reg = await referred_client.post(
            "/api/auth/register",
            json={"email": random_email("partner-ref"), "password": DEFAULT_PASSWORD, "referral_code": code},
            headers=ORIGIN,
        )
        referred_id = reg.json()["user"]["id"]
    async with AsyncSessionLocal() as db:
        await referral_service.qualify(db, referred_id)
        commission = (await db.execute(select(PartnerCommission))).scalars().one()
        assert commission.amount_paise == 2000
        commission_id = commission.id

    listed = (await client.get("/api/admin/partner-commissions")).json()
    assert len(listed["commissions"]) == 1

    credited = await client.post(
        f"/api/admin/partner-commissions/{commission_id}/review",
        json={"decision": "approve"},
        headers=ORIGIN,
    )
    assert credited.status_code == 200, credited.text
    assert credited.json()["commission"]["status"] == "approved"
    assert await wallet_balance(account["id"]) == 2000

    dashboard = (await client.get("/api/partner")).json()
    assert dashboard["partner"]["status"] == "active"
    assert dashboard["commissions"]["approved"]["amount_paise"] == 2000
    assert dashboard["commissions_list"][0]["status"] == "approved"


@pytest.mark.asyncio
async def test_partner_data_is_scoped(make_client, client, account):
    other = await make_client()
    other_account = await async_register(other)
    await client.post("/api/partner/apply", json={"display_name": "One"}, headers=ORIGIN)
    await other.post("/api/partner/apply", json={"display_name": "Two"}, headers=ORIGIN)

    mine = (await client.get("/api/partner")).json()
    theirs = (await other.get("/api/partner")).json()
    assert mine["partner"]["id"] != theirs["partner"]["id"]
    assert mine["partner"]["display_name"] == "One"
    assert theirs["partner"]["display_name"] == "Two"
    assert mine["commissions_list"] == [] and theirs["commissions_list"] == []
