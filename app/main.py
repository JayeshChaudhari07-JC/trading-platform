"""NSE intraday signal platform — single-service deployment."""
from contextlib import asynccontextmanager
from pathlib import Path
import asyncio
import hmac
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from urllib.parse import quote

from app.config import settings
from app.db.session import AsyncSessionLocal
from app.api.router import api_router
from app.core.auth import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    AuthConfigurationError,
    is_same_origin,
    is_valid_csrf_token,
    validate_auth_configuration,
)
from app.services.accounts import resolve_session
from app.scheduler.jobs import start_scheduler, stop_scheduler

# Model imports kept here so they're available to the rest of the app at
# import time (Alembic's env.py imports them separately for its own use).
from app.models import signal, portfolio, position, price_cache, backtest, shadow_ledger  # noqa: F401
from app.models import scan_snapshot, scan_attempt_status, scan_coordinator  # noqa: F401
from app.models import watchlist, alert, user  # noqa: F401
from app.models import modules  # noqa: F401

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# ---- Stage 2: static SPA assets + public allowlist ----
FRONTEND_DIR = BASE_DIR.parent / "frontend"
FRONTEND_INDEX = FRONTEND_DIR / "index.html"
if not FRONTEND_INDEX.is_file():
    raise RuntimeError(
        "frontend/index.html is missing — Stage 2 requires the frontend/ "
        "directory to be present in the deployment."
    )

# Public (anonymous) GET/HEAD routes only. POST/PUT/PATCH/DELETE to these
# paths still require authentication (see _is_public_path).
PUBLIC_GET_PATHS = frozenset({
    "/", "/features", "/trading-indicators", "/ai-signals", "/strategies",
    "/market-scanner", "/pricing", "/brokers", "/about", "/contact", "/faq",
    "/terms", "/privacy", "/risk-disclosure",
    "/login", "/register", "/forgot-password", "/reset-password",
})
PUBLIC_PREFIXES = ("/styles/", "/js/")

# Unauthenticated POST endpoints. Every one of these is Origin-checked, and
# each applies its own rate limit and validation.
PUBLIC_POST_PATHS = frozenset({
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/logout",
    "/api/auth/forgot-password",
    "/api/auth/reset-password",
})

# Paths that are never the SPA shell.
RESERVED_EXACT = {"/docs", "/redoc", "/openapi.json"}


def _is_public_path(path: str, method: str) -> bool:
    if method not in ("GET", "HEAD"):
        return False
    if path in PUBLIC_GET_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES)


def _is_reserved(path: str) -> bool:
    return path == "/api" or path.startswith("/api/") or path in RESERVED_EXACT


logger = logging.getLogger("nse_platform.startup")


async def _check_watchlist_health():
    """
    Fire-and-forget startup check: fetches every configured symbol once and
    logs (doesn't crash the app) any that fail — the fastest way to notice
    a stale ticker after NSE's quarterly F&O review, without needing to run
    scripts/validate_watchlist.py manually after every deploy.
    """
    from app.services.data_fetcher import fetch_all

    try:
        results = await fetch_all(settings.full_watchlist, interval="15m", rng="1d")
        dead = [r["symbol"] for r in results if r["error"] is not None]
        if dead:
            logger.warning(
                "Watchlist health check: %d of %d symbols failed to fetch on startup: %s. "
                "These will silently be skipped in scans until fixed in app/config.py.",
                len(dead), len(results), ", ".join(dead),
            )
        else:
            logger.info("Watchlist health check: all %d symbols resolved correctly.", len(results))
    except Exception as exc:
        logger.warning("Watchlist health check failed to run: %s", exc)


async def _verify_migrations_applied(session):
    """
    Fails fast and LOUDLY if migrations haven't actually been applied,
    instead of letting the first real query crash with a confusing
    "no such table" error that gives no clue about the actual cause. This does
    not bypass anything — the app still refuses to start under the same
    underlying condition — it just makes that condition immediately
    diagnosable instead of a mystery.

    Root causes this catches: DATABASE_URL pointing at an empty/wrong
    database, or `alembic upgrade head` never having run before this
    process started (on Render, this happens if the service was deployed
    as a plain Web Service rather than via the Blueprint flow — render.yaml
    is ONLY read through 'New + -> Blueprint -> Apply', not a normal git-push
    deploy to an already-existing service).
    """
    from sqlalchemy import text
    from alembic.config import Config as AlembicConfig
    from alembic.script import ScriptDirectory

    repo_root = BASE_DIR.parent
    alembic_cfg = AlembicConfig(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "alembic"))
    expected_head = ScriptDirectory.from_config(alembic_cfg).get_current_head()

    try:
        result = await session.execute(text("SELECT version_num FROM alembic_version"))
        row = result.first()
    except Exception as exc:
        raise RuntimeError(
            "STARTUP FAILED: the 'alembic_version' table doesn't exist, which means "
            "database migrations have never been applied to this DATABASE_URL. This "
            "app no longer auto-creates tables — Alembic owns schema management — so "
            "`alembic upgrade head` must run against this database before the app starts.\n\n"
            "On Render specifically: render.yaml's startCommand runs this automatically, "
            "but render.yaml is ONLY applied if this service was deployed via "
            "'New + -> Blueprint -> Apply'. A plain Web Service (created by connecting a "
            "repo directly, or git-pushing to an already-existing service) ignores "
            "render.yaml entirely and uses whatever Start Command is set in that service's "
            "Dashboard -> Settings instead. Check that field reads exactly:\n"
            '  sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"\n\n'
            f"Original database error: {exc}"
        ) from exc

    if row is None:
        raise RuntimeError(
            "STARTUP FAILED: 'alembic_version' table exists but is empty — migrations "
            "partially applied or interrupted mid-run. Run `alembic upgrade head` manually "
            "against DATABASE_URL to resolve, then redeploy."
        )

    current = row[0]
    if current != expected_head:
        raise RuntimeError(
            f"STARTUP FAILED: database is at migration '{current}' but this code expects "
            f"'{expected_head}'. Run `alembic upgrade head` against DATABASE_URL before "
            "starting this app."
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        validate_auth_configuration(settings.AUTH_SESSION_SECRET)
    except AuthConfigurationError as exc:
        raise RuntimeError(str(exc)) from None

    # Schema management is Alembic's job, not this app's — migrations run via
    # `alembic upgrade head` before this process starts (see render.yaml's
    # startCommand and the README migration guide). create_all here would risk
    # silently creating a table Alembic doesn't know about.
    #
    # No portfolio row is created here: pre-multi-user deployments keep their
    # legacy row untouched, and every new account gets its own portfolio at
    # registration. Creating a global row on startup would make a brand-new
    # database look like it had legacy data.
    async with AsyncSessionLocal() as session:
        await _verify_migrations_applied(session)

    try:
        from app.services.scanner import hydrate_scan_caches
        await hydrate_scan_caches()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Scan cache hydration failed: %s", exc)

    start_scheduler()
    asyncio.create_task(_check_watchlist_health())  # runs in background, doesn't block startup
    yield
    stop_scheduler()


app = FastAPI(
    title="NSE Intraday Signal Platform",
    description="Single-service deployment: 6-rule institutional engine + embedded dashboard.",
    version="2.1.0",
    lifespan=lifespan,
)

app.include_router(api_router)

# Stage 2: serve the reviewed SPA assets from sub-prefixes only. Never mount
# at "/" — that would shadow /api, /docs and /openapi.json.
app.mount("/styles", StaticFiles(directory=str(FRONTEND_DIR / "styles")), name="styles")
app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")


@app.middleware("http")
async def require_authenticated_session(request: Request, call_next):
    path = request.url.path

    # Broker trade webhooks are authenticated by HMAC signature and timestamp,
    # not by a browser session or CSRF origin. They arrive from providers with
    # no Origin header, so they must bypass both checks here.
    if path.startswith("/api/brokers/webhook/"):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    # External cron scanner trigger: authenticated by the shared secret header
    # inside the route, not by a browser session or an Origin header. Arrives
    # with no Origin, so it bypasses the CSRF origin check as well.
    if path == "/api/cron/scan":
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    # 1. CSRF: every state-changing request must come from this exact origin.
    if request.method not in ("GET", "HEAD", "OPTIONS") and not is_same_origin(
        request.headers.get("origin"),
        request.headers.get("host"),
    ):
        return JSONResponse(
            status_code=403,
            content={"detail": "Request origin is not allowed."},
            headers={"Cache-Control": "no-store"},
        )

    # 2. Anonymous surface: health, auth endpoints, marketing pages + assets.
    if path in ("/health", "/health/db") or path in PUBLIC_POST_PATHS or _is_public_path(
        path, request.method
    ):
        response = await call_next(request)
        if path != "/health":
            response.headers["Cache-Control"] = "no-store"
        return response

    # 3. Fail closed when the deployment is missing its signing secret.
    try:
        validate_auth_configuration(settings.AUTH_SESSION_SECRET)
    except AuthConfigurationError:
        return JSONResponse(
            status_code=503,
            content={"detail": "Authentication is unavailable."},
            headers={"Cache-Control": "no-store"},
        )

    # 4. Resolve the DB-backed session. Revoked/expired sessions fail here, so
    # logout and password reset invalidate access immediately.
    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    async with AsyncSessionLocal() as session:
        auth_user = await resolve_session(session, raw_token)
    if auth_user is None:
        if request.method in ("GET", "HEAD") and (
            path == "/app" or path.startswith("/app/")
        ):
            return RedirectResponse(
                f"/login?next={quote(path)}",
                status_code=303,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required."},
            headers={"Cache-Control": "no-store"},
        )
    request.state.user = auth_user

    # 5. CSRF double-submit: header must match the signed, JS-readable cookie.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        header_value = request.headers.get(CSRF_HEADER_NAME)
        cookie_value = request.cookies.get(CSRF_COOKIE_NAME)
        assert settings.AUTH_SESSION_SECRET is not None
        if (
            not header_value
            or not cookie_value
            or not hmac.compare_digest(header_value, cookie_value)
            or not is_valid_csrf_token(cookie_value, settings.AUTH_SESSION_SECRET)
        ):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF validation failed."},
                headers={"Cache-Control": "no-store"},
            )

    response = await call_next(request)
    if path != "/health":
        response.headers["Cache-Control"] = "no-store"
    return response


# The SPA loads only same-origin scripts, styles, fonts and API calls, so a
# strict 'self' policy works without 'unsafe-inline' or 'unsafe-eval'. data: is
# allowed for images because the favicon and CSS icons are inline data URIs.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    # Browsers ignore HSTS on plain HTTP, so this is safe for local dev and
    # takes effect only once the site is served over HTTPS.
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}

# Registered after require_authenticated_session, so Starlette runs it as the
# outermost middleware and every response (including 401/403/404/static) gets
# the headers.
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@app.get("/login", response_class=HTMLResponse)
async def login_page():
    """Serves the SPA shell (sign-in view is client-side)."""
    return FileResponse(FRONTEND_INDEX, headers={"Cache-Control": "no-store"})


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    """Serves the SPA shell (public marketing site)."""
    return FileResponse(FRONTEND_INDEX, headers={"Cache-Control": "no-store"})


@app.get("/health")
async def health_check():
    return {"status": "ok"}


@app.get("/health/db")
async def health_db_check():
    """Read-only database connectivity check (no schema details exposed)."""
    try:
        from sqlalchemy import text
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:  # noqa: BLE001
        return JSONResponse(
            status_code=503,
            content={"status": "error"},
            headers={"Cache-Control": "no-store"},
        )


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_shell(full_path: str):
    """SPA deep-link support: serve the shell for known routes, 404 otherwise."""
    path = "/" + full_path
    if _is_reserved(path):
        raise HTTPException(status_code=404, detail="Not Found")
    if path in PUBLIC_GET_PATHS or path == "/app" or path.startswith("/app/"):
        return FileResponse(FRONTEND_INDEX, headers={"Cache-Control": "no-store"})
    raise HTTPException(status_code=404, detail="Not Found")
