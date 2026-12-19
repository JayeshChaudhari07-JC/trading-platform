## Phase 1 Status: COMPLETE

Alembic, historical price cache, the `as_of` refactor, and the backtest
engine foundation are all implemented and tested — see the implementation
summary provided alongside this repo for full details, test results, and
known limitations.

### Deployment fix included in this update

A production deploy previously crashed at startup with a confusing
`sqlite3.OperationalError: no such table: portfolio`. Root cause: **`render.yaml`
is only honored via Render's "New + → Blueprint → Apply" flow.** If a
service was created as a plain Web Service (connecting a repo directly, or
git-pushing to an already-existing service), Render ignores `render.yaml`
entirely and uses whatever Start Command / env vars are set directly in
that service's Dashboard — which may not include the `alembic upgrade head`
step or the correct `DATABASE_URL`.

**Fix:** `app/main.py` now verifies migrations are actually applied
*before* touching any table, and fails immediately with a clear, actionable
error message if not — instead of a confusing crash three steps later. If
you see a `STARTUP FAILED` message in your Render logs now, it will tell
you exactly what to check.

**To actually fix a live deployment in this state:** open your Render
service's **Settings → Start Command** and confirm it reads exactly:
```
sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"
```
If it doesn't, either update it manually there, or redeploy via
**New + → Blueprint → Apply** pointing at this repo so `render.yaml` takes
over management of that service going forward. Also verify **Environment
→ DATABASE_URL** matches your Postgres add-on's actual connection string.

### Live data and the external scan trigger

Live quotes and 15m candles come from Yahoo Finance (no API key needed; the
`/api/market/quote/<symbol>` response is tagged `source: live`). The scanner
runs every `SCAN_INTERVAL_MINUTES` during NSE market hours (Mon-Fri,
09:15-15:30 IST).

Render's free web instance sleeps after about 15 minutes without traffic, and
a sleeping instance cannot run its in-process scheduler. To wake it at market
open, set `SCAN_CRON_SECRET` on the service and have an external cron call:

```
POST https://<your-host>/api/cron/scan
X-Cron-Secret: <SCAN_CRON_SECRET>
```

Schedule it every 5 minutes on weekdays from 09:15 to 15:30 IST, with a
timeout of at least 60 seconds (the first call wakes the instance). The
dashboard's "Scan now" button (`POST /api/signals/scan-now`) still works for
signed-in users. When `SCAN_CRON_SECRET` is unset, `/api/cron/scan` returns
404. A successful call returns only a short summary (status, market session,
counts), never account data.

### Backtest API (new)

```
POST /api/backtest/cache/populate   { symbols, interval, rng }       — fetch & cache historical candles
POST /api/backtest/run              { symbols, start_date, end_date, interval, label }  — run a walk-forward backtest
GET  /api/backtest/runs             — list recent runs
GET  /api/backtest/runs/{id}        — full run detail including every simulated trade
```

The backtest engine reuses `evaluate_symbol()` directly (via the new
`as_of` parameter) — it contains no trading logic of its own, only
simulation mechanics. It reads exclusively from the price cache; populate
that first for whatever symbols/range you want to test.

**Known limitation carried over from `config.py`'s original honesty note:**
Yahoo's unofficial endpoint only provides a rolling ~60-day lookback, so
backtest date ranges are bounded by that regardless of what you request.

---

## ⚠️ Required one-time step before deploying THIS update

This update introduces Alembic for schema migrations, going forward — no
more manual `ALTER TABLE` scrambles. But your Render database already has
tables (created by the old `create_all` approach, including the `tier`
column you already added manually), and Alembic needs to be told that,
**once**, before it will manage anything else correctly.

**Do this BEFORE pushing/deploying this update:**

1. Open Render dashboard → your Postgres database → **Connect** → **PSQL Command**, and open that shell.
2. Confirm what's actually there first:
   ```sql
   \dt
   ```
   You should see `portfolio`, `signal_history`, `positions` — and critically, **no** `price_cache` table yet, and no `alembic_version` table.
3. Now, from your local machine (not the Render shell — Alembic needs your code checked out), pointed at your **production** `DATABASE_URL`:
   ```bash
   export DATABASE_URL="<your Render Postgres external connection string, with postgresql+asyncpg:// scheme>"
   alembic stamp 0001_baseline_schema
   ```
   **This is deliberately NOT `alembic stamp head`.** `head` would also mark the `price_cache` migration as already applied — which is false, since it doesn't exist in your database yet — and `alembic upgrade head` would then silently do nothing, leaving you without the new table. Stamping at `0001_baseline_schema` specifically tells Alembic "everything up to here already exists; anything after this still needs to run." I tested this exact sequence against a simulated copy of your current schema before writing this.
4. That's it for the one-time step. Deploy normally from here — `render.yaml`'s start command now runs `alembic upgrade head` automatically before every boot, so the `price_cache` table gets created on this deploy, and any future migration lands automatically on every deploy after.

If you skip step 3 and deploy anyway, `alembic upgrade head` will try to
`CREATE TABLE portfolio` (etc.) against a database where that table already
exists, and the deploy will fail loudly — which is at least a safe failure
(nothing gets corrupted, the old process just keeps running until you fix
it), but better to avoid it by doing the stamp first.

---

# NSE Intraday Signal Platform — Single-Service Edition

One FastAPI application. No separate frontend build or Vercel deployment —
the protected dashboard and API are served from one URL. Built for a
1-click Render web service deploy.

```
nse-platform/
├── app/
│   ├── main.py              FastAPI app — serves API + dashboard + startup watchlist health check
│   ├── config.py            Settings, 135-stock + 5-ETF watchlist
│   ├── templates/
│   │   └── index.html       The ENTIRE frontend — one file, inline CSS/JS
│   ├── models/               SignalHistory (+tier), Portfolio (single row), Position
│   ├── schemas/               Pydantic request/response models + diagnostics.py
│   ├── services/
│   │   ├── data_fetcher.py   Concurrent Yahoo Finance chart-query fetching (15m only)
│   │   ├── indicators.py     EMA/RSI/ATR/VWAP/rolling-high calculations
│   │   ├── signal_engine.py  The refined 6-rule engine + full diagnostics + tiering
│   │   ├── sector_map.py     Stock -> sector ETF mapping (Rule 6)
│   │   ├── scanner.py        Orchestrates one full concurrent scan across all symbols
│   │   └── paper_trading.py  Position sizing, open/close, P&L, candidate-signal persistence
│   ├── scheduler/jobs.py     APScheduler — runs scans during market hours
│   └── api/                  signals.py, prices.py, portfolio.py routes
├── scripts/
│   └── validate_watchlist.py Run locally to check every symbol resolves before deploying
├── requirements.txt
├── render.yaml               1-click Render deploy config (web + Postgres)
└── .env.example
```

## Multi-user accounts and access control

Every account has its own email, scrypt password verifier, portfolio, virtual
capital, positions, watchlist and alerts. Accounts are isolated server-side:
a foreign resource id answers 404, never another user's data.

- `AUTH_SESSION_SECRET` — required, at least 32 bytes. It signs CSRF tokens and
  makes the app fail closed when misconfigured. Generate locally with
  `python -c "import secrets; print(secrets.token_urlsafe(48))"` and store it as
  a deployment secret; never commit the value.
- `APP_BASE_URL` — optional public origin used to build password-reset links
  (e.g. `https://trading-platform-test.onrender.com`).
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`,
  `MAIL_FROM` — optional. Without SMTP, reset tokens are issued but not emailed;
  an operator can deliver a link with `scripts/manage_users.py reset-link`.

`AUTH_PASSWORD_HASH` is no longer used for sign-in. It is still accepted by the
settings model so an existing deployment's environment keeps loading.

Authentication properties:

- Passwords: scrypt (N=2^14), 12–256 characters, hashed off the event loop.
- Sessions: 256-bit random token in an HttpOnly, SameSite=Strict, Secure (outside
  development) cookie; the database stores only its SHA-256 digest, so logout,
  password reset and account disable revoke access immediately. 8-hour expiry.
- CSRF: signed double-submit `csrf_token` cookie plus `X-CSRF-Token` header on
  every authenticated write, together with the Origin/Host check.
- Rate limits: login 5/15 min, registration 10/h, password reset requests 5/h
  (per client IP, in-memory — use a shared store if you run several processes).
- Roles: `user` and `admin`. Registration always creates `user`; there is no
  default administrator and no default password. Promote an existing account
  with `python scripts/manage_users.py promote <email>`.

Admin endpoints are `/api/admin/users` (list/get) and `PATCH /api/admin/users/{id}`
(role, active). Admins cannot change their own access, and the last active admin
cannot be removed. Input validation is server-side; passwords, session tokens
and reset tokens are never returned by the API.

For local HTTP development set `ENVIRONMENT=development` so cookies are not
marked `Secure`. Deployed environments must use HTTPS.

### Upgrading an existing single-user database

Migration `0011_multiuser_accounts` creates the identity tables and adds a
**nullable** `user_id` to `portfolio`, `positions`, `watchlist_items` and
`alerts`. It does not assign existing rows to any account. Pre-existing rows
stay `user_id IS NULL`, are preserved, and are never served to a registered
user. Assigning them is an explicit operator action:

```bash
python scripts/manage_users.py list                      # accounts + legacy row counts
python scripts/manage_users.py assign-legacy --email owner@example.com   # dry run
python scripts/manage_users.py assign-legacy --email owner@example.com --confirm ASSIGN-LEGACY-DATA
```

Review `docs/multiuser-migration-plan.md` before applying the migration. Do not
run it against a deployed database without an approved backup and change window.

## The refined 6-Rule Engine

| # | Rule | What it checks |
|---|------|-----------------|
| 1 | Institutional VWAP Cross & Hold | Price crossed above VWAP recently AND has held above it for 2+ candles (not a single-tick poke) |
| 2 | Multi-period ATR Breakout | Close breaks above the prior 20-period high by ≥0.25x ATR — a volatility-adjusted breakout, not just any new high |
| 3 | Volume Spike | Current candle volume ≥ 1.5x the 10-period average (relative volume filter) |
| 4 | Nifty Trend Gatekeeper | Nifty 50 above its own 15m 20-EMA = market regime BULLISH; no signals otherwise |
| 5 | RSI Momentum Reversal | RSI14 dipped below 45 in the last 5 candles, then crossed back up through 50 |
| 6 | Sector/ETF Correlation Scan | The stock's mapped sector ETF (see `sector_map.py`) is also trending above its own 20-EMA — confirms the move isn't an isolated single-stock spike |

All 6 must pass for an **Institutional** signal. Verified with targeted unit
tests against both crafted pass and fail scenarios for each rule.

**Watchlist:** 135 liquid NSE F&O stocks across banking, IT, energy, metals,
autos, FMCG, pharma, cement/industrials, telecom/retail, and chemicals,
plus 5 liquid ETFs (NIFTYBEES, BANKBEES, GOLDBEES, JUNIORBEES, ITBEES).
Configurable in `config.py`. See the honesty note in that file's comments —
this list was curated from public F&O reference sources, not pulled live
from NSE's official quarterly circular, so run `scripts/validate_watchlist.py`
before each deploy to catch any symbol that's changed or been delisted.

**Signal window:** 09:15–15:15 IST. Since every rule runs on 15-minute
candles, the practical earliest usable scan is ~09:30 (the 09:15 candle is
still forming until then) — the 09:15 start doesn't cost anything, it's
just worth knowing it isn't quite "catching signals at the literal open."

## Scan Diagnostics — see exactly why a symbol did or didn't fire

Every scan now evaluates **every** watchlist symbol (not just qualifying
ones) and keeps a full per-rule breakdown: which of the 6 rules passed,
which failed, and the exact numbers involved (e.g. *"Volume ratio 1.31x is
below the 1.5x relative-volume bar"*). Available at `GET /api/signals/diagnostics`
and rendered as a filterable, expandable table on the dashboard below the
signal feed — sorted so near-misses surface first.

## Tiered Signal System

| Tier | Rules passed | Where it shows up |
|------|--------------|---------------------|
| **Institutional** | 6/6 | Main feed, solid card, auto-persisted to `signal_history`, broadcast live over WebSocket |
| **Developing** | 4-5/6 | Main feed, dashed amber card labeled "DEVELOPING 4/6" or "5/6" — lower-confidence, shown for visibility |
| **Weak** | <4/6 | Diagnostics table only, not shown as a feed card |
| **No Data** | — | Diagnostics table only — not enough candle history yet |

**Developing-tier cards are NOT auto-persisted or auto-traded.** They're
computed fresh every scan and only written to `signal_history` if you
explicitly click "Open Paper Position" on one — at that moment,
`POST /api/portfolio/positions/open-candidate` persists it (tagged
`tier: DEVELOPING`) and opens the position in the same step, so you still
get a full audit trail without treating every near-miss as a real signal.

## Deploy to Render (1-click via render.yaml)

1. Push this repo to GitHub.
2. In Render: **New +** → **Blueprint** → connect the repo. Render reads
   `render.yaml` automatically and provisions both the web service and a
   free Postgres database, wiring `DATABASE_URL` between them.
3. Click **Apply**. First deploy takes a few minutes.
4. Open the service URL — you're straight into the dashboard.

If this is an **update to an already-running deployment**, do the manual
DB step at the very top of this file first.

Render hands out `DATABASE_URL` as `postgres://...` — `config.py` already
normalizes that to the `postgresql+asyncpg://` scheme SQLAlchemy's async
engine needs, so no manual edit required there.

### Manual deploy (any host)

```bash
pip install -r requirements.txt
export DATABASE_URL="postgresql+asyncpg://user:pass@host:5432/dbname"
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Alembic — schema migrations from here on

Going forward, any schema change is a migration, not a manual `ALTER TABLE`.

```bash
# After changing a model in app/models/*.py:
alembic revision --autogenerate -m "describe the change"

# Review the generated file in alembic/versions/ before applying —
# autogenerate is good but not infallible, especially for renames.

# Apply it locally:
alembic upgrade head

# Applying to Render happens automatically on deploy (see render.yaml),
# but you can also run it manually against production if needed:
export DATABASE_URL="<production connection string>"
alembic upgrade head
```

Current head is `0011_multiuser_accounts` (multi-user identity and ownership).
`app/main.py` no longer runs `Base.metadata.create_all` — schema is
entirely Alembic's responsibility now. This matters if you're testing
locally against a brand new empty database: run `alembic upgrade head`
before starting the app, not after.

## Historical Price Cache (foundation for the backtest engine)

`app/services/price_cache.py` fetches and stores historical OHLCV candles,
upserting on `(symbol, interval, candle_timestamp)` so repeated calls over
overlapping ranges never duplicate rows — verified with an idempotency test
(populate the same range twice, confirm the row count doesn't change).

```python
from app.services.price_cache import populate_cache, get_cached_candles

# Fetch and store — safe to re-run, it upserts
summary = await populate_cache(settings.STOCK_WATCHLIST, interval="15m", rng="5d")
# {"symbols_fetched": 135, "candles_stored": 4200, "errors": [...]}

# Read back for the backtest engine
candles = await get_cached_candles("RELIANCE.NS", "15m", start=..., end=...)
```

This is the foundation the backtest engine (next step) will build on —
it reads from this cache instead of hitting Yahoo Finance on every
backtest iteration.

## Verify the watchlist before deploying

```bash
python scripts/validate_watchlist.py
```

Needs real network access (won't work in a sandboxed CI runner) — checks
all 140 symbols against Yahoo Finance and prints exactly which ones (if
any) fail to resolve, so you can fix `config.py` before deploying instead
of finding out from a quieter-than-expected scan. The app also runs this
same check automatically in the background on every startup and logs any
failures — check your Render logs after a deploy to see it.

## Run locally

```bash
# Postgres via Docker (or point DATABASE_URL at any Postgres instance)
docker run -d --name nse-pg -e POSTGRES_USER=nse_user -e POSTGRES_PASSWORD=changeme \
  -e POSTGRES_DB=nse_platform -p 5432:5432 postgres:16-alpine

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env    # DATABASE_URL already points at the Docker container above

uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000` — dashboard and API on the same origin, no
CORS config needed since there's no separate frontend server anymore.

Tables are created automatically on first startup (`Base.metadata.create_all`
in the lifespan handler) for a fresh database — but remember, this only
creates missing tables, it doesn't alter existing ones (see the migration
note at the top of this file).

## What's new in this update

- **Scan diagnostics** — full per-rule pass/fail breakdown for every symbol,
  every scan, not just qualifying ones (`GET /api/signals/diagnostics`)
- **Tiered signals** — Institutional (6/6) and Developing (4-5/6) cards,
  both shown in the main feed with distinct styling; Developing signals are
  lazily persisted only when you act on them
- **Signal window widened** to 09:15–15:15 IST (was 09:45–14:30)
- **Watchlist expanded** from 20 to 135 stocks (+5 ETFs unchanged), spanning
  9 sectors, with a validation script and startup health check to catch
  dead tickers before they silently reduce your scan coverage
- **Removed a real inefficiency**: the scanner was fetching unused 1-hour
  candle data for every symbol (leftover from an earlier rule version that
  no longer exists) — dropped it, roughly halving requests per scan at the
  new watchlist size

## What's different from the original two-service version

- **Single-password auth** — one protected dashboard session; there are no
  per-user accounts or per-user portfolios
- **No React/Vite** — the old `frontend/` project is gone; `templates/index.html`
  is the entire UI, vanilla JS, no build step
- **Single shared portfolio** — `Portfolio` is a single DB row (id=1),
  not scoped per-user; `Position` no longer has a `user_id`
- **New rule set** — VWAP cross-and-hold, ATR breakout, volume spike, Nifty
  gatekeeper, RSI momentum reversal, sector/ETF correlation (replaces the
  earlier support-proximity + green-candle-surge + news-sentiment version)
- **ETFs added** — the scanner now covers 5 liquid NSE ETFs alongside the
  stock watchlist, with `asset_type` (`STOCK`/`ETF`) tracked throughout
- **Default capital raised** to ₹5,00,000 (was ₹500)

## Known limitations to be aware of

- **Data source is still unofficial** Yahoo Finance chart-query parsing —
  fine for paper trading, not something to build real-money execution on
  without switching to a licensed broker API (Kite Connect / Upstox / Fyers).
  At 140 symbols, be mindful this is also more requests per scan against an
  unofficial endpoint than the original 25-symbol version — if you start
  seeing fetch errors in the startup health check or diagnostics, rate
  limiting is the likely cause; increasing `SCAN_INTERVAL_MINUTES` helps.
- **One shared portfolio remains.** The single-password gate is intended
  for personal use; it does not provide separate accounts or per-user
  histories for a multi-user deployment
- **Sector/ETF correlation (Rule 6)** uses a simplified map (banking stocks
  → BANKBEES, IT stocks → ITBEES, everything else → NIFTYBEES) rather than
  a full sector-relative-strength model — a reasonable approximation, not
  institutional-grade sector analytics
- **The watchlist is a curated static list, not a live NSE feed** — see the
  honesty note in `config.py`; re-run `scripts/validate_watchlist.py`
  periodically, especially after NSE's quarterly F&O eligibility review
- **Loosening thresholds vs. widening the watchlist**: the Developing tier
  and expanded watchlist both increase how often you'll see *something* in
  the feed, but neither one makes the underlying 6-rule filter itself less
  selective — that's intentional. Don't mistake "more cards visible" for
  "signals are easier to qualify"; the institutional bar hasn't moved.

## Final end-to-end audit status

- Test suite: **78 passed** (pytest, SQLite test database with Alembic migrations).
- Added `tests/test_end_to_end_audit.py` covering signal lifecycle, shadow trading lifecycle and persistence, market-data resolution states, portfolio valuation, analytics edge cases, and server-side close alias.
- Market data provider: Yahoo Finance via `app/services/data_fetcher.py` (no credentials required).
- `resolve_market_exit_price` ignores client-supplied exit prices; handles unavailable, stale, invalid, and missing prices.
- Close endpoints record execution price, timestamp, and price source; slippage metadata recorded when configured.
- Frontend JS syntax checks passed for all files under `frontend/js`.
- Responsive CSS updated for 390px-and-below viewports.
- PostgreSQL end-to-end migration testing: **verified** against a disposable PostgreSQL 18.7 instance (localhost:54399, database `trading_platform_test`). Alembic revision `0009_stage_b_position_guard` confirmed; all 11 tables present. Full suite: 143 passed. Concurrency test: 1 passed. SQLite suite: 142 passed, 1 skipped. No production database changes, migrations, deployments, or secret changes were performed locally.
- Render TEST service (`trading-platform-test.onrender.com`): auto-deployed from feature branch `freebuff/6339e8b53c2b6e4c98c93360` (commit `486c045`). `/health` and `/health/db` return 200; login UI loads; protected API returns 401 without auth; foreign-origin requests return 403.
- Neon TEST: revision `0009_stage_b_position_guard` confirmed compatible with deployed code (no writes performed).
- Deployed commit SHA verified via remote branch HEAD + byte-identical frontend asset (`/js/ui.js`).
- Commit/push performed only on feature branch `freebuff/6339e8b53c2b6e4c98c93360`; `main` untouched (`fd7eb8d`).
- Security audit: single-password scrypt auth, HMAC session tokens, origin/CSRF check, rate limiting, HttpOnly/Secure cookies (prod), parameterized SQLAlchemy queries, no unsanitized `innerHTML` with user data, foreign-origin mutation blocked.
- Mobile/responsive: responsive CSS for <=390px viewports; frontend JS syntax checks passed for all files under `frontend/js`.

## Next release verification status (2026-12-06)

Verified in this release pass:

- Migration chain: `0001` → `0010_add_watchlist_alerts` applied successfully on a
  disposable PostgreSQL 18.7 instance. All 13 expected tables present (12 app
  tables + `alembic_version`). Downgrade to base and re-upgrade to head both
  succeeded (rollback verified).
- SQLite full suite: **155 passed, 1 skipped**.
- Disposable PostgreSQL full suite: **156 passed**.
- PostgreSQL concurrency test: **1 passed**.
- Watchlist duplicate add returns HTTP 409; alerts CRUD and toggle verified.
- Frontend JavaScript syntax checks: all files under `frontend/js` pass `node --check`.
- `git diff --check`: clean.
- Security audit: single-password scrypt auth, HMAC session tokens, origin/CSRF
  check on writes, rate limiting on sign-in, parameterized SQLAlchemy queries,
  no unsanitized `innerHTML` with user data, protected `/api/*` routes require a
  valid session. No verified issues found; no destructive changes made.
- New frontend integration: Indicator Library now includes a live indicator
  snapshot section calling `/api/indicators/{symbol}` with source/freshness tags.

Partial / not implemented (unchanged, honestly labelled in the UI):

- Indicator Library's “needs tick data” indicators are not approximated from
  candles.
- Alert evaluation and delivery (email/push) are not implemented; alerts are
  stored and toggleable only.
- Backtest “New run” remains disabled (long-running POST, cache controls pending).
- Broker linking, wallet, withdrawals, cashback, referrals, partner, admin
  surfaces remain placeholders.
- Render TEST deployment verification: **PENDING** (no Render API/connector
  access from this environment). Do not treat as deployed-verified here.

## Database backup and restore

- SQLite (local/test): copy the database file identified by `DATABASE_URL` while the app is stopped, or use `.backup` via the `sqlite3` CLI.
- PostgreSQL (production): use `pg_dump -Fc "$DATABASE_URL" > jayu.dump` and restore with `pg_restore -d "$DATABASE_URL" jayu.dump`. Always take a backup immediately before running `alembic upgrade head`.
- Migrations are owned by Alembic; never run `create_all` or hand-edit production schema.

---

## Platform modules (release 0015)

The TEST branch now implements the eleven planned platform modules against real
database tables, services and tests. Full detail, API list, setup steps, security
notes, deployment checklist and rollback: **[docs/platform-modules.md](docs/platform-modules.md)**.

Summary:

- **Broker linking** — catalogue, admin registry, OAuth with single-use state and
  PKCE, Fernet-encrypted tokens, consent records, health checks and revocation.
  Linking is **BLOCKED** (503) until `BROKER_OAUTH_CLIENT_ID` and
  `BROKER_OAUTH_CLIENT_SECRET` are configured and the broker is enabled.
- **Cashback** — immutable paise ledger fed only by verified broker trades;
  admin approve/reject, wallet credit and reversal. Disabled by default.
- **Wallet** — double-entry journal, derived balances, idempotency keys,
  reversals. Deposits and custody remain blocked.
- **Referrals** — one code per account, signup-only attribution, self-referral
  and duplicate protection, qualification on first closed trade, admin release.
- **Withdrawals** — verified-bank and balance checks, funds hold, cancel,
  maker-checker settlement. Real payouts require a payout provider and are
  never simulated.
- **Partners** — application/approval with a commission rate, partner-scoped
  dashboard and commission ledger.
- **Notifications** — in-app alert evaluation with dedupe-keyed history,
  read/unread. Email/push report honestly as unconfigured.
- **Admin overview / user management / broker management** — real counters,
  module states, warnings, searchable pagination, audited privileged actions.
- **Audit & reconciliation** — append-only action log; statement import matched
  against real wallet references, with unmatched/duplicate exceptions.

New environment variables (placeholders in `.env.example`):
`BROKER_OAUTH_CLIENT_ID`, `BROKER_OAUTH_CLIENT_SECRET`,
`BROKER_OAUTH_REDIRECT_URI`, `PAYOUT_PROVIDER`, `PAYOUT_API_KEY`,
`PUSH_PROVIDER`, `PUSH_API_KEY`.

Migration head: `0015_platform_modules` (additive; 18 new tables; no changes to
existing users, portfolios, positions or signals). `cryptography==42.0.8` was
added for encrypted credential storage.

Tests: `pytest` (SQLite) and the disposable PostgreSQL runner
(`.venv/bin/python audit/pg_release_check.py`) both pass, including fresh
migrations and the new module suites.
