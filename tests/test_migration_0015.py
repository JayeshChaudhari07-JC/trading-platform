"""Migration 0015 and the database constraints that protect the money path."""
from datetime import datetime

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from tests.multiuser_support import BASE_URL, async_register, configure_auth

@pytest_asyncio.fixture
async def account(monkeypatch):
    configure_auth(monkeypatch)
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
        return await async_register(client)


NEW_TABLES = {
    "brokers",
    "broker_accounts",
    "broker_link_states",
    "broker_trades",
    "audit_logs",
    "module_configs",
    "wallet_transactions",
    "wallet_entries",
    "cashback_entries",
    "referral_codes",
    "referrals",
    "partners",
    "partner_commissions",
    "bank_accounts",
    "withdrawal_requests",
    "notifications",
    "reconciliation_batches",
    "reconciliation_items",
    "broker_webhook_events",
    "payout_attempts",
    "disputes",
    "notification_preferences",
    "audit_archives",
}


@pytest.mark.asyncio
async def test_head_is_0016_and_all_tables_exist():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from app.db.session import engine
    from app.models import modules  # noqa: F401  (populates metadata)

    config = Config("alembic.ini")
    config.set_main_option("script_location", "alembic")
    assert ScriptDirectory.from_config(config).get_current_head() == "0016_completion_features"

    async with engine.connect() as conn:
        tables = await conn.run_sync(lambda sync: set(inspect(sync).get_table_names()))
    assert NEW_TABLES <= tables, NEW_TABLES - tables


@pytest.mark.asyncio
async def test_wallet_constraints_reject_bad_rows(account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import WalletEntry, WalletTransaction

    async with AsyncSessionLocal() as db:
        db.add(
            WalletTransaction(
                user_id=account["id"], kind="adjustment", idempotency_key="dup-1",
            )
        )
        await db.commit()
        db.add(
            WalletTransaction(
                user_id=account["id"], kind="adjustment", idempotency_key="dup-1",
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()

    async with AsyncSessionLocal() as db:
        txn = (await db.execute(select(WalletTransaction))).scalars().one()
        db.add(
            WalletEntry(
                transaction_id=txn.id, user_id=account["id"], account="user_wallet",
                direction="credit", amount_paise=0,
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


@pytest.mark.asyncio
async def test_notification_dedupe_uniqueness(account):
    from app.db.session import AsyncSessionLocal
    from app.models.modules import Notification
    from app.services import notifications as notification_service

    # A dedupe key yields exactly one notification per user.
    async with AsyncSessionLocal() as db:
        first = await notification_service.create(
            db, user_id=account["id"], title="One", dedupe_key="alert:1:20260101"
        )
        await db.commit()
        second = await notification_service.create(
            db, user_id=account["id"], title="Two", dedupe_key="alert:1:20260101"
        )
        await db.commit()
        assert first.id == second.id

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(Notification))).scalars().all()
        assert len(rows) == 1
