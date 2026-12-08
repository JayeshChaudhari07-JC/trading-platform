"""Notification preferences, real email/push adapters and audit retention."""
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from tests.module_support import ORIGIN, clean_modules, make_admin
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
# 6. Notification preferences
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_preferences_default_update_and_isolation(client, account, make_client):
    first = await client.get("/api/notifications/preferences")
    assert first.status_code == 200
    assert first.json()["preferences"]["in_app"] is True

    updated = await client.put(
        "/api/notifications/preferences",
        json={"email": False, "push": False, "alert_enabled": False},
        headers=ORIGIN,
    )
    assert updated.status_code == 200
    prefs = updated.json()["preferences"]
    assert prefs["email"] is False and prefs["alert_enabled"] is False
    assert prefs["in_app"] is True

    other = await make_client()
    await async_register(other)
    other_prefs = (await other.get("/api/notifications/preferences")).json()["preferences"]
    assert other_prefs["email"] is True and other_prefs["alert_enabled"] is True


@pytest.mark.asyncio
async def test_disabled_preferences_block_delivery_channels(client, account, monkeypatch):
    from app.db.session import AsyncSessionLocal
    from app.models.user import User
    from app.services import delivery, notifications

    monkeypatch.setattr("app.config.settings.SMTP_HOST", "smtp.example")
    monkeypatch.setattr("app.config.settings.PUSH_PROVIDER", "testpush")
    monkeypatch.setattr("app.config.settings.PUSH_API_KEY", "push-key")
    monkeypatch.setattr("app.config.settings.PUSH_ENDPOINT", "https://push.example/send")

    sent = []
    monkeypatch.setattr(delivery, "_smtp_send", lambda to, subject, body: sent.append(("email", to)))
    monkeypatch.setattr(delivery, "_http_push", lambda uid, title, body: sent.append(("push", uid)))

    client_user = account["id"]
    async with AsyncSessionLocal() as db:
        await delivery.update_preferences(db, client_user, {"email": False, "push": False})
    async with AsyncSessionLocal() as db:
        created = await notifications.create(
            db, user_id=client_user, title="INFY alert", dedupe_key="pref:1", kind="alert"
        )
        await db.commit()
        row = await db.get(type(created), created.id)
        user = await db.get(User, account["id"])
        prefs = await delivery.get_preferences(db, account["id"])
        states = await delivery.dispatch_notification(db, row, user, prefs)
        assert states == {"email": "disabled", "push": "disabled"}
    assert sent == []


@pytest.mark.asyncio
async def test_email_and_push_delivery_success_failure_and_no_secret_leak(
    client, account, monkeypatch
):
    from app.db.session import AsyncSessionLocal
    from app.models.user import User
    from app.services import delivery, notifications

    monkeypatch.setattr("app.config.settings.SMTP_HOST", "smtp.example")
    monkeypatch.setattr("app.config.settings.PUSH_PROVIDER", "testpush")
    monkeypatch.setattr("app.config.settings.PUSH_API_KEY", "push-key")
    monkeypatch.setattr("app.config.settings.PUSH_ENDPOINT", "https://push.example/send")

    calls = {"email": 0, "push": 0}

    def smtp_ok(to, subject, body):
        calls["email"] += 1

    def push_ok(uid, title, body):
        calls["push"] += 1

    monkeypatch.setattr(delivery, "_smtp_send", smtp_ok)
    monkeypatch.setattr(delivery, "_http_push", push_ok)

    async with AsyncSessionLocal() as db:
        row = await notifications.create(
            db, user_id=account["id"], title="One", dedupe_key="dispatch:1", kind="alert"
        )
        await db.commit()
        user = await db.get(User, account["id"])
        prefs = await delivery.get_preferences(db, account["id"])
        first = await delivery.dispatch_notification(db, row, user, prefs)
        assert first == {"email": "delivered", "push": "delivered"}
        assert calls == {"email": 1, "push": 1}
        # Dispatching a delivered channel again must not resend.
        second = await delivery.dispatch_notification(db, row, user, prefs)
        assert second == {"email": "delivered", "push": "delivered"}
        assert calls == {"email": 1, "push": 1}

        row2 = await notifications.create(
            db, user_id=account["id"], title="Two", dedupe_key="dispatch:2", kind="alert"
        )
        await db.commit()

    def smtp_fail(to, subject, body):
        raise RuntimeError("SMTP password was rejected")

    monkeypatch.setattr(delivery, "_smtp_send", smtp_fail)
    async with AsyncSessionLocal() as db:
        row2 = (await db.execute(select(type(row)))).scalars().all()[-1]
        user = await db.get(User, account["id"])
        prefs = await delivery.get_preferences(db, account["id"])
        states = await delivery.dispatch_notification(db, row2, user, prefs)
        assert states["email"] == "failed"
        assert row2.email_error == "RuntimeError"  # type only, never the message
        assert "password" not in (row2.email_error or "").lower()


@pytest.mark.asyncio
async def test_unconfigured_channels_report_disabled_and_dispatch_api(client, account):
    from app.db.session import AsyncSessionLocal
    from app.services import notifications

    async with AsyncSessionLocal() as db:
        await notifications.create(
            db, user_id=account["id"], title="Queued", dedupe_key="queued:1", kind="alert"
        )
        await db.commit()

    result = await client.post("/api/notifications/dispatch", headers=ORIGIN)
    assert result.status_code == 200
    assert result.json()["result"]["attempted"] == 1
    assert result.json()["result"]["delivered"] == 0

    listing = (await client.get("/api/notifications")).json()
    assert listing["notifications"][0]["email_status"] == "disabled"
    assert listing["notifications"][0]["push_status"] == "disabled"


@pytest.mark.asyncio
async def test_category_and_in_app_preferences_prevent_rows(client, account):
    from app.db.session import AsyncSessionLocal
    from app.services import delivery, notifications

    async with AsyncSessionLocal() as db:
        await delivery.update_preferences(db, account["id"], {"alert_enabled": False})
    async with AsyncSessionLocal() as db:
        assert await notifications.create(
            db, user_id=account["id"], title="Muted", dedupe_key="mute:1", kind="alert"
        ) is None

    async with AsyncSessionLocal() as db:
        await delivery.update_preferences(db, account["id"], {"alert_enabled": True, "in_app": False})
    async with AsyncSessionLocal() as db:
        assert await notifications.create(
            db, user_id=account["id"], title="Muted", dedupe_key="mute:2", kind="alert"
        ) is None

    async with AsyncSessionLocal() as db:
        await delivery.update_preferences(db, account["id"], {"in_app": True})
    async with AsyncSessionLocal() as db:
        row = await notifications.create(
            db, user_id=account["id"], title="Delivered", dedupe_key="mute:3", kind="alert"
        )
        assert row is not None


# --------------------------------------------------------------------------- #
# 7. Audit retention / archival
# --------------------------------------------------------------------------- #
async def _seed_old_audit():
    from app.db.session import AsyncSessionLocal
    from app.models.modules import AuditLog

    old = datetime.utcnow() - timedelta(days=400)
    async with AsyncSessionLocal() as db:
        db.add(AuditLog(actor_email="ops@test", action="login.failed", entity_type="user",
                        entity_id="1", detail={"x": 1}, created_at=old))
        db.add(AuditLog(actor_email="ops@test", action="withdrawal.paid", entity_type="withdrawal",
                        entity_id="9", detail={"amount": 100}, created_at=old))
        await db.commit()
        ids = (await db.execute(select(AuditLog.id))).scalars().all()
        return len(ids)


@pytest.mark.asyncio
async def test_retention_defaults_to_no_deletion(client, account, make_client, tmp_path, monkeypatch):
    monkeypatch.setattr("app.config.settings.AUDIT_ARCHIVE_DIR", str(tmp_path / "archives"))
    await make_admin(account["id"])
    await _seed_old_audit()

    plan = await client.get("/api/admin/audit/retention")
    assert plan.status_code == 200
    body = plan.json()["retention"]
    assert body["config"]["enabled"] is False
    assert body["eligible_records"] >= 1
    assert body["protected_financial_records"] >= 1
    assert body["deletion_would_occur"] is False

    dry = await client.post("/api/admin/audit/archive", json={"dry_run": True}, headers=ORIGIN)
    assert dry.status_code == 200
    assert dry.json()["would_archive"] >= 1

    blocked = await client.post("/api/admin/audit/archive", json={"dry_run": False}, headers=ORIGIN)
    assert blocked.status_code == 409
    assert (await client.get("/api/admin/audit/archives")).json()["archives"] == []


@pytest.mark.asyncio
async def test_archive_export_verify_download_and_financial_exclusion(
    client, account, make_client, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.config.settings.AUDIT_ARCHIVE_DIR", str(tmp_path / "archives"))
    await make_admin(account["id"])
    total = await _seed_old_audit()

    await client.patch(
        "/api/admin/config",
        json={"key": "audit_retention",
              "value": {"enabled": True, "retain_days": 365, "delete_after_archive": False}},
        headers=ORIGIN,
    )
    created = await client.post("/api/admin/audit/archive", json={"dry_run": False}, headers=ORIGIN)
    assert created.status_code == 200, created.text
    archive = created.json()["archive"]
    assert created.json()["deleted"] == 0
    assert archive["record_count"] >= 1

    # Nothing was deleted while delete_after_archive is off.
    from app.db.session import AsyncSessionLocal
    from app.models.modules import AuditArchive, AuditLog

    async with AsyncSessionLocal() as db:
        assert len((await db.execute(select(AuditLog))).scalars().all()) >= total

    verified = await client.post(
        f"/api/admin/audit/archives/{archive['id']}/verify", headers=ORIGIN
    )
    assert verified.status_code == 200 and verified.json()["valid"] is True

    download = await client.get(f"/api/admin/audit/archives/{archive['id']}/download")
    assert download.status_code == 200
    assert "login.failed" in download.text and "withdrawal.paid" in download.text

    # Tampering with the file is detected.
    async with AsyncSessionLocal() as db:
        row = await db.get(AuditArchive, archive["id"])
        path = row.storage_ref
    from pathlib import Path

    Path(path).write_bytes(b"tampered")
    bad = await client.post(f"/api/admin/audit/archives/{archive['id']}/verify", headers=ORIGIN)
    assert bad.status_code == 200 and bad.json()["valid"] is False

    # Path traversal on stored refs is refused.
    async with AsyncSessionLocal() as db:
        row = await db.get(AuditArchive, archive["id"])
        row.storage_ref = str(tmp_path / "outside.csv")
        await db.commit()
    traversed = await client.get(f"/api/admin/audit/archives/{archive['id']}/download")
    assert traversed.status_code == 400

    # A non-administrator cannot reach any retention endpoint.
    other = await make_client()
    await async_register(other)
    assert (await other.get("/api/admin/audit/archives")).status_code == 403
    assert (await other.post("/api/admin/audit/archive", json={"dry_run": True}, headers=ORIGIN)).status_code == 403


@pytest.mark.asyncio
async def test_archive_deletes_only_non_financial_events_when_enabled(
    client, account, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.config.settings.AUDIT_ARCHIVE_DIR", str(tmp_path / "archives"))
    await make_admin(account["id"])
    await _seed_old_audit()
    await client.patch(
        "/api/admin/config",
        json={"key": "audit_retention",
              "value": {"enabled": True, "retain_days": 365, "delete_after_archive": True}},
        headers=ORIGIN,
    )
    result = await client.post("/api/admin/audit/archive", json={"dry_run": False}, headers=ORIGIN)
    assert result.status_code == 200, result.text
    assert result.json()["deleted"] >= 1

    from app.db.session import AsyncSessionLocal
    from app.models.modules import AuditLog

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(AuditLog))).scalars().all()
        actions = [r.action for r in rows]
        assert "withdrawal.paid" in actions  # financial record retained
        assert "login.failed" not in actions  # archived non-financial record removed
        assert any(r.action == "audit.archive_created" for r in rows)
