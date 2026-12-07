"""Symmetric encryption for stored provider credentials.

AES-128-CBC + HMAC-SHA256 (Fernet) with a key derived from
``AUTH_SESSION_SECRET``. The secret never leaves the process; ciphertext lives
in the database. If the deployment has no secret, encryption fails closed and
callers must refuse to store credentials.
"""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


class VaultError(Exception):
    """Raised when credentials cannot be encrypted or decrypted safely."""


def _fernet() -> Fernet:
    secret = settings.AUTH_SESSION_SECRET
    if not secret or len(secret) < 32:
        raise VaultError("Credential storage is unavailable: AUTH_SESSION_SECRET is not configured.")
    key = base64.urlsafe_b64encode(hashlib.sha256(("broker-vault:" + secret).encode()).digest())
    return Fernet(key)


def encrypt_secret(value: str) -> str:
    if not value:
        raise VaultError("Refusing to store an empty credential.")
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:  # wrong key or tampered ciphertext
        raise VaultError("Stored credential could not be decrypted.") from exc


def mask(value: str | None, keep: int = 4) -> str:
    """Last-4 display form; never returns enough to reconstruct a secret."""
    if not value:
        return ""
    cleaned = str(value).strip()
    if len(cleaned) <= keep:
        return "•" * len(cleaned)
    return "•" * (len(cleaned) - keep) + cleaned[-keep:]
