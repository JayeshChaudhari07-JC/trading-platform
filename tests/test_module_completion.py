"""Exports, signed broker webhooks, token refresh, payout retry and disputes."""
import asyncio
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from tests.module_support import (
    ORIGIN,
    clean_modules,
    create_broker_link,
    fund_wallet,
    make_admin,
    set_module_config,
    wallet_balance,
)
from tests.multiuser_support import BASE_URL, DEFAULT_PASSWORD, async_register, configure_auth, random_email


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


async def _admin_client(make_client):
    client = await make_client()
    account = await async_register(client)
    await make_admin(account["id"])
    return client, account


async def _connect_link(user_id: int, code: str = "zerodha", ref: str = "ACC-1") -> int:
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker, BrokerAccount

    async with AsyncSessionLocal() as db:
        broker = (
            await db.execute(select(Broker).where(Broker.code == code))
        ).scalar_one()
        existing = (
            await db.execute(
                select(BrokerAccount).where(
                    BrokerAccount.user_id == user_id,
                    BrokerAccount.broker_id == broker.id,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            link = BrokerAccount(
                user_id=user_id, broker_id=broker.id, status="connected",
                external_account_ref=ref, access_token_enc="ciphertext", token_expires_at=None,
            )
            db.add(link)
        else:
            link = existing
            link.status = "connected"
            link.external_account_ref = ref
            link.access_token_enc = "ciphertext"
            link.token_expires_at = None
        await db.commit()
        await db.refresh(link)
        return link.id


async def _set_broker(code: str = "zerodha", **values) -> int:
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker
    from app.services.brokers import ensure_catalogue

    async with AsyncSessionLocal() as db:
        await ensure_catalogue(db)
        broker = (await db.execute(select(Broker).where(Broker.code == code))).scalar_one()
        for key, value in values.items():
            setattr(broker, key, value)
        await db.commit()
        return broker.id


async def _set_webhook_secret(client: AsyncClient, broker_id: int, secret: str):
    return await client.post(
        f"/api/admin/brokers/{broker_id}/webhook-secret",
        json={"secret": secret},
        headers=ORIGIN,
    )


# --------------------------------------------------------------------------- #
# 1. CSV exports
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_cashback_export_is_scoped_safe_and_formatted(client, account, make_client):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import CashbackEntry

    await set_module_config("cashback", {"enabled": True, "rate_bps": 1000, "min_brokerage_paise": 0})
    await _set_broker()
    link_id = await _connect_link(account["id"])
    from app.db.session import AsyncSessionLocal as S
    from app.services import brokers as broker_service, cashback as cashback_service

    async with S() as db:
        trade, _ = await broker_service.record_trade(
            db, broker_account_id=link_id, user_id=account["id"], external_trade_id="EXP-1",
            symbol="INFY.NS", brokerage_paise=12345, executed_at=datetime.utcnow(),
        )
        await cashback_service.accrue_for_trade(db, trade)
        entry = CashbackEntry(
            user_id=account["id"], broker_account_id=link_id, broker_trade_id=trade.id,
            source_ref="manual:formula", symbol="TCS.NS", gross_brokerage_paise=100,
            rate_bps=1000, amount_paise=10, status="pending",
            note='=cmd|" /C calc"!A0',
        )
        db.add(entry)
        await db.commit()

    other, other_account = await _admin_client(make_client)
    await _connect_link(other_account["id"], ref="OTHER-1")
    from app.models.modules import CashbackEntry as CE

    async with S() as db:
        db.add(CE(user_id=other_account["id"], broker_account_id=1, source_ref="other:1",
                  symbol="HIDDEN.NS", gross_brokerage_paise=100, rate_bps=1000,
                  amount_paise=10, status="pending"))
        await db.commit()

    response = await client.get("/api/cashback/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    body = response.text
    assert "amount_inr" in body
    assert "123.45" in body  # 12345 paise formatted as INR
    assert "12345" in body
    assert "HIDDEN.NS" not in body
    assert "'=cmd" in body  # formula injection neutralised

    # Other account's export does not contain the first user's rows.
    other_export = await other.get("/api/cashback/export.csv")
    assert "INFY.NS" not in other_export.text


@pytest.mark.asyncio
async def test_admin_exports_require_admin_and_include_content(client, account, make_client):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Partner, PartnerCommission, ReconciliationBatch, ReconciliationItem

    for path in (
        "/api/admin/exports/cashback.csv",
        "/api/admin/exports/partner-commissions.csv",
        "/api/admin/exports/audit.csv",
        "/api/admin/exports/reconciliation.csv",
    ):
        assert (await client.get(path)).status_code == 403

    async with AsyncSessionLocal() as db:
        partner = Partner(user_id=account["id"], display_name="P", status="active", commission_rate_bps=1000)
        db.add(partner)
        await db.flush()
        db.add(PartnerCommission(partner_id=partner.id, source_ref="pc:1", amount_paise=250, status="approved"))
        batch = ReconciliationBatch(source="payment", statement_ref="S-1",
                                    period_start=datetime.utcnow(), period_end=datetime.utcnow(),
                                    status="exceptions")
        db.add(batch)
        await db.flush()
        db.add(ReconciliationItem(batch_id=batch.id, external_ref="X-1", amount_paise=100,
                                  status="unmatched"))
        await db.commit()

    await make_admin(account["id"])
    audit = await client.get("/api/admin/exports/audit.csv")
    assert audit.status_code == 200 and "action" in audit.text
    commissions = await client.get("/api/admin/exports/partner-commissions.csv")
    assert "2.50" in commissions.text and "pc:1" in commissions.text
    recon = await client.get("/api/admin/exports/reconciliation.csv")
    assert "X-1" in recon.text and "unmatched" in recon.text


@pytest.mark.asyncio
async def test_partner_export_is_partner_scoped(client, account, make_client):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Partner, PartnerCommission

    async with AsyncSessionLocal() as db:
        partner = Partner(user_id=account["id"], display_name="Mine", status="active", commission_rate_bps=1000)
        db.add(partner)
        await db.flush()
        db.add(PartnerCommission(partner_id=partner.id, source_ref="mine:1", amount_paise=500, status="approved"))
        await db.commit()

    response = await client.get("/api/partner/export.csv")
    assert response.status_code == 200
    assert "mine:1" in response.text and "5.00" in response.text

    stranger = await make_client()
    await async_register(stranger)
    assert (await stranger.get("/api/partner/export.csv")).status_code == 404


# --------------------------------------------------------------------------- #
# 2. Signed broker webhooks
# --------------------------------------------------------------------------- #
def _payload(account_ref: str = "ACC-1", trade_id: str = "T-1", status: str = "executed") -> dict:
    return {
        "event_id": f"evt-{trade_id}",
        "account_ref": account_ref,
        "trades": [{
            "external_trade_id": trade_id, "symbol": "infy.ns", "side": "BUY",
            "quantity": 10, "price": 1500.5, "brokerage_paise": 2000,
            "executed_at": "2026-12-01T10:00:00+00:00", "status": status,
        }],
    }


async def _post_webhook(client, body: dict, secret: str, code="zerodha", tamper=False):
    import json

    from app.services.broker_sync import sign_webhook

    raw = json.dumps(body).encode()
    ts = str(int(datetime.utcnow().timestamp()))
    signature = sign_webhook(secret, ts, raw + (b"x" if tamper else b""))
    return await client.post(
        f"/api/brokers/webhook/{code}",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Broker-Signature": f"sha256={signature}",
            "X-Broker-Timestamp": ts,
        },
    )


@pytest.mark.asyncio
async def test_webhook_verification_idempotency_and_cashback(client, account, make_client):
    await set_module_config("cashback", {"enabled": True, "rate_bps": 1000, "min_brokerage_paise": 0})
    broker_id = await _set_broker(enabled=True)
    link_id = await _connect_link(account["id"], ref="ACC-1")
    admin, _ = await _admin_client(make_client)
    secret = "webhook-secret-0123456789"
    assert (await _set_webhook_secret(admin, broker_id, secret)).status_code == 200
    await admin.aclose()

    body = _payload()
    ok = await _post_webhook(client, body, secret)
    assert ok.status_code == 200, ok.text
    result = ok.json()
    assert result["accepted"] == 1 and result["duplicates"] == 0

    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerTrade, CashbackEntry, BrokerAccount

    async with AsyncSessionLocal() as db:
        trades = (await db.execute(select(BrokerTrade))).scalars().all()
        assert len(trades) == 1 and trades[0].symbol == "INFY.NS" and trades[0].source == "webhook"
        cash = (await db.execute(select(CashbackEntry))).scalars().all()
        assert len(cash) == 1 and cash[0].amount_paise == 200
        link = await db.get(BrokerAccount, link_id)
        assert link.last_sync_status == "ok" and link.last_sync_at is not None

    duplicate = await _post_webhook(client, body, secret)
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate_event"] is True
    async with AsyncSessionLocal() as db:
        assert len((await db.execute(select(BrokerTrade))).scalars().all()) == 1
        assert len((await db.execute(select(CashbackEntry))).scalars().all()) == 1

    # Same trade inside a new event is counted as a duplicate, not re-attributed.
    second = _payload(trade_id="T-1")
    second["event_id"] = "evt-different"
    dup_trade = await _post_webhook(client, second, secret)
    assert dup_trade.status_code == 200
    assert dup_trade.json()["duplicates"] == 1 and dup_trade.json()["accepted"] == 0

    assert (await _post_webhook(client, _payload(trade_id="T-2"), "wrong-secret-000000000")).status_code == 401
    assert (await _post_webhook(client, _payload(trade_id="T-3"), secret, tamper=True)).status_code == 401
    assert (await _post_webhook(client, {**_payload(trade_id="T-4"), "account_ref": "NOPE"}, secret)).status_code == 404

    # A browser session alone cannot submit trades: no HMAC, no write.
    unsigned = await client.post("/api/brokers/webhook/zerodha", json=_payload(trade_id="T-9"))
    assert unsigned.status_code == 401
    async with AsyncSessionLocal() as db:
        assert len((await db.execute(select(BrokerTrade))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_webhook_rejects_unverified_links_and_unverified_trade_status(client, account, make_client):
    broker_id = await _set_broker(enabled=True)
    admin, _ = await _admin_client(make_client)
    secret = "webhook-secret-0123456789"
    await _set_webhook_secret(admin, broker_id, secret)
    await admin.aclose()

    pending_link = await create_broker_link(account["id"], status="pending_verification")
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerAccount

    async with AsyncSessionLocal() as db:
        row = await db.get(BrokerAccount, pending_link)
        row.external_account_ref = "PENDING-1"
        await db.commit()

    blocked = await _post_webhook(client, _payload(account_ref="PENDING-1"), secret)
    assert blocked.status_code == 409

    await _connect_link(account["id"], ref="ACC-1")
    rejected_status = _payload(status="cancelled")
    response = await _post_webhook(client, rejected_status, secret)
    assert response.status_code == 200
    assert response.json()["accepted"] == 0
    assert response.json()["rejected"]

    from app.models.modules import BrokerTrade

    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(BrokerTrade))).scalars().all() == []


# --------------------------------------------------------------------------- #
# 3. Token refresh
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_token_refresh_is_encrypted_idempotent_and_observable(monkeypatch, account, client):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker, BrokerAccount
    from app.services import broker_sync, crypto

    monkeypatch.setattr("app.config.settings.BROKER_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setattr("app.config.settings.BROKER_OAUTH_CLIENT_SECRET", "client-secret")
    broker_id = await _set_broker(enabled=True, oauth_configured=True,
                                  oauth_token_url="https://broker.example/token")
    calls = []

    async def fake_refresh(broker, refresh_token):
        calls.append(refresh_token)
        return {"access_token": "new-access-token", "refresh_token": "new-refresh-token", "expires_in": 3600}

    monkeypatch.setattr(broker_sync, "_refresh_token", fake_refresh)

    async with AsyncSessionLocal() as db:
        link = BrokerAccount(
            user_id=account["id"], broker_id=broker_id, status="connected",
            external_account_ref="ACC-REFRESH",
            access_token_enc=crypto.encrypt_secret("old-access"),
            refresh_token_enc=crypto.encrypt_secret("old-refresh"),
            token_expires_at=datetime.utcnow() - timedelta(minutes=1),
        )
        db.add(link)
        await db.commit()
        link_id = link.id

    async with AsyncSessionLocal() as db:
        row = await db.get(BrokerAccount, link_id)
        refreshed = await broker_sync.refresh_if_needed(db, row)
        assert refreshed.status == "connected"
        assert refreshed.token_expires_at > datetime.utcnow()
        assert crypto.decrypt_secret(refreshed.access_token_enc) == "new-access-token"
        assert crypto.decrypt_secret(refreshed.refresh_token_enc) == "new-refresh-token"
        assert calls == ["old-refresh"]

        # A second call sees a fresh expiry and never calls the provider.
        again = await broker_sync.refresh_if_needed(db, refreshed)
        assert calls == ["old-refresh"]

    from app.services.brokers import public_link

    serialized = str(public_link(refreshed))
    assert "new-access-token" not in serialized and "new-refresh-token" not in serialized
    assert refreshed.refresh_attempts == 1


@pytest.mark.asyncio
async def test_revoked_refresh_marks_expired_and_requires_reconnect(monkeypatch, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BrokerAccount
    from app.services import broker_sync, crypto
    from app.services.brokers import BrokerError, health_check

    monkeypatch.setattr("app.config.settings.BROKER_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setattr("app.config.settings.BROKER_OAUTH_CLIENT_SECRET", "client-secret")
    broker_id = await _set_broker(enabled=True, oauth_configured=True,
                                  oauth_token_url="https://broker.example/token")

    async def revoked(broker, refresh_token):
        raise BrokerError("rejected", 401)

    monkeypatch.setattr(broker_sync, "_refresh_token", revoked)
    async with AsyncSessionLocal() as db:
        link = BrokerAccount(
            user_id=account["id"], broker_id=broker_id, status="connected",
            external_account_ref="ACC-REV",
            access_token_enc=crypto.encrypt_secret("old"),
            refresh_token_enc=crypto.encrypt_secret("dead"),
            token_expires_at=datetime.utcnow() - timedelta(minutes=5),
        )
        db.add(link)
        await db.commit()
        link_id = link.id

    async with AsyncSessionLocal() as db:
        row = await db.get(BrokerAccount, link_id)
        with pytest.raises(BrokerError):
            await broker_sync.refresh_if_needed(db, row)
        row = await db.get(BrokerAccount, link_id)
        assert row.status == "expired"
        assert "reconnect" in (row.last_error or "").lower()

    from app.core.auth import AuthUser

    async with AsyncSessionLocal() as db:
        user = AuthUser(id=account["id"], email=account["email"], role="user", is_active=True)
        result = await health_check(db, user, link_id)
        assert result["status"] == "expired"
        assert result["link"]["token_valid"] is False


# --------------------------------------------------------------------------- #
# 4. Withdrawal failure / retry
# --------------------------------------------------------------------------- #
async def _withdrawal_ready(client, account, paise=50_000):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import BankAccount

    await set_module_config(
        "withdrawals",
        {"enabled": True, "min_paise": 1000, "max_paise": 1_000_000, "payouts_enabled": True},
    )
    await fund_wallet(account["id"], paise, "wd-fund")
    async with AsyncSessionLocal() as db:
        bank = BankAccount(user_id=account["id"], holder_name="Holder", account_last4="1234",
                           ifsc="HDFC0001234", status="verified", verified_at=datetime.utcnow())
        db.add(bank)
        await db.commit()
        await db.refresh(bank)
        bank_id = bank.id
    response = await client.post(
        "/api/withdrawals",
        json={"amount_paise": 10_000, "bank_account_id": bank_id, "idempotency_key": "wd-comp-1"},
        headers=ORIGIN,
    )
    assert response.status_code == 200, response.text
    return response.json()["request"]["id"]


@pytest.mark.asyncio
async def test_payout_failure_retry_and_verified_settlement(client, account, make_client, monkeypatch):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import PayoutAttempt, WithdrawalRequest
    from app.services import payouts

    monkeypatch.setattr("app.config.settings.PAYOUT_PROVIDER", "testpay")
    monkeypatch.setattr("app.config.settings.PAYOUT_API_KEY", "test-key")
    monkeypatch.setattr("app.config.settings.PAYOUT_API_URL", "https://payout.example/pay")

    withdrawal_id = await _withdrawal_ready(client, account)
    approver, approver_account = await _admin_client(make_client)

    approved = await approver.post(
        f"/api/admin/withdrawals/{withdrawal_id}/decide",
        json={"decision": "approve"}, headers=ORIGIN,
    )
    assert approved.status_code == 200
    assert await wallet_balance(account["id"]) == 40_000

    async def failing(withdrawal, bank, attempt):
        raise payouts.PayoutError("provider declined", 502)

    monkeypatch.setattr(payouts, "_send_payout", failing)
    failed = await approver.post(
        f"/api/admin/withdrawals/{withdrawal_id}/payout",
        json={"idempotency_key": "attempt-key-1"}, headers=ORIGIN,
    )
    assert failed.status_code == 502, failed.text

    async with AsyncSessionLocal() as db:
        row = await db.get(WithdrawalRequest, withdrawal_id)
        assert row.status == "failed"
        assert row.attempt_count == 1 and row.next_retry_at is not None
        assert row.last_error and "declined" in row.last_error
        attempts = (await db.execute(select(PayoutAttempt))).scalars().all()
        assert len(attempts) == 1 and attempts[0].status == "failed"

    # Hold remains: wallet still debited, payable still credited.
    assert await wallet_balance(account["id"]) == 40_000
    assert await wallet_balance(account["id"], "withdrawals_payable") == 10_000

    blocked = await approver.post(
        f"/api/admin/withdrawals/{withdrawal_id}/payout", json={}, headers=ORIGIN
    )
    assert blocked.status_code == 409  # backoff not elapsed

    async with AsyncSessionLocal() as db:
        await db.execute(
            update(WithdrawalRequest).where(WithdrawalRequest.id == withdrawal_id)
            .values(next_retry_at=datetime.utcnow() - timedelta(seconds=1))
        )
        await db.commit()

    async def succeeding(withdrawal, bank, attempt):
        return "PROV-REF-42"

    monkeypatch.setattr(payouts, "_send_payout", succeeding)
    sent = await approver.post(
        f"/api/admin/withdrawals/{withdrawal_id}/payout",
        json={"idempotency_key": "attempt-key-2"}, headers=ORIGIN,
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["request"]["status"] == "processing"

    replay = await approver.post(
        f"/api/admin/withdrawals/{withdrawal_id}/payout",
        json={"idempotency_key": "attempt-key-2"}, headers=ORIGIN,
    )
    assert replay.status_code == 200 and replay.json()["created"] is False

    # Maker-checker: the approver cannot settle.
    assert (await approver.post(
        f"/api/admin/withdrawals/{withdrawal_id}/paid",
        json={"provider_ref": "PROV-REF-42"}, headers=ORIGIN,
    )).status_code == 403

    settler, _ = await _admin_client(make_client)
    paid = await settler.post(
        f"/api/admin/withdrawals/{withdrawal_id}/paid",
        json={"provider_ref": "PROV-REF-42"}, headers=ORIGIN,
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["request"]["status"] == "paid"
    assert await wallet_balance(account["id"], "withdrawals_payable") == 0

    async with AsyncSessionLocal() as db:
        attempts = (await db.execute(select(PayoutAttempt).order_by(PayoutAttempt.id))).scalars().all()
        assert [a.status for a in attempts] == ["failed", "sent"]


@pytest.mark.asyncio
async def test_failed_payout_release_refunds_exactly_once(client, account, make_client, monkeypatch):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import WithdrawalRequest
    from app.services import payouts

    monkeypatch.setattr("app.config.settings.PAYOUT_PROVIDER", "testpay")
    monkeypatch.setattr("app.config.settings.PAYOUT_API_KEY", "test-key")
    monkeypatch.setattr("app.config.settings.PAYOUT_API_URL", "https://payout.example/pay")

    withdrawal_id = await _withdrawal_ready(client, account)
    admin, _ = await _admin_client(make_client)
    await admin.post(f"/api/admin/withdrawals/{withdrawal_id}/decide",
                     json={"decision": "approve"}, headers=ORIGIN)

    async def failing(withdrawal, bank, attempt):
        raise payouts.PayoutError("bank rejected", 502)

    monkeypatch.setattr(payouts, "_send_payout", failing)
    await admin.post(f"/api/admin/withdrawals/{withdrawal_id}/payout", json={}, headers=ORIGIN)
    assert await wallet_balance(account["id"]) == 40_000

    released = await admin.post(
        f"/api/admin/withdrawals/{withdrawal_id}/release",
        json={"note": "beneficiary rejected by bank"}, headers=ORIGIN,
    )
    assert released.status_code == 200, released.text
    assert released.json()["request"]["status"] == "cancelled"
    assert await wallet_balance(account["id"]) == 50_000
    assert await wallet_balance(account["id"], "withdrawals_payable") == 0

    again = await admin.post(
        f"/api/admin/withdrawals/{withdrawal_id}/release",
        json={"note": "again"}, headers=ORIGIN,
    )
    assert again.status_code == 409
    assert await wallet_balance(account["id"]) == 50_000


@pytest.mark.asyncio
async def test_payout_stays_blocked_without_provider(client, account, make_client, monkeypatch):
    monkeypatch.setattr("app.config.settings.PAYOUT_PROVIDER", None)
    monkeypatch.setattr("app.config.settings.PAYOUT_API_KEY", None)
    monkeypatch.setattr("app.config.settings.PAYOUT_API_URL", None)

    withdrawal_id = await _withdrawal_ready(client, account)
    admin, _ = await _admin_client(make_client)
    await admin.post(f"/api/admin/withdrawals/{withdrawal_id}/decide",
                     json={"decision": "approve"}, headers=ORIGIN)

    blocked = await admin.post(
        f"/api/admin/withdrawals/{withdrawal_id}/payout", json={}, headers=ORIGIN
    )
    assert blocked.status_code == 503
    assert "not configured" in blocked.json()["detail"].lower()
    assert (await admin.post(
        f"/api/admin/withdrawals/{withdrawal_id}/paid",
        json={"provider_ref": "fake"}, headers=ORIGIN,
    )).status_code == 503


# --------------------------------------------------------------------------- #
# 5. Disputes
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_disputes_scope_review_and_immutable_ledger(client, account, make_client):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import AuditLog, WithdrawalRequest

    withdrawal_id = await _withdrawal_ready(client, account)
    balance_before = await wallet_balance(account["id"])

    created = await client.post(
        "/api/disputes",
        json={"kind": "withdrawal", "subject_id": withdrawal_id,
              "reason": "The amount debited does not match my request.",
              "evidence_ref": "ticket-123"},
        headers=ORIGIN,
    )
    assert created.status_code == 200, created.text
    dispute = created.json()["dispute"]
    assert dispute["status"] == "open"

    duplicate = await client.post(
        "/api/disputes",
        json={"kind": "withdrawal", "subject_id": withdrawal_id,
              "reason": "Duplicate submission attempt.", "evidence_ref": None},
        headers=ORIGIN,
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["dispute"]["id"] == dispute["id"]

    # Another account cannot dispute a withdrawal it does not own.
    other = await make_client()
    other_account = await async_register(other)
    forbidden = await other.post(
        "/api/disputes",
        json={"kind": "withdrawal", "subject_id": withdrawal_id,
              "reason": "Not my withdrawal.", "evidence_ref": None},
        headers=ORIGIN,
    )
    assert forbidden.status_code == 404

    assert (await client.get("/api/admin/disputes")).status_code == 403
    await make_admin(account["id"])

    listed = await client.get("/api/admin/disputes")
    assert listed.json()["summary"]["open"] == 1
    reviewed = await client.post(
        f"/api/admin/disputes/{dispute['id']}/review",
        json={"status": "under_review", "note": "Checking with the provider."}, headers=ORIGIN,
    )
    assert reviewed.status_code == 200 and reviewed.json()["dispute"]["status"] == "under_review"
    resolved = await client.post(
        f"/api/admin/disputes/{dispute['id']}/review",
        json={"status": "resolved", "note": "Request was correct; no adjustment."}, headers=ORIGIN,
    )
    assert resolved.status_code == 200
    assert resolved.json()["dispute"]["resolution_note"].startswith("Request was correct")

    closed = await client.post(
        f"/api/admin/disputes/{dispute['id']}/review",
        json={"status": "rejected", "note": "late"}, headers=ORIGIN,
    )
    assert closed.status_code == 409

    # Resolution never edits the ledger.
    assert await wallet_balance(account["id"]) == balance_before
    async with AsyncSessionLocal() as db:
        actions = [a.action for a in (await db.execute(select(AuditLog))).scalars().all()]
        assert "dispute.opened" in actions and "dispute.resolved" in actions
