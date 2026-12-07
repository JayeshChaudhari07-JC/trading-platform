"""Real PostgreSQL concurrency check for the withdrawal funds hold.

Skipped unless DATABASE_URL points at PostgreSQL; SQLite serialises writes and
cannot prove the row lock works.
"""
import asyncio
import os

import pytest

DATABASE_URL = os.environ.get("DATABASE_URL", "")
IS_POSTGRES = "postgres" in DATABASE_URL.lower()

pytestmark = pytest.mark.skipif(
    not IS_POSTGRES,
    reason="PostgreSQL test database required; SQLite cannot prove concurrency.",
)


@pytest.mark.asyncio
async def test_concurrent_withdrawals_cannot_overdraw(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app.core.auth import AuthUser
    from app.db.session import AsyncSessionLocal
    from app.main import app
    from app.services import withdrawals
    from app.services.audit import set_config
    from tests.module_support import fund_wallet
    from tests.multiuser_support import BASE_URL, async_register, configure_auth

    configure_auth(monkeypatch)
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL) as client:
        account = await async_register(client)
    user = AuthUser(id=account["id"], email=account["email"], role="user", is_active=True)

    async with AsyncSessionLocal() as db:
        await set_config(db, "withdrawals", {"enabled": True, "min_paise": 100, "max_paise": 100000})
    await fund_wallet(account["id"], 15_000, "race-fund")
    async with AsyncSessionLocal() as db:
        bank = await withdrawals.add_bank_account(db, user, "Race Holder", "4321", "HDFC0001234")
        await withdrawals.verify_bank_account(db, user, bank.id, True)
        bank_id = bank.id

    barrier = asyncio.Barrier(2)

    async def worker(key):
        await barrier.wait()
        async with AsyncSessionLocal() as session:
            try:
                _, created = await withdrawals.create_request(
                    session, user, amount_paise=10_000, bank_account_id=bank_id,
                    idempotency_key=key,
                )
                return "created" if created else "replayed"
            except withdrawals.WithdrawalError as exc:
                return f"rejected:{exc.status_code}"

    results = await asyncio.gather(worker("race-a"), worker("race-b"))
    assert results.count("created") == 1, results
    assert sum(1 for r in results if r.startswith("rejected")) == 1, results

    async with AsyncSessionLocal() as db:
        from app.services import ledger

        balance = await ledger.balance(db, account["id"])
    assert balance == 5_000, f"expected only one hold, balance {balance}"
