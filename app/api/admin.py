"""Administrator-only user management.

Guard rails:
* every route requires an authenticated user with role == "admin";
* an admin cannot change their own role or deactivate themselves;
* the last remaining active admin cannot be demoted or disabled;
* password hashes, session tokens and reset tokens are never serialized.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.portfolio import Portfolio
from app.models.user import User
from app.schemas.admin import (
    AdminUserListResponse,
    AdminUserOut,
    AdminUserUpdateRequest,
)
from app.services.accounts import AccountError, set_user_active, set_user_role

router = APIRouter(prefix="/api/admin", tags=["administration"])


async def _active_admin_count(db: AsyncSession, excluding_user_id: int) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(User)
        .where(
            User.role == "admin",
            User.is_active.is_(True),
            User.id != excluding_user_id,
        )
    )
    return int(result.scalar() or 0)


async def _to_out(db: AsyncSession, user: User) -> AdminUserOut:
    portfolio = (
        await db.execute(select(Portfolio).where(Portfolio.user_id == user.id))
    ).scalar_one_or_none()
    return AdminUserOut(
        id=user.id,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
        updated_at=user.updated_at,
        virtual_capital=portfolio.virtual_capital if portfolio else None,
        available_capital=portfolio.available_capital if portfolio else None,
        total_trades=portfolio.total_trades if portfolio else None,
    )


@router.get("/users", response_model=AdminUserListResponse)
async def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=120),
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    query = select(User)
    count_query = select(func.count()).select_from(User)
    if search:
        pattern = f"%{search.strip().casefold()}%"
        query = query.where(User.email.like(pattern))
        count_query = count_query.where(User.email.like(pattern))

    total = int((await db.execute(count_query)).scalar() or 0)
    result = await db.execute(
        query.order_by(User.id).offset(offset).limit(limit)
    )
    users = result.scalars().all()
    return AdminUserListResponse(
        items=[await _to_out(db, u) for u in users],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/users/{user_id}", response_model=AdminUserOut)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    return await _to_out(db, user)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
async def update_user(
    user_id: int,
    payload: AdminUserUpdateRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.id == admin.id:
        raise HTTPException(400, "Administrators cannot change their own access.")

    if payload.role is not None and payload.role != user.role:
        if user.role == "admin" and await _active_admin_count(db, user.id) == 0:
            raise HTTPException(400, "At least one active administrator is required.")
        try:
            user = await set_user_role(db, user, payload.role)
        except AccountError as exc:
            raise HTTPException(exc.status_code, exc.message) from None

    if payload.is_active is not None and payload.is_active != user.is_active:
        if not payload.is_active:
            if user.role == "admin" and await _active_admin_count(db, user.id) == 0:
                raise HTTPException(400, "At least one active administrator is required.")
            if user.id == admin.id:
                raise HTTPException(400, "Administrators cannot deactivate themselves.")
        user = await set_user_active(db, user, payload.is_active)

    return await _to_out(db, user)
