"""Cashback, wallet ledger, bank accounts and withdrawals.

Focus: integer paise arithmetic, idempotency, double-entry balance, funds
holds, maker-checker and the blocking of real payouts without a provider.
"""
from datetime import datetime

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
from tests.multiuser_support import BASE_URL, async_register, configure_auth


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


# --------------------------------------------------------------------------- #
# Ledger
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_ledger_balances_and_is_idempotent(client, account):
    from app.db.session import AsyncSessionLocal
    from app.services import ledger

    wallet = await client.get("/api/wallet")
    assert wallet.status_code == 200
    assert wallet.json()["balance_paise"] == 0

    async with AsyncSessionLocal() as db:
        txn, created = await ledger.post(
            db,
            user_id=account["id"],
            kind="adjustment",
            idempotency_key="unit-key-1",
            lines=[("clearing", "debit", 25_000), ("user_wallet", "credit", 25_000)],
            reference_type="test",
            reference_id="unit-1",
        )
        assert created is True
        replay, created_again = await ledger.post(
            db,
            user_id=account["id"],
            kind="adjustment",
            idempotency_key="unit-key-1",
            lines=[("clearing", "debit", 25_000), ("user_wallet", "credit", 25_000)],
        )
        assert created_again is False and replay.id == txn.id
        assert await ledger.balance(db, account["id"]) == 25_000
        assert await ledger.balance(db, account["id"], "clearing") == -25_000

    body = (await client.get("/api/wallet")).json()
    assert body["balance_paise"] == 25_000
    assert len(body["transactions"]) == 1
    assert len(body["entries"]) == 2


@pytest.mark.asyncio
async def test_ledger_rejects_unbalanced_and_invalid_lines(account):
    from app.db.session import AsyncSessionLocal
    from app.services import ledger

    async with AsyncSessionLocal() as db:
        with pytest.raises(ledger.LedgerError):
            await ledger.post(
                db, user_id=account["id"], kind="adjustment", idempotency_key="bad-1",
                lines=[("clearing", "debit", 100), ("user_wallet", "credit", 99)],
            )
        with pytest.raises(ledger.LedgerError):
            await ledger.post(
                db, user_id=account["id"], kind="adjustment", idempotency_key="bad-2",
                lines=[("nope", "debit", 100), ("user_wallet", "credit", 100)],
            )
        with pytest.raises(ledger.LedgerError):
            await ledger.post(
                db, user_id=account["id"], kind="adjustment", idempotency_key="bad-3",
                lines=[("clearing", "debit", -100), ("user_wallet", "credit", -100)],
            )
        with pytest.raises(ledger.LedgerError):
            await ledger.post(
                db, user_id=account["id"], kind="adjustment", idempotency_key="bad-4",
                lines=[("clearing", "debit", 10.5), ("user_wallet", "credit", 10.5)],
            )


@pytest.mark.asyncio
async def test_ledger_reversal_nets_to_zero(account):
    from app.db.session import AsyncSessionLocal
    from app.services import ledger

    async with AsyncSessionLocal() as db:
        txn, _ = await ledger.post(
            db, user_id=account["id"], kind="adjustment", idempotency_key="rev-1",
            lines=[("clearing", "debit", 5000), ("user_wallet", "credit", 5000)],
        )
        assert await ledger.balance(db, account["id"]) == 5000
        await ledger.reverse(db, user_id=account["id"], original=txn, reason="unit test")
        assert await ledger.balance(db, account["id"]) == 0
        await db.refresh(txn)
        assert txn.status == "reversed"


# --------------------------------------------------------------------------- #
# Cashback
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_cashback_accrues_once_from_verified_trade(client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerTrade
    from app.services import brokers as broker_service
    from app.services import cashback as cashback_service

    link_id = await create_broker_link(account["id"], status="pending_verification")
    async with AsyncSessionLocal() as db:
        trade, _ = await broker_service.record_trade(
            db,
            broker_account_id=link_id,
            user_id=account["id"],
            external_trade_id="T-1",
            symbol="INFY.NS",
            brokerage_paise=2500,
            executed_at=datetime.utcnow(),
        )
        await db.commit()

        # Disabled: nothing accrues.
        assert await cashback_service.accrue_for_trade(db, trade) is None

    await set_module_config("cashback", {"enabled": True, "rate_bps": 1000, "min_brokerage_paise": 100})
    async with AsyncSessionLocal() as db:
        trade = (await db.execute(select(BrokerTrade))).scalars().one()
        entry = await cashback_service.accrue_for_trade(db, trade)
        await db.commit()
        assert entry is not None
        assert entry.amount_paise == 250  # 10% of ₹25.00
        again = await cashback_service.accrue_for_trade(db, trade)
        assert again.id == entry.id

    body = (await client.get("/api/cashback")).json()
    assert body["config"]["enabled"] is True
    assert len(body["entries"]) == 1
    assert body["entries"][0]["status"] == "pending"
    assert body["entries"][0]["amount_paise"] == 250


@pytest.mark.asyncio
async def test_cashback_below_minimum_does_not_accrue(account):
    from app.db.session import AsyncSessionLocal
    from app.services import brokers as broker_service
    from app.services import cashback as cashback_service

    await set_module_config("cashback", {"enabled": True, "rate_bps": 1000, "min_brokerage_paise": 5000})
    link_id = await create_broker_link(account["id"], status="pending_verification")
    async with AsyncSessionLocal() as db:
        trade, _ = await broker_service.record_trade(
            db, broker_account_id=link_id, user_id=account["id"],
            external_trade_id="T-small", symbol="TCS.NS", brokerage_paise=100,
            executed_at=datetime.utcnow(),
        )
        await db.commit()
        assert await cashback_service.accrue_for_trade(db, trade) is None


@pytest.mark.asyncio
async def test_cashback_review_credit_and_reversal(client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import CashbackEntry
    from app.services import cashback as cashback_service

    await make_admin(account["id"])
    await set_module_config("cashback", {"enabled": True, "rate_bps": 1000, "min_brokerage_paise": 0})
    link_id = await create_broker_link(account["id"], status="pending_verification")
    async with AsyncSessionLocal() as db:
        entry = CashbackEntry(
            user_id=account["id"], broker_account_id=link_id, source_ref="test:trade:1",
            symbol="INFY.NS", gross_brokerage_paise=10_000, rate_bps=1000,
            amount_paise=1000, status="pending",
        )
        db.add(entry)
        await db.commit()
        await db.refresh(entry)
        entry_id = entry.id
        # Keep the service imported so a rename breaks this test loudly.
        assert cashback_service.public_entry(entry)["amount_paise"] == 1000

    approved = await client.post(
        f"/api/admin/cashback/{entry_id}/review", json={"decision": "approve"}, headers=ORIGIN
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["entry"]["status"] == "approved"

    credited = await client.post(f"/api/admin/cashback/{entry_id}/credit", headers=ORIGIN)
    assert credited.status_code == 200, credited.text
    assert credited.json()["entry"]["status"] == "paid"
    assert await wallet_balance(account["id"]) == 1000

    reversed_resp = await client.post(
        f"/api/admin/cashback/{entry_id}/review",
        json={"decision": "reverse", "note": "correction"},
        headers=ORIGIN,
    )
    assert reversed_resp.status_code == 200
    assert reversed_resp.json()["entry"]["status"] == "reversed"
    assert await wallet_balance(account["id"]) == 0


# --------------------------------------------------------------------------- #
# Bank accounts and withdrawals
# --------------------------------------------------------------------------- #
async def _add_bank(client, verified: bool = True) -> int:
    created = await client.post(
        "/api/bank-accounts",
        json={"holder_name": "Test Holder", "account_last4": "1234", "ifsc": "HDFC0001234"},
        headers=ORIGIN,
    )
    assert created.status_code == 200, created.text
    bank_id = created.json()["account"]["id"]
    if verified:
        await make_admin_for_bank(client)
        verified_resp = await client.post(
            f"/api/admin/bank-accounts/{bank_id}/verify", json={"verified": True}, headers=ORIGIN
        )
        assert verified_resp.status_code == 200, verified_resp.text
    return bank_id


async def make_admin_for_bank(client):
    me = (await client.get("/api/auth/me")).json()
    await make_admin(me["user"]["id"])


@pytest.mark.asyncio
async def test_bank_account_validation_and_masking(client, account):
    bad_ifsc = await client.post(
        "/api/bank-accounts",
        json={"holder_name": "A", "account_last4": "1234", "ifsc": "BAD"},
        headers=ORIGIN,
    )
    assert bad_ifsc.status_code in (400, 422)  # schema/field validation

    bad_last4 = await client.post(
        "/api/bank-accounts",
        json={"holder_name": "A", "account_last4": "12", "ifsc": "HDFC0001234"},
        headers=ORIGIN,
    )
    assert bad_last4.status_code in (400, 422)

    ok = await client.post(
        "/api/bank-accounts",
        json={"holder_name": "Test Holder", "account_last4": "9876", "ifsc": "hdfc0001234"},
        headers=ORIGIN,
    )
    assert ok.status_code == 200
    body = ok.json()["account"]
    assert body["account_last4"] == "9876"
    assert body["ifsc"] == "HDFC0001234"
    assert body["status"] == "unverified"
    assert "9876" in body["account_last4"] and len(body["account_last4"]) == 4


@pytest.mark.asyncio
async def test_withdrawal_requires_enabled_module_verified_bank_and_balance(client, account):
    denied = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": 1, "idempotency_key": "wd-disabled"},
        headers=ORIGIN,
    )
    assert denied.status_code == 403
    assert "disabled" in denied.json()["detail"].lower()

    await make_admin(account["id"])
    await set_module_config("withdrawals", {"enabled": True, "min_paise": 1000, "max_paise": 1_000_000})
    bank_id = await _add_bank(client, verified=False)
    unverified = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": bank_id, "idempotency_key": "wd-unverified"},
        headers=ORIGIN,
    )
    assert unverified.status_code == 403
    assert "not verified" in unverified.json()["detail"]

    verified = await client.post(
        f"/api/admin/bank-accounts/{bank_id}/verify", json={"verified": True}, headers=ORIGIN
    )
    assert verified.status_code == 200

    too_much = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": bank_id, "idempotency_key": "wd-poor-1"},
        headers=ORIGIN,
    )
    assert too_much.status_code == 400
    assert "exceeds" in too_much.json()["detail"]

    await fund_wallet(account["id"], 50_000, "wd-test-1")
    created = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": bank_id, "idempotency_key": "wd-ok-1"},
        headers=ORIGIN,
    )
    assert created.status_code == 200, created.text
    assert created.json()["created"] is True
    assert await wallet_balance(account["id"]) == 40_000
    assert await wallet_balance(account["id"], "withdrawals_payable") == 10_000

    replay = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": bank_id, "idempotency_key": "wd-ok-1"},
        headers=ORIGIN,
    )
    assert replay.status_code == 200
    assert replay.json()["created"] is False
    assert await wallet_balance(account["id"]) == 40_000  # no second hold

    listed = (await client.get("/api/withdrawals")).json()["requests"]
    assert len(listed) == 1 and listed[0]["status"] == "pending"


@pytest.mark.asyncio
async def test_withdrawal_reject_releases_hold(client, account):
    await make_admin(account["id"])
    await set_module_config("withdrawals", {"enabled": True, "min_paise": 1000})
    bank_id = await _add_bank(client)
    await fund_wallet(account["id"], 20_000, "rej-1")
    created = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 5000, "bank_account_id": bank_id, "idempotency_key": "wd-rej-1"},
        headers=ORIGIN,
    )
    assert created.status_code == 200
    request_id = created.json()["request"]["id"]
    assert await wallet_balance(account["id"]) == 15_000

    rejected = await client.post(
        f"/api/admin/withdrawals/{request_id}/decide",
        json={"decision": "reject", "note": "test"},
        headers=ORIGIN,
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["request"]["status"] == "rejected"
    assert await wallet_balance(account["id"]) == 20_000
    assert await wallet_balance(account["id"], "withdrawals_payable") == 0


@pytest.mark.asyncio
async def test_payout_requires_provider_and_a_second_admin(client, account, make_client, monkeypatch):
    from app.config import settings

    await make_admin(account["id"])
    await set_module_config("withdrawals", {"enabled": True, "min_paise": 1000, "payouts_enabled": True})
    bank_id = await _add_bank(client)
    await fund_wallet(account["id"], 30_000, "pay-1")
    created = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": bank_id, "idempotency_key": "wd-pay-1"},
        headers=ORIGIN,
    )
    request_id = created.json()["request"]["id"]
    assert (await client.post(
        f"/api/admin/withdrawals/{request_id}/decide", json={"decision": "approve"}, headers=ORIGIN
    )).status_code == 200

    other = await make_client()
    other_account = await async_register(other)
    await make_admin(other_account["id"])

    # No provider configured: even a different admin cannot mark it paid.
    blocked = await other.post(
        f"/api/admin/withdrawals/{request_id}/paid",
        json={"provider_ref": "fake-ref"},
        headers=ORIGIN,
    )
    assert blocked.status_code == 503
    detail = (await client.get("/api/withdrawals")).json()["requests"][0]
    assert detail["status"] == "approved" and detail["provider_ref"] is None

    monkeypatch.setattr(settings, "PAYOUT_PROVIDER", "testpay")
    monkeypatch.setattr(settings, "PAYOUT_API_KEY", "test-key")

    # Maker-checker: the approver cannot settle it.
    same = await client.post(
        f"/api/admin/withdrawals/{request_id}/paid",
        json={"provider_ref": "ref-1"},
        headers=ORIGIN,
    )
    assert same.status_code == 403
    assert "maker-checker" in same.json()["detail"].lower()

    paid = await other.post(
        f"/api/admin/withdrawals/{request_id}/paid",
        json={"provider_ref": "ref-1"},
        headers=ORIGIN,
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["request"]["status"] == "paid"
    assert paid.json()["request"]["provider_ref"] == "ref-1"
    assert await wallet_balance(account["id"]) == 20_000  # hold left the wallet once
    assert await wallet_balance(account["id"], "withdrawals_payable") == 0


@pytest.mark.asyncio
async def test_user_can_cancel_pending_withdrawal(client, account):
    await set_module_config("withdrawals", {"enabled": True, "min_paise": 1000})
    await make_admin(account["id"])
    bank_id = await _add_bank(client)
    await fund_wallet(account["id"], 10_000, "cancel-1")
    created = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 4000, "bank_account_id": bank_id, "idempotency_key": "wd-cancel-1"},
        headers=ORIGIN,
    )
    request_id = created.json()["request"]["id"]
    cancelled = await client.post(f"/api/withdrawals/{request_id}/cancel", headers=ORIGIN)
    assert cancelled.status_code == 200
    assert cancelled.json()["request"]["status"] == "cancelled"
    assert await wallet_balance(account["id"]) == 10_000


@pytest.mark.asyncio
async def test_wallet_and_cashback_are_isolated(make_client, client, account):
    other = await make_client()
    other_account = await async_register(other)
    await fund_wallet(account["id"], 7000, "iso-1")

    assert (await client.get("/api/wallet")).json()["balance_paise"] == 7000
    assert (await other.get("/api/wallet")).json()["balance_paise"] == 0
    assert (await other.get("/api/cashback")).json()["entries"] == []
    assert (await other.get("/api/withdrawals")).json()["requests"] == []
