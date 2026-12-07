import secrets

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


@pytest.fixture
def auth_context(monkeypatch):
    from tests.multiuser_support import configure_auth

    configure_auth(monkeypatch)

    from app.main import app

    return TestClient(app, follow_redirects=False)


def test_password_hash_verifies_without_storing_plaintext():
    from app.core.auth import hash_password, verify_password

    password = secrets.token_urlsafe(24)
    encoded = hash_password(password)
    assert encoded.startswith("scrypt$")
    assert password not in encoded
    assert verify_password(password, encoded)
    assert not verify_password(secrets.token_urlsafe(24), encoded)


@pytest.mark.parametrize("malformed_component", ["!!!!", "a"])
def test_malformed_password_hash_base64_is_rejected(malformed_component):
    from app.core.auth import AuthConfigurationError, hash_password, verify_password

    encoded = hash_password(secrets.token_urlsafe(24))
    _, salt, digest = encoded.split("$")
    for malformed_hash in (
        f"scrypt${malformed_component}${digest}",
        f"scrypt${salt}${malformed_component}",
    ):
        # A malformed verifier must fail closed, never raise into a 500.
        assert not verify_password("anything", malformed_hash)
        with pytest.raises(AuthConfigurationError):
            from app.core.auth import _parse_password_hash

            _parse_password_hash(malformed_hash)


def test_password_policy_enforced():
    from app.core.auth import hash_password, validate_password_strength

    assert validate_password_strength("short") is not None
    assert validate_password_strength("x" * 12) is None
    assert validate_password_strength(" padded-password ") is not None
    with pytest.raises(ValueError):
        hash_password("short")


def test_rate_limit_client_key_uses_proxy_appended_hop_only():
    from app.core.auth import client_identifier

    # Client-supplied prefix is ignored; the proxy-appended right-most entry wins.
    assert client_identifier("1.2.3.4, 9.9.9.9", "10.0.0.1") == "9.9.9.9"
    assert client_identifier(None, "10.0.0.1") == "10.0.0.1"
    assert client_identifier("", None) == "unknown"
    assert client_identifier("  ,  ", "10.0.0.1") == "10.0.0.1"


def test_csrf_tokens_are_signed_and_reject_tampering():
    from app.core.auth import is_valid_csrf_token, new_csrf_token

    secret = secrets.token_urlsafe(48)
    token = new_csrf_token(secret)
    assert is_valid_csrf_token(token, secret)
    assert not is_valid_csrf_token(token + "x", secret)
    assert not is_valid_csrf_token(token, secrets.token_urlsafe(48))
    assert not is_valid_csrf_token("!!!!", secret)
    assert not is_valid_csrf_token(None, secret)


def test_protected_routes_require_login_and_health_is_minimal(auth_context):
    client = auth_context
    # Public marketing + auth pages are anonymous.
    assert client.get("/").status_code == 200
    assert client.get("/features").status_code == 200
    # Workspace deep links redirect to login, preserving the target.
    assert client.get("/app").status_code == 303
    assert client.get("/app").headers["location"] == "/login?next=/app"
    assert client.get("/api/signals/market-status").status_code == 401
    assert client.get("/docs").status_code == 401

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}


def test_public_marketing_routes_and_assets_are_served(auth_context):
    client = auth_context
    public_paths = (
        "/", "/features", "/trading-indicators", "/ai-signals", "/strategies",
        "/market-scanner", "/pricing", "/brokers", "/about", "/contact", "/faq",
        "/terms", "/privacy", "/risk-disclosure", "/login", "/register",
        "/forgot-password", "/reset-password",
    )
    for path in public_paths:
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/html" in response.headers.get("content-type", ""), path

    for path, content_type in (
        ("/styles/tokens.css", "text/css"),
        ("/js/main.js", "text/javascript"),
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert content_type in response.headers.get("content-type", ""), path


def test_workspace_deep_links_redirect_and_unknown_routes_are_gated(auth_context):
    client = auth_context
    for path in ("/app", "/app/history", "/app/signals/RELIANCE.NS"):
        response = client.get(path)
        assert response.status_code == 303, path
        assert response.headers["location"] == f"/login?next={path}", path

    # Unauthenticated unknown routes are gated by auth (401), not 404.
    assert client.get("/this-route-does-not-exist").status_code == 401
    assert client.get("/api/nope").status_code == 401

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 401, path


def test_public_allowlist_is_get_head_only(auth_context):
    client = auth_context
    response = client.post("/features", headers={"Origin": "http://testserver"})
    assert response.status_code in (401, 404, 405), response.status_code


def test_all_spa_routes_serve_shell_when_authenticated(auth_context):
    from tests.multiuser_support import sync_register

    client = auth_context
    sync_register(client)

    spa_routes = (
        "/", "/features", "/trading-indicators", "/ai-signals", "/strategies",
        "/market-scanner", "/pricing", "/brokers", "/about", "/contact", "/faq",
        "/terms", "/privacy", "/risk-disclosure", "/login", "/register",
        "/forgot-password", "/reset-password", "/app", "/app/signals",
        "/app/signals/RELIANCE.NS", "/app/charts", "/app/indicators",
        "/app/scanner", "/app/strategies", "/app/backtesting", "/app/diagnostics",
        "/app/positions", "/app/history", "/app/portfolio", "/app/watchlist",
        "/app/analytics", "/app/profile", "/app/settings", "/app/broker-linking",
        "/app/cashback", "/app/wallet", "/app/withdrawals", "/app/partner",
        "/app/referrals", "/app/notifications", "/app/admin", "/app/admin/users",
        "/app/admin/brokers", "/app/admin/audit",
    )
    assert len(spa_routes) == 45, len(spa_routes)
    for path in spa_routes:
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/html" in response.headers.get("content-type", ""), path

    # Authenticated unknown route -> genuine 404 (not a 200 shell).
    assert client.get("/this-route-does-not-exist").status_code == 404


def test_registration_sets_http_only_session_cookie(auth_context):
    from tests.multiuser_support import DEFAULT_PASSWORD, random_email

    client = auth_context
    email = random_email()
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": DEFAULT_PASSWORD},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user"]["email"] == email
    assert body["user"]["role"] == "user"
    assert DEFAULT_PASSWORD not in response.text

    cookie_header = response.headers["set-cookie"].lower()
    assert "trading_session=" in cookie_header
    assert "httponly" in cookie_header
    assert "samesite=strict" in cookie_header
    assert "secure" not in cookie_header  # development
    assert client.cookies.get("csrf_token")

    assert client.get("/api/signals/market-status").status_code == 200
    assert client.get("/api/auth/me").json()["user"]["email"] == email


def test_login_rejects_bad_credentials_and_foreign_origins(auth_context):
    from tests.multiuser_support import DEFAULT_PASSWORD, async_register  # noqa: F401
    from tests.multiuser_support import random_email, sync_register

    client = auth_context
    account = sync_register(client)

    logout = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert logout.status_code == 200
    assert client.get("/api/signals/market-status").status_code == 401

    invalid = client.post(
        "/api/auth/login",
        json={"email": account["email"], "password": "wrong-password-123"},
        headers={"Origin": "http://testserver"},
    )
    assert invalid.status_code == 401
    assert invalid.json() == {"detail": "Invalid credentials."}
    assert account["password"] not in invalid.text

    cross_origin = client.post(
        "/api/auth/login",
        json={"email": account["email"], "password": DEFAULT_PASSWORD},
        headers={"Origin": "https://attacker.example"},
    )
    assert cross_origin.status_code == 403

    login = client.post(
        "/api/auth/login",
        json={"email": account["email"], "password": DEFAULT_PASSWORD},
        headers={"Origin": "http://testserver"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["email"] == account["email"]
    client.headers["X-CSRF-Token"] = client.cookies.get("csrf_token")

    logout = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert logout.status_code == 200
    assert client.get("/api/signals/market-status").status_code == 401


def test_websocket_requires_same_origin_authenticated_session(auth_context):
    from tests.multiuser_support import sync_register

    client = auth_context
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/api/signals/ws",
            headers={"Origin": "http://testserver"},
        ):
            pass

    sync_register(client)
    with client.websocket_connect(
        "/api/signals/ws",
        headers={"Origin": "http://testserver"},
    ) as websocket:
        websocket.close()


def test_missing_auth_configuration_fails_closed(auth_context, monkeypatch):
    from app.config import settings

    client = auth_context
    monkeypatch.setattr(settings, "AUTH_SESSION_SECRET", None)
    assert client.get("/api/signals/market-status").status_code == 503
    assert client.get("/health").json() == {"status": "ok"}

    login = client.post(
        "/api/auth/login",
        json={"email": "someone@example.test", "password": "whatever-password-1"},
        headers={"Origin": "http://testserver"},
    )
    assert login.status_code == 503

    with pytest.raises(RuntimeError, match="AUTH_SESSION_SECRET must be configured"):
        with TestClient(client.app):
            pass


def test_production_session_cookie_is_secure(auth_context, monkeypatch):
    from app.config import settings
    from tests.multiuser_support import DEFAULT_PASSWORD, random_email

    client = auth_context
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    email = random_email()
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": DEFAULT_PASSWORD},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 201
    assert "secure" in response.headers["set-cookie"].lower()


def test_login_is_rate_limited(auth_context):
    from tests.multiuser_support import sync_register

    client = auth_context
    account = sync_register(client)
    client.post("/api/auth/logout", headers={"Origin": "http://testserver"})

    for _ in range(5):
        response = client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": "wrong-password-123"},
            headers={"Origin": "http://testserver"},
        )
        assert response.status_code == 401

    limited = client.post(
        "/api/auth/login",
        json={"email": account["email"], "password": account["password"]},
        headers={"Origin": "http://testserver"},
    )
    assert limited.status_code == 429
    assert account["password"] not in limited.text
