#!/usr/bin/env python3
"""Operator CLI for account bootstrap and legacy-data assignment.

This script NEVER runs migrations. Run `alembic upgrade head` yourself, after
reviewing the migration, before using any command here.

Examples
--------
    # Inspect accounts and how much pre-multi-user data is still unassigned
    python scripts/manage_users.py list

    # Promote an existing, already-registered account to administrator
    python scripts/manage_users.py promote trader@example.com

    # Disable an account and revoke all of its active sessions
    python scripts/manage_users.py deactivate trader@example.com

    # Create an administrator. The password is read from a prompt or stdin;
    # there is no built-in or default password.
    python scripts/manage_users.py create-admin ops@example.com

    # Issue a one-time reset link when SMTP is not configured
    python scripts/manage_users.py reset-link trader@example.com

    # Preview assigning legacy rows to one account (default is a dry run)
    python scripts/manage_users.py assign-legacy --email trader@example.com

    # Perform the assignment only with the explicit confirmation token
    python scripts/manage_users.py assign-legacy --email trader@example.com --confirm ASSIGN-LEGACY-DATA
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import func, select, update  # noqa: E402

from app.config import settings  # noqa: E402
from app.core.auth import normalize_email, validate_password_strength  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.alert import Alert  # noqa: E402
from app.models.portfolio import Portfolio  # noqa: E402
from app.models.position import Position  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.watchlist import WatchlistItem  # noqa: E402
from app.services.accounts import (  # noqa: E402
    AccountError,
    get_user_by_email,
    issue_password_reset_token,
    register_user,
    set_user_active,
)
from app.services.mailer import build_reset_link  # noqa: E402

CONFIRM_TOKEN = "ASSIGN-LEGACY-DATA"


async def _find_user(db, email: str) -> User:
    user = await get_user_by_email(db, email)
    if user is None:
        raise SystemExit(f"No account found for {normalize_email(email)}")
    return user


async def cmd_list(_args) -> None:
    async with AsyncSessionLocal() as db:
        users = (await db.execute(select(User).order_by(User.id))).scalars().all()
        print(f"{'id':>5}  {'role':<6} {'active':<6} email")
        for u in users:
            print(f"{u.id:>5}  {u.role:<6} {str(u.is_active):<6} {u.email}")
        print(f"\naccounts: {len(users)}")

        legacy = {
            "portfolio": await _count(db, Portfolio),
            "positions": await _count(db, Position),
            "watchlist_items": await _count(db, WatchlistItem),
            "alerts": await _count(db, Alert),
        }
        print("unassigned legacy rows (user_id IS NULL):")
        for table, count in legacy.items():
            print(f"  {table:<16} {count}")


async def _count(db, model) -> int:
    result = await db.execute(
        select(func.count()).select_from(model).where(model.user_id.is_(None))
    )
    return int(result.scalar() or 0)


async def cmd_promote(args) -> None:
    async with AsyncSessionLocal() as db:
        user = await _find_user(db, args.email)
        user.role = "admin"
        user.is_active = True
        await db.commit()
        print(f"{user.email} is now an active administrator.")


async def cmd_deactivate(args) -> None:
    async with AsyncSessionLocal() as db:
        user = await _find_user(db, args.email)
        await set_user_active(db, user, False)
        print(f"{user.email} is now disabled and all sessions were revoked.")


async def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("New password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            raise SystemExit("Passwords do not match.")
    error = validate_password_strength(password)
    if error:
        raise SystemExit(error)
    return password


async def cmd_create_admin(args) -> None:
    password = await _read_password(args.password_stdin)
    async with AsyncSessionLocal() as db:
        try:
            user = await register_user(db, normalize_email(args.email), password)
        except AccountError as exc:
            raise SystemExit(exc.message) from None
        user.role = "admin"
        await db.commit()
        print(f"Created administrator {user.email} (id={user.id}).")


async def cmd_reset_link(args) -> None:
    async with AsyncSessionLocal() as db:
        user = await _find_user(db, args.email)
        token = await issue_password_reset_token(db, user)
        print("One-time reset link (deliver over a trusted channel; expires in 30 minutes):")
        print(build_reset_link(token))
        print("\nThis link is a credential. It is valid once and is not stored in plaintext.")


async def cmd_assign_legacy(args) -> None:
    async with AsyncSessionLocal() as db:
        user = await _find_user(db, args.email)

        owned_portfolio = (
            await db.execute(select(Portfolio).where(Portfolio.user_id == user.id))
        ).scalar_one_or_none()
        legacy_portfolio = (
            await db.execute(
                select(Portfolio).where(Portfolio.user_id.is_(None)).order_by(Portfolio.id)
            )
        ).scalars().all()
        legacy_positions = await _count(db, Position)
        legacy_watchlist = await _count(db, WatchlistItem)
        legacy_alerts = await _count(db, Alert)

        print(f"Target account : {user.email} (id={user.id})")
        print(f"Legacy portfolios: {len(legacy_portfolio)} | positions: {legacy_positions} | "
              f"watchlist: {legacy_watchlist} | alerts: {legacy_alerts}")
        if owned_portfolio is not None:
            raise SystemExit(
                "This account already owns a portfolio. Refusing to merge two portfolios."
            )

        if args.confirm != CONFIRM_TOKEN:
            print("\nDRY RUN — nothing changed. Re-run with --confirm", CONFIRM_TOKEN, "to apply.")
            return

        await db.execute(
            update(Portfolio)
            .where(Portfolio.user_id.is_(None))
            .values(user_id=user.id)
        )
        await db.execute(
            update(Position).where(Position.user_id.is_(None)).values(user_id=user.id)
        )
        await db.execute(
            update(WatchlistItem)
            .where(WatchlistItem.user_id.is_(None))
            .values(user_id=user.id)
        )
        await db.execute(update(Alert).where(Alert.user_id.is_(None)).values(user_id=user.id))
        await db.commit()
        print(f"Assigned legacy rows to {user.email}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List accounts and unassigned legacy rows").set_defaults(func=cmd_list)

    p = sub.add_parser("promote", help="Promote an existing account to administrator")
    p.add_argument("email")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser(
        "deactivate",
        help="Disable an account and revoke all of its active sessions",
    )
    p.add_argument("email")
    p.set_defaults(func=cmd_deactivate)

    p = sub.add_parser("create-admin", help="Create an administrator (no default password)")
    p.add_argument("email")
    p.add_argument("--password-stdin", action="store_true", help="Read the password from stdin")
    p.set_defaults(func=cmd_create_admin)

    p = sub.add_parser("reset-link", help="Issue a one-time password reset link")
    p.add_argument("email")
    p.set_defaults(func=cmd_reset_link)

    p = sub.add_parser(
        "assign-legacy",
        help="Assign ALL unassigned legacy rows to one account (dry-run by default)",
    )
    p.add_argument("--email", required=True)
    p.add_argument("--confirm", default="", help=f"Must equal {CONFIRM_TOKEN} to apply")
    p.set_defaults(func=cmd_assign_legacy)

    args = parser.parse_args()
    print(f"database: {settings.DATABASE_URL.split('@')[-1] if '@' in settings.DATABASE_URL else 'sqlite'}")
    asyncio.run(args.func(args))


if __name__ == "__main__":
    main()
