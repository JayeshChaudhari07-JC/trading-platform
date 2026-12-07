"""Account lifecycle: registration, login, DB-backed sessions, password reset.

Every function here owns its own transaction boundaries where it mutates state
so the API layer cannot accidentally leave a half-registered user behind.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth import (
    PASSWORD_RESET_TTL_SECONDS,
    SESSION_TTL_SECONDS,
    AuthUser,
    dummy_password_hash,
    hash_password,
    hash_token,
    new_session_token,
    normalize_email,
    verify_password,
)
from app.models.portfolio import Portfolio
from app.models.user import PasswordResetToken, User, UserSession

logger = logging.getLogger("nse_platform.accounts")

VALID_ROLES = ("user", "admin")


class AccountError(Exception):
    """Raised for expected account-flow failures with a safe public message."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    normalized = normalize_email(email)
    result = await db.execute(select(User).where(User.email == normalized))
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: int) -> User | None:
    return await db.get(User, user_id)


async def register_user(
    db: AsyncSession, email: str, password: str, referral_code: str | None = None
) -> User:
    normalized = normalize_email(email)
    existing = await get_user_by_email(db, normalized)
    if existing is not None:
        raise AccountError("An account with this email already exists.", 409)

    # scrypt is intentionally CPU-heavy; keep it off the event loop.
    password_hash = await asyncio.to_thread(hash_password, password)
    user = User(
        email=normalized,
        password_hash=password_hash,
        role="user",
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
        # Every user gets their own portfolio and virtual capital. No existing
        # (legacy) data is ever attached here — see scripts/manage_users.py.
        # Allocate a race-free portfolio id. On PostgreSQL use the serial
        # sequence (nextval is atomic); on SQLite (writes serialise) fall back
        # to MAX(id)+1.
        bind = getattr(db, "bind", None)
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "") or ""
        is_pg = "postgres" in dialect_name
        if is_pg:
            # Ensure legacy row (id=1) exists so the sequence is past 1.
            # Advance sequence only when THIS transaction inserted the legacy row.
            try:
                res = await db.execute(
                    text(
                        "INSERT INTO portfolio (id, user_id, virtual_capital, "
                        "available_capital, total_realized_pnl, total_trades, "
                        "winning_trades, updated_at) "
                        "VALUES (1, NULL, :cap, :cap, 0, 0, 0, now()) "
                        "ON CONFLICT (id) DO NOTHING"
                    ),
                    {"cap": settings.DEFAULT_VIRTUAL_CAPITAL},
                )
                if (getattr(res, "rowcount", 0) or 0) == 1:
                    seq = await db.scalar(text("SELECT pg_get_serial_sequence('portfolio', 'id')"))
                    await db.execute(text("SELECT setval(:seq, 1)"), {"seq": seq})
            except Exception:
                pass
            seq = await db.scalar(text("SELECT pg_get_serial_sequence('portfolio', 'id')"))
            new_portfolio_id = await db.scalar(text(f"SELECT nextval('{seq}')"))
        else:
            max_portfolio_id = await db.scalar(select(func.max(Portfolio.id)))
            new_portfolio_id = max((max_portfolio_id or 0) + 1, 2)
        db.add(
            Portfolio(
                id=new_portfolio_id,
                user_id=user.id,
                virtual_capital=settings.DEFAULT_VIRTUAL_CAPITAL,
                available_capital=settings.DEFAULT_VIRTUAL_CAPITAL,
            )
        )
        # Referral attribution happens inside the registration transaction. A
        # bad or reused code is ignored, never an error the user can probe.
        if referral_code:
            from app.services.referrals import attribute

            await attribute(db, user.id, referral_code, created_at=user.created_at)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AccountError("An account with this email already exists.", 409) from None
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> User | None:
    """Constant-work credential check.

    Always performs one scrypt verification, even for an unknown address, so
    response timing does not reveal which emails are registered.
    """
    user = await get_user_by_email(db, email)
    encoded = user.password_hash if user is not None else dummy_password_hash()
    valid = await asyncio.to_thread(verify_password, password, encoded)
    if user is None or not valid or not user.is_active:
        return None
    return user


async def create_session(db: AsyncSession, user: User) -> str:
    raw_token = new_session_token()
    now = datetime.utcnow()
    # Opportunistic cleanup so the session table cannot grow without bound.
    await db.execute(
        delete(UserSession).where(UserSession.expires_at < now - timedelta(days=1))
    )
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            created_at=now,
            expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
            last_seen_at=now,
        )
    )
    await db.commit()
    return raw_token


async def resolve_session(db: AsyncSession, raw_token: str | None) -> AuthUser | None:
    if not raw_token or len(raw_token) > 256:
        return None
    now = datetime.utcnow()
    result = await db.execute(
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(
            UserSession.token_hash == hash_token(raw_token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            User.is_active.is_(True),
        )
    )
    row = result.first()
    if row is None:
        return None
    _session, user = row
    return AuthUser(
        id=user.id,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )


async def revoke_session(db: AsyncSession, raw_token: str | None) -> None:
    if not raw_token:
        return
    await db.execute(
        update(UserSession)
        .where(UserSession.token_hash == hash_token(raw_token), UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.utcnow())
    )
    await db.commit()


async def revoke_all_sessions(db: AsyncSession, user_id: int) -> None:
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.utcnow())
    )
    await db.commit()


async def issue_password_reset_token(db: AsyncSession, user: User) -> str:
    """Create a single-use reset token, invalidating any earlier ones."""
    now = datetime.utcnow()
    await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    raw_token = new_session_token()
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            created_at=now,
            expires_at=now + timedelta(seconds=PASSWORD_RESET_TTL_SECONDS),
        )
    )
    await db.commit()
    return raw_token


async def consume_password_reset_token(
    db: AsyncSession, raw_token: str, new_password: str
) -> User:
    if not raw_token or len(raw_token) > 256:
        raise AccountError("This reset link is invalid or has expired.", 400)
    now = datetime.utcnow()
    result = await db.execute(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_token(raw_token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
    )
    reset = result.scalar_one_or_none()
    if reset is None:
        raise AccountError("This reset link is invalid or has expired.", 400)

    user = await db.get(User, reset.user_id)
    if user is None or not user.is_active:
        raise AccountError("This reset link is invalid or has expired.", 400)

    user.password_hash = await asyncio.to_thread(hash_password, new_password)
    user.updated_at = now
    reset.used_at = now
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()
    await db.refresh(user)
    return user


async def set_user_role(db: AsyncSession, user: User, role: str) -> User:
    if role not in VALID_ROLES:
        raise AccountError("Invalid role.", 400)
    user.role = role
    user.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user)
    return user


async def change_password(
    db: AsyncSession,
    user: User,
    current_password: str,
    new_password: str,
    keep_session_token: str | None = None,
) -> None:
    """Verify the current password, set a new one, revoke other sessions.

    The session identified by ``keep_session_token`` (if provided) is kept so
    the caller stays signed in; every other session is revoked.
    """
    from app.core.auth import hash_password, verify_password

    valid = await asyncio.to_thread(verify_password, current_password, user.password_hash)
    if not valid:
        raise AccountError("Current password is incorrect.", 400)

    user.password_hash = await asyncio.to_thread(hash_password, new_password)
    user.updated_at = datetime.utcnow()
    if keep_session_token:
        await db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
                UserSession.token_hash != hash_token(keep_session_token),
            )
            .values(revoked_at=datetime.utcnow())
        )
    else:
        await revoke_all_sessions(db, user.id)
    await db.commit()


async def update_preferences(db: AsyncSession, user: User, preferences: dict) -> User:
    merged = dict(user.preferences or {})
    merged.update(preferences or {})
    user.preferences = merged
    user.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user)
    return user


async def set_user_active(db: AsyncSession, user: User, is_active: bool) -> User:
    user.is_active = is_active
    user.updated_at = datetime.utcnow()
    if not is_active:
        await revoke_all_sessions(db, user.id)
    await db.commit()
    await db.refresh(user)
    return user
