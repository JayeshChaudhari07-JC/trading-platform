"""Regression guard: every response must carry the security headers.

The headers are added by the outer middleware in app/main.py. These tests
cover the three response types: the SPA page, a static asset, and an
unauthenticated API response.
"""
import pytest
from fastapi.testclient import TestClient

EXPECTED_HEADERS = {
    "content-security-policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}


@pytest.fixture
def client(monkeypatch):
    from tests.multiuser_support import configure_auth

    configure_auth(monkeypatch)

    from app.main import app

    return TestClient(app, follow_redirects=False)


@pytest.mark.parametrize(
    "path, expected_status",
    [
        ("/", 200),
        ("/js/main.js", 200),
        ("/api/me", 401),
    ],
)
def test_security_headers_present(client, path, expected_status):
    response = client.get(path)
    assert response.status_code == expected_status
    for name, value in EXPECTED_HEADERS.items():
        assert response.headers.get(name) == value, f"{name} missing or wrong on {path}"
