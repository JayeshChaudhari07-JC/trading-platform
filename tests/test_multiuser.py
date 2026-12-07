"""Multi-user security and data-isolation tests.

These are the tests that justify the claim "multi-user". They prove that:
* accounts have unique emails and scrypt-only password storage;
* sessions live in the database and logout/reset revoke them server-side;
* CSRF double-submit and Origin checks block cross-site writes;
* portfolio, watchlist, alerts, history and analytics are per-account;
* a foreign resource id is indistinguishable from a missing one;
* only role=admin can reach administration endpoints;
* pre-multi-user (legacy, user_id NULL) rows are never served to a new user.
"""
from datetime import datetime

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from tests.multiuser_support import (
    BASE_URL,
    DEFAULT_PASSWORD,
    async_login,
    async_register,
    configure_auth,
    random_email,
)

ORIGIN = {"Origin": BASE_URL}


@pytest.fixture
def configured_auth(monkeypatch):
    return configure_auth(monkeypatch)


@pytest_asyncio.fixture
async def make_client(configured_auth):
    from app.main import app

    opened = []

    async def _make(**kwargs):
        client = AsyncClient(transport=ASGITransport(app=app), base_url=BASE_URL, **kwargs)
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


async def _new_client_with_account(make_client):
    c = await make_client()
    return c, await async_register(c)


# --------------------------------------------------------------------------- #
# Registration and credential storage
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_registration_creates_isolated_identity_and_portfolio(client):
    from app.db.session import AsyncSessionLocal
    from app.models.portfolio import Portfolio
    from app.models.user import User

    email = random_email()
    response = await client.post(
        "/api/auth/register",
        json={"email": email, "password": DEFAULT_PASSWORD},
        headers=ORIGIN,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user"]["email"] == email
    assert body["user"]["role"] == "user"
    assert DEFAULT_PASSWORD not in response.text
    assert "password_hash" not in response.text

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        assert user.password_hash.startswith("scrypt$")
        assert DEFAULT_PASSWORD not in user.password_hash
        portfolio = (
            await db.execute(select(Portfolio).where(Portfolio.user_id == user.id))
        ).scalar_one()
        assert portfolio.available_capital > 0


@pytest.mark.asyncio
async def test_duplicate_email_is_rejected_case_insensitively(make_client):
    c1 = await make_client()
    email = random_email("dup")
    assert (await c1.post(
        "/api/auth/register", json={"email": email, "password": DEFAULT_PASSWORD}, headers=ORIGIN
    )).status_code == 201

    c2 = await make_client()
    response = await c2.post(
        "/api/auth/register",
        json={"email": email.upper(), "password": DEFAULT_PASSWORD},
        headers=ORIGIN,
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": DEFAULT_PASSWORD},
        {"email": random_email(), "password": "short"},
        {"email": "", "password": DEFAULT_PASSWORD},
        {"email": random_email()},
    ],
)
async def test_registration_validation(client, payload):
    response = await client.post("/api/auth/register", json=payload, headers=ORIGIN)
    assert response.status_code == 400, response.text


# --------------------------------------------------------------------------- #
# Sessions: revocation, replay, CSRF
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_logout_revokes_session_server_side(make_client, client, account):
    from app.main import app

    stolen_cookie = client.cookies.get("trading_session")
    assert stolen_cookie

    logout = await client.post("/api/auth/logout", headers=ORIGIN)
    assert logout.status_code == 200

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url=BASE_URL,
        headers={"Cookie": f"trading_session={stolen_cookie}"},
    ) as replay:
        assert (await replay.get("/api/portfolio/")).status_code == 401


@pytest.mark.asyncio
async def test_state_changing_requests_require_csrf_header(client, account):
    payload = {"symbol": "RELIANCE.NS", "alert_type": "price", "condition": "above", "threshold": 100}
    missing = await client.post("/api/alerts/", json=payload, headers={**ORIGIN, "X-CSRF-Token": ""})
    assert missing.status_code == 403
    assert missing.json()["detail"] == "CSRF validation failed."

    wrong = await client.post("/api/alerts/", json=payload, headers={**ORIGIN, "X-CSRF-Token": "forged"})
    assert wrong.status_code == 403

    ok = await client.post("/api/alerts/", json=payload, headers=ORIGIN)
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_cross_origin_writes_are_rejected(client, account):
    response = await client.post(
        "/api/alerts/",
        json={"symbol": "RELIANCE.NS", "alert_type": "price", "condition": "above", "threshold": 1},
        headers={"Origin": "https://attacker.example"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Request origin is not allowed."


@pytest.mark.asyncio
async def test_inactive_account_cannot_log_in_or_keep_a_session(client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        await db.execute(update(User).where(User.id == account["id"]).values(is_active=False))
        await db.commit()

    assert (await client.get("/api/portfolio/")).status_code == 401

    fresh = AsyncClient(transport=ASGITransport(app=__import__("app.main", fromlist=["app"]).app), base_url=BASE_URL)
    try:
        response = await async_login(fresh, account["email"], DEFAULT_PASSWORD)
        assert response.status_code == 401
    finally:
        await fresh.aclose()


# --------------------------------------------------------------------------- #
# Password reset
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_password_reset_flow_is_single_use_and_revokes_sessions(make_client, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.user import User
    from app.services.accounts import issue_password_reset_token

    old_session = client.cookies.get("trading_session")

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.id == account["id"]))).scalar_one()
        token = await issue_password_reset_token(db, user)

    new_password = "Brand-New-Passphrase-7"
    reset = await client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": new_password},
        headers=ORIGIN,
    )
    assert reset.status_code == 200, reset.text

    # Every prior session is revoked, including the one that requested reset.
    async with AsyncClient(
        transport=ASGITransport(app=__import__("app.main", fromlist=["app"]).app),
        base_url=BASE_URL,
        headers={"Cookie": f"trading_session={old_session}"},
    ) as replay:
        assert (await replay.get("/api/portfolio/")).status_code == 401

    fresh = await make_client()
    assert (await async_login(fresh, account["email"], account["password"])).status_code == 401
    assert (await async_login(fresh, account["email"], new_password)).status_code == 200

    reused = await client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "Another-Passphrase-8"},
        headers=ORIGIN,
    )
    assert reused.status_code == 400


@pytest.mark.asyncio
async def test_forgot_password_does_not_reveal_whether_an_account_exists(client, account):
    known = await client.post(
        "/api/auth/forgot-password", json={"email": account["email"]}, headers=ORIGIN
    )
    unknown = await client.post(
        "/api/auth/forgot-password", json={"email": random_email("nobody")}, headers=ORIGIN
    )
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert "token" not in known.text.lower()


# --------------------------------------------------------------------------- #
# Data isolation
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_alerts_are_per_account_and_foreign_ids_are_404(make_client, client, account):
    other, other_account = await _new_client_with_account(make_client)

    created = await client.post(
        "/api/alerts/",
        json={"symbol": "RELIANCE.NS", "alert_type": "price", "condition": "above", "threshold": 100},
        headers=ORIGIN,
    )
    assert created.status_code == 200
    alert_id = created.json()["id"]

    mine = await client.get("/api/alerts/")
    assert [a["id"] for a in mine.json()] == [alert_id]

    theirs = await other.get("/api/alerts/")
    assert theirs.status_code == 200
    assert theirs.json() == []

    assert (await other.patch(f"/api/alerts/{alert_id}", json={"enabled": False}, headers=ORIGIN)).status_code == 404
    assert (await other.delete(f"/api/alerts/{alert_id}", headers=ORIGIN)).status_code == 404
    assert (await other.post(f"/api/alerts/{alert_id}/toggle", headers=ORIGIN)).status_code == 404

    # Still intact and owned by the original account.
    assert (await client.get("/api/alerts/")).json()[0]["enabled"] is True


@pytest.mark.asyncio
async def test_watchlist_is_per_account(make_client, client, account, monkeypatch):
    from app.api import watchlist as watchlist_api
    from app.services.market_data import Quote

    async def fake_quote(symbol, interval="15m"):
        now = datetime.utcnow()
        return Quote(symbol=symbol, last_price=100.0, change_pct=0.0, volume=1,
                     timestamp=now.isoformat(), fetched_at=now, source="test",
                     is_stale=False, error=None)

    monkeypatch.setattr(watchlist_api, "get_quote", fake_quote)
    other, _ = await _new_client_with_account(make_client)

    added = await client.post("/api/watchlist/", json={"symbol": "INFY.NS"}, headers=ORIGIN)
    assert added.status_code == 200, added.text
    assert [i["symbol"] for i in (await client.get("/api/watchlist/")).json()] == ["INFY.NS"]
    assert (await other.get("/api/watchlist/")).json() == []

    # The same symbol may be added by a second account (old global unique index removed).
    same = await other.post("/api/watchlist/", json={"symbol": "INFY.NS"}, headers=ORIGIN)
    assert same.status_code == 200, same.text
    assert (await other.delete("/api/watchlist/INFY.NS", headers=ORIGIN)).status_code == 200
    assert [i["symbol"] for i in (await client.get("/api/watchlist/")).json()] == ["INFY.NS"]


@pytest.mark.asyncio
async def test_portfolios_positions_history_and_analytics_are_scoped(make_client, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.position import Position
    from app.models.portfolio import Portfolio

    other, other_account = await _new_client_with_account(make_client)

    now = datetime.utcnow()
    async with AsyncSessionLocal() as db:
        db.add(Position(
            user_id=account["id"], symbol="SCOPED.NS", entry_price=100.0, quantity=5,
            stop_loss=95.0, target=110.0, status="TARGET_HIT", exit_price=110.0,
            realized_pnl=50.0, opened_at=now, closed_at=now,
        ))
        db.add(Position(
            user_id=other_account["id"], symbol="OTHER.NS", entry_price=100.0, quantity=5,
            stop_loss=95.0, target=110.0, status="SL_HIT", exit_price=95.0,
            realized_pnl=-25.0, opened_at=now, closed_at=now,
        ))
        await db.commit()

        portfolios = (await db.execute(
            select(Portfolio).where(Portfolio.user_id.in_([account["id"], other_account["id"]]))
        )).scalars().all()
        assert len(portfolios) == 2
        assert portfolios[0].id != portfolios[1].id

    mine = (await client.get("/api/portfolio/history")).json()
    assert [p["symbol"] for p in mine] == ["SCOPED.NS"]
    theirs = (await other.get("/api/portfolio/history")).json()
    assert [p["symbol"] for p in theirs] == ["OTHER.NS"]

    my_portfolio = (await client.get("/api/portfolio/")).json()
    other_portfolio = (await other.get("/api/portfolio/")).json()
    assert [p["symbol"] for p in my_portfolio["closed_positions_today"]] == ["SCOPED.NS"]
    assert [p["symbol"] for p in other_portfolio["closed_positions_today"]] == ["OTHER.NS"]
    assert my_portfolio["total_realized_pnl"] == 0  # direct seeds do not touch counters

    mine_perf = (await client.get("/api/analytics/performance")).json()
    assert mine_perf["total_trades"] == 1 and mine_perf["winning_trades"] == 1
    theirs_perf = (await other.get("/api/analytics/performance")).json()
    assert theirs_perf["total_trades"] == 1 and theirs_perf["losing_trades"] == 1


@pytest.mark.asyncio
async def test_cannot_close_another_accounts_position(make_client, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.position import Position

    other, _ = await _new_client_with_account(make_client)

    now = datetime.utcnow()
    async with AsyncSessionLocal() as db:
        position = Position(
            user_id=account["id"], symbol="PRIVATE.NS", entry_price=100.0, quantity=5,
            stop_loss=95.0, target=110.0, status="OPEN", opened_at=now,
        )
        db.add(position)
        await db.commit()
        await db.refresh(position)
        position_id = position.id

    response = await other.post(f"/api/portfolio/positions/{position_id}/close", headers=ORIGIN)
    assert response.status_code == 404
    assert response.json()["detail"] == "Position not found"


@pytest.mark.asyncio
async def test_legacy_unassigned_rows_are_never_served_to_a_user(client, account):
    """Pre-multi-user rows have user_id IS NULL. They must stay invisible."""
    from app.db.session import AsyncSessionLocal
    from app.models.portfolio import Portfolio
    from app.models.position import Position

    now = datetime.utcnow()
    async with AsyncSessionLocal() as db:
        db.add(Position(
            user_id=None, symbol="LEGACY.NS", entry_price=100.0, quantity=1,
            stop_loss=95.0, target=110.0, status="TARGET_HIT", exit_price=110.0,
            realized_pnl=10.0, opened_at=now, closed_at=now,
        ))
        await db.commit()
        legacy = (await db.execute(
            select(Portfolio).where(Portfolio.user_id.is_(None))
        )).scalars().all()

    assert legacy, "the test baseline should contain the preserved legacy portfolio"
    assert [p["symbol"] for p in (await client.get("/api/portfolio/history")).json()] == []
    portfolio = (await client.get("/api/portfolio/")).json()
    assert portfolio["total_trades"] == 0
    assert portfolio["available_capital"] > 0


# --------------------------------------------------------------------------- #
# Administration
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_admin_endpoints_require_admin_role(make_client, client, account):
    assert (await client.get("/api/admin/users")).status_code == 403

    response = await client.get("/api/admin/users")
    assert response.json()["detail"] == "Administrator access required."


@pytest.mark.asyncio
async def test_admin_can_list_and_manage_other_users_but_not_self(make_client, client, account):
    from app.db.session import AsyncSessionLocal
    from app.models.user import User

    other, other_account = await _new_client_with_account(make_client)

    async with AsyncSessionLocal() as db:
        await db.execute(update(User).where(User.id == account["id"]).values(role="admin"))
        await db.commit()

    listing = await client.get("/api/admin/users")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert {u["email"] for u in body["items"]} >= {account["email"], other_account["email"]}
    assert "password_hash" not in listing.text
    assert "session" not in listing.text.lower()

    self_change = await client.patch(
        f"/api/admin/users/{account['id']}", json={"role": "user"}, headers=ORIGIN
    )
    assert self_change.status_code == 400

    promote = await client.patch(
        f"/api/admin/users/{other_account['id']}", json={"role": "admin"}, headers=ORIGIN
    )
    assert promote.status_code == 200, promote.text
    assert promote.json()["role"] == "admin"

    # The promoted account's next request is authorized immediately.
    assert (await other.get("/api/admin/users")).status_code == 200

    demote = await client.patch(
        f"/api/admin/users/{other_account['id']}", json={"role": "user"}, headers=ORIGIN
    )
    assert demote.status_code == 200
    assert (await other.get("/api/admin/users")).status_code == 403

    disable = await client.patch(
        f"/api/admin/users/{other_account['id']}", json={"is_active": False}, headers=ORIGIN
    )
    assert disable.status_code == 200
    assert disable.json()["is_active"] is False
    assert (await other.get("/api/portfolio/")).status_code == 401
