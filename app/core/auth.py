"""Multi-user authentication primitives.

Design notes
------------
* Passwords: scrypt verifiers, never reversible encryption.
* Sessions: a random 256-bit bearer token in an HttpOnly cookie; the database
  stores only its SHA-256 digest, so sessions can be revoked server-side.
* CSRF: double-submit token. A second, JS-readable cookie carries a
  secret-signed value that must be echoed in a request header on every
  state-changing request. Combined with SameSite=Strict and the existing
  Origin check this blocks cross-site request forgery without server state.
* Rate limiting: per-key in-memory windows. Single-process deployment, matching
  the existing architecture; a multi-process deployment should move these to a
  shared store.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
from datetime import datetime
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from urllib.parse import urlsplit

SESSION_COOKIE_NAME = "trading_session"
CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"

SESSION_TTL_SECONDS = 8 * 60 * 60
PASSWORD_RESET_TTL_SECONDS = 30 * 60

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 256
EMAIL_MAX_LENGTH = 254

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_KEY_LENGTH = 32

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251})\.[A-Za-z]{2,63}$")

# A verifier for a random password that is never disclosed. Used to keep the
# failed-login path computationally indistinguishable from a real verification.
_DUMMY_HASH: str | None = None
_DUMMY_HASH_LOCK = threading.Lock()


class AuthConfigurationError(ValueError):
    """Raised when required authentication settings are missing or invalid."""


@dataclass(frozen=True)
class AuthUser:
    """Immutable identity attached to a request (safe to hold after the DB
    session that produced it has closed)."""

    id: int
    email: str
    role: str
    is_active: bool
    created_at: datetime | None = None


# --------------------------------------------------------------------------- #
# Password hashing
# --------------------------------------------------------------------------- #

def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.b64decode(value + padding, altchars=b"-_", validate=True)


def _parse_password_hash(encoded: str) -> tuple[bytes, bytes]:
    try:
        algorithm, salt_text, digest_text = encoded.split("$")
        salt = _b64decode(salt_text)
        digest = _b64decode(digest_text)
    except (ValueError, UnicodeEncodeError, binascii.Error):
        raise AuthConfigurationError("Password hash is malformed.") from None

    if algorithm != "scrypt" or len(salt) != 16 or len(digest) != SCRYPT_KEY_LENGTH:
        raise AuthConfigurationError("Password hash is malformed.")
    return salt, digest


def validate_password_strength(password: str) -> str | None:
    """Return a user-facing error message, or None when acceptable."""
    if not isinstance(password, str):
        return "Password must be a string."
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must contain at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must contain at most {PASSWORD_MAX_LENGTH} characters."
    if password.strip() != password:
        return "Password must not begin or end with whitespace."
    if not password.strip():
        return "Password must not be blank."
    return None


def hash_password(password: str) -> str:
    error = validate_password_strength(password)
    if error:
        raise ValueError(error)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_KEY_LENGTH,
    )
    return f"scrypt${_b64encode(salt)}${_b64encode(digest)}"


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        salt, expected = _parse_password_hash(encoded_hash)
    except AuthConfigurationError:
        return False
    actual = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_KEY_LENGTH,
    )
    return hmac.compare_digest(actual, expected)


def dummy_password_hash() -> str:
    """A stable, undisclosed verifier used for timing-equalised failed logins."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        with _DUMMY_HASH_LOCK:
            if _DUMMY_HASH is None:
                _DUMMY_HASH = hash_password(secrets.token_urlsafe(32))
    return _DUMMY_HASH


# --------------------------------------------------------------------------- #
# Email validation
# --------------------------------------------------------------------------- #

def normalize_email(email: str) -> str:
    return email.strip().casefold()


def is_valid_email(email: str) -> bool:
    if not isinstance(email, str) or len(email) > EMAIL_MAX_LENGTH:
        return False
    if email != email.strip() or email != email.casefold():
        return False
    return bool(_EMAIL_RE.match(email))


# --------------------------------------------------------------------------- #
# Session + CSRF tokens
# --------------------------------------------------------------------------- #

def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_csrf_token(session_secret: str) -> str:
    nonce = secrets.token_urlsafe(24)
    signature = hmac.new(
        session_secret.encode("utf-8"), nonce.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{nonce}.{_b64encode(signature)}"


def is_valid_csrf_token(token: str | None, session_secret: str) -> bool:
    if not token or len(token) > 256:
        return False
    try:
        nonce, signature_text = token.split(".")
        supplied = _b64decode(signature_text)
    except (ValueError, UnicodeEncodeError, binascii.Error):
        return False
    if not nonce:
        return False
    expected = hmac.new(
        session_secret.encode("utf-8"), nonce.encode("ascii"), hashlib.sha256
    ).digest()
    return hmac.compare_digest(supplied, expected)


def validate_auth_configuration(session_secret: str | None) -> None:
    """Sessions are DB-backed; the secret is required to sign CSRF tokens and
    to keep failing closed when the deployment is misconfigured."""
    if not session_secret:
        raise AuthConfigurationError("AUTH_SESSION_SECRET must be configured.")
    if len(session_secret.encode("utf-8")) < 32:
        raise AuthConfigurationError("AUTH_SESSION_SECRET must contain at least 32 bytes.")


def is_same_origin(origin: str | None, host: str | None) -> bool:
    if not origin or not host:
        return False
    try:
        parsed = urlsplit(origin)
        return (
            parsed.scheme in ("http", "https")
            and parsed.netloc.casefold() == host.casefold()
            and not parsed.username
            and not parsed.password
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


# --------------------------------------------------------------------------- #
# Rate limiting
# --------------------------------------------------------------------------- #

def client_identifier(forwarded_for: str | None, peer: str | None) -> str:
    """Best-effort client key for rate limiting behind a reverse proxy.

    The right-most X-Forwarded-For entry is the one appended by the trusted
    proxy closest to us; earlier entries are client-supplied and spoofable, so
    they are ignored. Falls back to the socket peer, then to a constant.
    """
    if forwarded_for:
        parts = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        if parts:
            return parts[-1][:64]
    return (peer or "unknown")[:64]


class RateLimiter:
    """Sliding-window in-memory limiter keyed by client identity.

    Bounded at 4096 tracked keys; overflow is attributed to a single bucket so
    memory cannot grow without bound under a spoofed-IP flood.
    """

    _MAX_KEYS = 4096

    def __init__(self, window_seconds: float, max_attempts: int) -> None:
        self.window_seconds = window_seconds
        self.max_attempts = max_attempts
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _bucket(self, key: str) -> deque[float]:
        if key not in self._attempts and len(self._attempts) >= self._MAX_KEYS:
            return self._attempts["__overflow__"]
        return self._attempts[key]

    def allow(self, key: str, now: float | None = None) -> bool:
        current = now if now is not None else time.monotonic()
        cutoff = current - self.window_seconds
        with self._lock:
            for existing in list(self._attempts):
                attempts = self._attempts[existing]
                while attempts and attempts[0] <= cutoff:
                    attempts.popleft()
                if not attempts:
                    del self._attempts[existing]
            return len(self._bucket(key)) < self.max_attempts

    def hit(self, key: str, now: float | None = None) -> None:
        current = now if now is not None else time.monotonic()
        with self._lock:
            self._bucket(key).append(current)

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._attempts.clear()


login_limiter = RateLimiter(15 * 60, 5)
register_limiter = RateLimiter(60 * 60, 10)
forgot_password_limiter = RateLimiter(60 * 60, 5)
reset_password_limiter = RateLimiter(60 * 60, 10)


# Backwards-compatible aliases for the previous single-user helpers.
def login_attempt_allowed(client_key: str, now: float | None = None) -> bool:
    return login_limiter.allow(client_key, now)


def record_login_failure(client_key: str, now: float | None = None) -> None:
    login_limiter.hit(client_key, now)


def clear_login_failures(client_key: str) -> None:
    login_limiter.reset(client_key)
