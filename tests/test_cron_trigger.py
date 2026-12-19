"""Guard the external cron scanner trigger (POST /api/cron/scan).

It is the only scan trigger reachable without a browser session, so it must
fail closed: disabled when SCAN_CRON_SECRET is unset, 401 on a missing or
wrong secret, and 200 with a short summary on the right secret.
"""
import pytest
from fastapi.testclient import TestClient

SECRET = "test-cron-secret-value-1234567890"


@pytest.fixture
def client(monkeypatch):
    from tests.multiuser_support import configure_auth

    configure_auth(monkeypatch)

    from app.main import app

    return TestClient(app)


async def _fake_scan():
    return {
        "scan_status": "ok",
        "scan_timestamp": None,
        "total_scanned": 3,
        "signals": [{"symbol": "A.NS"}],
        "developing_signals": [{"symbol": "B.NS"}, {"symbol": "C.NS"}],
    }


def test_cron_scan_is_hidden_when_secret_unset(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "SCAN_CRON_SECRET", None)
    response = client.post("/api/cron/scan", headers={"X-Cron-Secret": SECRET})
    assert response.status_code == 404


@pytest.mark.parametrize("headers", [{}, {"X-Cron-Secret": "wrong-secret"}])
def test_cron_scan_rejects_missing_or_wrong_secret(client, monkeypatch, headers):
    from app.config import settings

    monkeypatch.setattr(settings, "SCAN_CRON_SECRET", SECRET)
    response = client.post("/api/cron/scan", headers=headers)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid cron secret."}


def test_cron_scan_runs_scan_with_valid_secret_without_session(client, monkeypatch):
    from app.api import cron as cron_module
    from app.config import settings

    monkeypatch.setattr(settings, "SCAN_CRON_SECRET", SECRET)
    monkeypatch.setattr(cron_module, "run_full_scan", _fake_scan)
    response = client.post(
        "/api/cron/scan",
        headers={"X-Cron-Secret": SECRET},
    )
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    body = response.json()
    assert body.pop("market_session") in ("OPEN", "CLOSED")
    assert body == {
        "scan_status": "ok",
        "scan_timestamp": None,
        "total_scanned": 3,
        "signals": 1,
        "developing_signals": 2,
    }
