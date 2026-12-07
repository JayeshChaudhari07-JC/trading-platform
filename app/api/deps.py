"""Request-scoped authentication dependencies.

The middleware has already resolved the session and attached an immutable
AuthUser to ``request.state``; these helpers only read it, so they cannot be
bypassed by calling an endpoint function directly with a forged object.
"""
from fastapi import Depends, HTTPException, Request

from app.core.auth import AuthUser


def get_current_user(request: Request) -> AuthUser:
    user = getattr(request.state, "user", None)
    if not isinstance(user, AuthUser):
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={"Cache-Control": "no-store"},
        )
    return user


def require_admin(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Administrator access required.",
            headers={"Cache-Control": "no-store"},
        )
    return user
