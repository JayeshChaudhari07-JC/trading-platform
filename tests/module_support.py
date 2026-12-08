"""Shared helpers for platform-module tests.

The repository's global cleanup fixture deletes rows for a fixed set of core
models after every test. Module tables are not part of that list, so these
tests clean them explicitly before each test. Without this, SQLite reuses a
deleted user id and rows from an earlier test would appear to belong to the
next test's account.
"""
from __future__ import annotations

from sqlalchemy import delete, update

from tests.multiuser_support import BASE_URL

ORIGIN = {"Origin": BASE_URL}


async def clean_modules() -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.modules import (
        AuditArchive,
        AuditLog,
        BankAccount,
        Broker,
        BrokerAccount,
        BrokerLinkState,
        BrokerTrade,
        BrokerWebhookEvent,
        CashbackEntry,
        Dispute,
        ModuleConfig,
        Notification,
        NotificationPreference,
        Partner,
        PayoutAttempt,
        PartnerCommission,
        ReconciliationBatch,
        ReconciliationItem,
        Referral,
        ReferralCode,
        WalletEntry,
        WalletTransaction,
        WithdrawalRequest,
    )

    async with AsyncSessionLocal() as db:
        for model in (
            PayoutAttempt,
            Dispute,
            BrokerWebhookEvent,
            NotificationPreference,
            AuditArchive,
            ReconciliationItem,
            ReconciliationBatch,
            Notification,
            WithdrawalRequest,
            BankAccount,
            PartnerCommission,
            Partner,
            Referral,
            ReferralCode,
            CashbackEntry,
            WalletEntry,
            WalletTransaction,
            BrokerTrade,
            BrokerLinkState,
            BrokerAccount,
            Broker,
            AuditLog,
            ModuleConfig,
        ):
            await db.execute(delete(model))
        await db.commit()
        # The broker catalogue is seeded on first read; clearing it keeps each
        # test's "nothing is configured" baseline honest.
        from app.services.brokers import ensure_catalogue

        await ensure_catalogue(db)
        # Catalogue seed is disabled by default; tests opt in per broker.


async def make_admin(user_id: int) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        await db.execute(update(User).where(User.id == user_id).values(role="admin"))
        await db.commit()


async def set_module_config(key: str, value: dict) -> None:
    from app.db.session import AsyncSessionLocal
    from app.services.audit import set_config

    async with AsyncSessionLocal() as db:
        await set_config(db, key, value)


async def fund_wallet(user_id: int, paise: int, reference: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.services import ledger

    async with AsyncSessionLocal() as db:
        await ledger.post(
            db,
            user_id=user_id,
            kind="adjustment",
            idempotency_key=f"test-fund:{reference}",
            lines=[("clearing", "debit", paise), ("user_wallet", "credit", paise)],
            reference_type="test",
            reference_id=reference,
            memo="test funding",
        )


async def wallet_balance(user_id: int, account: str = "user_wallet") -> int:
    from app.db.session import AsyncSessionLocal
    from app.services import ledger

    async with AsyncSessionLocal() as db:
        return await ledger.balance(db, user_id, account)


async def create_broker_link(user_id: int, code: str = "zerodha", status: str = "connected") -> int:
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.models.modules import Broker, BrokerAccount
    from app.services.brokers import ensure_catalogue

    async with AsyncSessionLocal() as db:
        await ensure_catalogue(db)
        broker_id = (
            await db.execute(select(Broker.id).where(Broker.code == code))
        ).scalar_one()
        link = BrokerAccount(user_id=user_id, broker_id=broker_id, status=status)
        db.add(link)
        await db.commit()
        await db.refresh(link)
        return link.id
