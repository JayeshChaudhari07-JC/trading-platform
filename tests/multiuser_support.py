"""Shared helpers for multi-user authentication tests.

Registration is the only way to create an account in tests; there is no
seed/default user and no default password anywhere in the application.
"""
from __future__ import annotations

import secrets

BASE_URL = "http://testserver"
DEFAULT_PASSWORD = "Correct-Horse-Battery-9"


def configure_auth(monkeypatch) -> dict:
    """Install a valid auth configuration for a test and reset rate limits."""
    from app.config import settings
    from app.core.auth import (
        forgot_password_limiter,
        login_limiter,
        register_limiter,
        reset_password_limiter,
    )

    monkeypatch.setattr(settings, "AUTH_SESSION_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    for limiter in (
        login_limiter,
        register_limiter,
        forgot_password_limiter,
        reset_password_limiter,
    ):
        limiter.clear_all()
    return {"configured": True}


def random_email(prefix: str = "trader") -> str:
    return f"{prefix}-{secrets.token_hex(8)}@example.test"


def _install_csrf(client) -> None:
    token = client.cookies.get("csrf_token")
    assert token, "registration/login must set a CSRF cookie"
    client.headers["X-CSRF-Token"] = token


def sync_register(client, email: str | None = None, password: str | None = None) -> dict:
    email = email or random_email()
    password = password or DEFAULT_PASSWORD
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": password},
        headers={"Origin": BASE_URL},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    _install_csrf(client)
    return {
        "email": email,
        "password": password,
        "id": body["user"]["id"],
        "role": body["user"]["role"],
    }


async def async_register(client, email: str | None = None, password: str | None = None) -> dict:
    email = email or random_email()
    password = password or DEFAULT_PASSWORD
    response = await client.post(
        "/api/auth/register",
        json={"email": email, "password": password},
        headers={"Origin": BASE_URL},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    _install_csrf(client)
    return {
        "email": email,
        "password": password,
        "id": body["user"]["id"],
        "role": body["user"]["role"],
    }


async def async_login(client, email: str, password: str):
    return await client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"Origin": BASE_URL},
    )
