"""Registration, sign-in/out, session identity and password reset."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.core.auth import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AuthConfigurationError,
    client_identifier,
    forgot_password_limiter,
    is_valid_csrf_token,
    is_valid_email,
    login_limiter,
    new_csrf_token,
    normalize_email,
    register_limiter,
    reset_password_limiter,
    validate_auth_configuration,
    validate_password_strength,
)
from app.db.session import get_db
from app.services.accounts import (
    AccountError,
    authenticate_user,
    change_password,
    consume_password_reset_token,
    create_session,
    get_user_by_email,
    get_user_by_id,
    issue_password_reset_token,
    register_user,
    resolve_session,
    revoke_session,
    update_preferences,
)
from app.services.mailer import send_password_reset_email

router = APIRouter(prefix="/api/auth", tags=["authentication"])

_GENERIC_RESET_MESSAGE = (
    "If an account exists for that address, a password reset link has been sent."
)


def _no_store(payload: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=payload,
        headers={"Cache-Control": "no-store"},
    )


def _client_key(request: Request) -> str:
    return client_identifier(
        request.headers.get("x-forwarded-for"),
        request.client.host if request.client else None,
    )


def _cookie_secure() -> bool:
    return settings.ENVIRONMENT.casefold() != "development"


def _set_session_cookies(response: JSONResponse, raw_token: str) -> str:
    """Attach the session cookie and a fresh double-submit CSRF cookie.

    The session bearer token is written ONLY to an HttpOnly cookie; it is
    never returned in the response body or a header. The CSRF value is
    deliberately readable by same-origin JavaScript.
    """
    assert settings.AUTH_SESSION_SECRET is not None
    csrf_value = new_csrf_token(settings.AUTH_SESSION_SECRET)
    secure = _cookie_secure()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_value,
        max_age=SESSION_TTL_SECONDS,
        httponly=False,
        secure=secure,
        samesite="strict",
        path="/",
    )
    return csrf_value


def _clear_session_cookies(response: JSONResponse) -> None:
    secure = _cookie_secure()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME, httponly=True, secure=secure, samesite="strict", path="/"
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME, httponly=False, secure=secure, samesite="strict", path="/"
    )


def _public_user(user) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


async def _json_body(request: Request) -> dict | None:
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _config_error() -> JSONResponse | None:
    try:
        validate_auth_configuration(settings.AUTH_SESSION_SECRET)
    except AuthConfigurationError:
        return _no_store({"detail": "Authentication is unavailable."}, 503)
    return None


@router.post("/register")
async def register(request: Request, db: AsyncSession = Depends(get_db)):
    error = _config_error()
    if error:
        return error

    client_key = _client_key(request)
    if not register_limiter.allow(client_key):
        return _no_store({"detail": "Too many registration attempts. Try again later."}, 429)

    payload = await _json_body(request)
    email = payload.get("email") if payload else None
    password = payload.get("password") if payload else None
    if not isinstance(email, str) or not isinstance(password, str):
        return _no_store({"detail": "Email and password are required."}, 400)

    normalized = normalize_email(email)
    if not is_valid_email(normalized):
        return _no_store({"detail": "Enter a valid email address."}, 400)
    strength_error = validate_password_strength(password)
    if strength_error:
        return _no_store({"detail": strength_error}, 400)

    referral_code = payload.get("referral_code") if payload else None
    if referral_code is not None and not isinstance(referral_code, str):
        referral_code = None
    if isinstance(referral_code, str):
        referral_code = referral_code.strip()[:24]

    register_limiter.hit(client_key)
    try:
        user = await register_user(db, normalized, password, referral_code)
    except AccountError as exc:
        return _no_store({"detail": exc.message}, exc.status_code)
    except ValueError as exc:  # password policy raised outside validation
        return _no_store({"detail": str(exc)}, 400)

    raw_token = await create_session(db, user)
    response = _no_store({"authenticated": True, "user": _public_user(user)}, 201)
    csrf = _set_session_cookies(response, raw_token)
    response.headers["X-CSRF-Token"] = csrf
    return response


@router.post("/login")
async def login(request: Request, db: AsyncSession = Depends(get_db)):
    error = _config_error()
    if error:
        return error

    client_key = _client_key(request)
    if not login_limiter.allow(client_key):
        return _no_store({"detail": "Too many sign-in attempts. Try again later."}, 429)

    payload = await _json_body(request)
    email = payload.get("email") if payload else None
    password = payload.get("password") if payload else None
    if not isinstance(email, str) or not isinstance(password, str):
        return _no_store({"detail": "Invalid credentials."}, 401)
    if not 1 <= len(password) <= 1024 or len(email) > 320:
        return _no_store({"detail": "Invalid credentials."}, 401)

    user = await authenticate_user(db, email, password)
    if user is None:
        login_limiter.hit(client_key)
        return _no_store({"detail": "Invalid credentials."}, 401)

    login_limiter.reset(client_key)
    raw_token = await create_session(db, user)
    response = _no_store({"authenticated": True, "user": _public_user(user)})
    csrf = _set_session_cookies(response, raw_token)
    response.headers["X-CSRF-Token"] = csrf
    return response


@router.post("/logout")
async def logout(request: Request, db: AsyncSession = Depends(get_db)):
    await revoke_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    response = _no_store({"authenticated": False})
    _clear_session_cookies(response)
    return response


@router.get("/me")
async def me(request: Request, db: AsyncSession = Depends(get_db)):
    user = await resolve_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        return _no_store({"detail": "Authentication required."}, 401)

    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    secret = settings.AUTH_SESSION_SECRET or ""
    payload = {
        "authenticated": True,
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "is_active": user.is_active,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
    }
    response = _no_store(payload)
    if not csrf_cookie or not is_valid_csrf_token(csrf_cookie, secret):
        if secret:
            csrf = new_csrf_token(secret)
            response.set_cookie(
                key=CSRF_COOKIE_NAME,
                value=csrf,
                max_age=SESSION_TTL_SECONDS,
                httponly=False,
                secure=_cookie_secure(),
                samesite="strict",
                path="/",
            )
            response.headers["X-CSRF-Token"] = csrf
    return response


@router.post("/forgot-password")
async def forgot_password(request: Request, db: AsyncSession = Depends(get_db)):
    """Always answers with the same message and status.

    This prevents the endpoint from being used to enumerate registered
    addresses. The token is delivered only by email and is never returned.
    """
    error = _config_error()
    if error:
        return error
    if not forgot_password_limiter.allow(_client_key(request)):
        return _no_store({"detail": "Too many reset requests. Try again later."}, 429)

    payload = await _json_body(request)
    email = payload.get("email") if payload else None
    forgot_password_limiter.hit(_client_key(request))
    if not isinstance(email, str) or len(email) > 320:
        return _no_store({"detail": _GENERIC_RESET_MESSAGE}, 202)

    user = await get_user_by_email(db, email)
    if user is not None and user.is_active:
        raw_token = await issue_password_reset_token(db, user)
        await run_in_threadpool(send_password_reset_email, user.email, raw_token)
    return _no_store({"detail": _GENERIC_RESET_MESSAGE}, 202)


@router.post("/reset-password")
async def reset_password(request: Request, db: AsyncSession = Depends(get_db)):
    error = _config_error()
    if error:
        return error
    if not reset_password_limiter.allow(_client_key(request)):
        return _no_store({"detail": "Too many reset attempts. Try again later."}, 429)

    payload = await _json_body(request)
    token = payload.get("token") if payload else None
    password = payload.get("new_password") if payload else None
    if not isinstance(token, str) or not isinstance(password, str):
        return _no_store({"detail": "A reset token and new password are required."}, 400)
    strength_error = validate_password_strength(password)
    if strength_error:
        return _no_store({"detail": strength_error}, 400)

    reset_password_limiter.hit(_client_key(request))
    try:
        await consume_password_reset_token(db, token, password)
    except AccountError as exc:
        return _no_store({"detail": exc.message}, exc.status_code)
    return _no_store(
        {"reset": True, "detail": "Password updated. Sign in with the new password."}
    )


@router.post("/change-password")
async def change_password_endpoint(request: Request, db: AsyncSession = Depends(get_db)):
    user = await resolve_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        return _no_store({"detail": "Authentication required."}, 401)

    payload = await _json_body(request)
    current = payload.get("current_password") if payload else None
    new = payload.get("new_password") if payload else None
    if not isinstance(current, str) or not isinstance(new, str):
        return _no_store({"detail": "Current and new passwords are required."}, 400)
    strength_error = validate_password_strength(new)
    if strength_error:
        return _no_store({"detail": strength_error}, 400)

    db_user = await get_user_by_id(db, user.id)
    if db_user is None or not db_user.is_active:
        return _no_store({"detail": "Authentication required."}, 401)
    try:
        await change_password(db, db_user, current, new, keep_session_token=request.cookies.get(SESSION_COOKIE_NAME))
    except AccountError as exc:
        return _no_store({"detail": exc.message}, exc.status_code)
    return _no_store({"changed": True, "detail": "Password updated."})


@router.get("/preferences")
async def get_preferences(request: Request, db: AsyncSession = Depends(get_db)):
    user = await resolve_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        return _no_store({"detail": "Authentication required."}, 401)
    db_user = await get_user_by_id(db, user.id)
    return _no_store({"preferences": db_user.preferences or {}})


@router.patch("/preferences")
async def patch_preferences(request: Request, db: AsyncSession = Depends(get_db)):
    user = await resolve_session(db, request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        return _no_store({"detail": "Authentication required."}, 401)
    payload = await _json_body(request)
    prefs = payload.get("preferences") if payload else None
    if not isinstance(prefs, dict):
        return _no_store({"detail": "preferences must be an object."}, 400)
    db_user = await get_user_by_id(db, user.id)
    await update_preferences(db, db_user, prefs)
    return _no_store({"preferences": db_user.preferences or {}})
