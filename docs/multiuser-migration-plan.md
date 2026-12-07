# Multi-user upgrade — implementation plan, migration design and risk assessment

Status: **code complete on the TEST branch, local tests passing, migration NOT applied
to any deployed database.** Applying `0011_multiuser_accounts` to the TEST database
and redeploying both require explicit approval (see "Rollout gates").

Branch: `freebuff/6339e8b53c2b6e4c98c93360`
Target: `https://trading-platform-test.onrender.com` only.
Production (`main`, `trading-backend`, `nse-ai-signal-db`) is out of scope and untouched.

---

## 1. What existed before

| Concern | Before |
|---|---|
| Identity | One shared password (`AUTH_PASSWORD_HASH`), one global session |
| Session | Stateless HMAC token: no user id, no server-side revocation |
| Portfolio | Exactly one row (`portfolio.id = 1`) |
| Positions | Global; every signed-in request saw every position |
| Watchlist | Global, `symbol` globally UNIQUE |
| Alerts | Global |
| Admin | No role, no user table; admin pages were placeholders |
| Frontend | Login asked for a password only; register/forgot pages said "unavailable" |

The old cookie proved "someone knows the shared password". It could not express
*who*, so every data endpoint was implicitly single-tenant.

## 2. Target architecture

```
users ─┬─< user_sessions            (revocable, hashed bearer tokens)
       ├─< password_reset_tokens   (single use, hashed, 30 min)
       ├──  portfolio              (one per account; legacy row stays user_id NULL)
       ├─<  positions              (user_id NOT NULL for new rows)
       ├─<  watchlist_items        (unique per (user_id, symbol))
       └─<  alerts
```

* `users.role`: `user` | `admin`. Admin is never granted by registration.
* Session cookie: 256-bit random token, `HttpOnly`, `SameSite=Strict`,
  `Secure` outside development, 8-hour expiry. The database stores only
  `sha256(token)`, so a DB read cannot be replayed.
* CSRF: double-submit token. `csrf_token` is a JS-readable, HMAC-signed cookie;
  every authenticated non-GET request must echo it in `X-CSRF-Token`, and the
  Origin header must equal the Host. SameSite=Strict is a third layer.
* Passwords: scrypt (N=2^14, r=8, p=1), 12–256 characters, hashed off the event
  loop. Login always performs one verification (dummy verifier for unknown
  emails) to avoid timing-based account enumeration.
* Rate limits (per client IP, in-memory, single-process): login 5/15 min,
  register 10/h, forgot-password 5/h, reset 10/h. Failed login does not reveal
  whether the email exists.

## 3. API surface added

| Method | Path | Access |
|---|---|---|
| POST | `/api/auth/register` | anonymous, Origin-checked, rate-limited |
| POST | `/api/auth/login` | anonymous, Origin-checked, rate-limited |
| POST | `/api/auth/logout` | revokes the session row |
| GET | `/api/auth/me` | authenticated; returns id/email/role only |
| POST | `/api/auth/forgot-password` | anonymous; always 202, never returns a token |
| POST | `/api/auth/reset-password` | anonymous; single-use token; revokes all sessions |
| GET | `/api/admin/users` | admin only |
| GET | `/api/admin/users/{id}` | admin only |
| PATCH | `/api/admin/users/{id}` | admin only; role / is_active |

Admin guard rails: no self-demotion or self-deactivation, and the last active
admin cannot be demoted or disabled. Password hashes, session tokens and reset
tokens are never serialized.

## 4. Schema migration `0011_multiuser_accounts`

Additive and non-destructive:

1. `CREATE TABLE users`, `user_sessions`, `password_reset_tokens` (+ indexes).
2. `ADD COLUMN user_id` (nullable) to `portfolio`, `positions`, `watchlist_items`,
   `alerts`.
3. `portfolio.user_id` gets a unique index (multiple NULLs allowed on PostgreSQL
   and SQLite, so the legacy row does not collide).
4. `watchlist_items` is **rebuilt** rather than altered: migration 0010 declared
   `symbol UNIQUE` at the column level, which creates an implicitly named
   constraint that differs per backend. The rebuild copies every row with
   `user_id = NULL`, preserves ids, resets the PostgreSQL sequence, and creates
   `UNIQUE (user_id, symbol)` plus the normal indexes.
5. PostgreSQL gets real `FOREIGN KEY ... ON DELETE CASCADE` constraints. SQLite
   (disposable test DB only) cannot ALTER-ADD a constraint, so it receives the
   same column without the FK; ownership is enforced in queries regardless.

Downgrade restores the 0010 shape. It fails loudly if two accounts currently
watch the same symbol instead of silently deleting one account's row.

## 5. Existing single-user data — preservation strategy

**No row is assigned to any account automatically.**

* Existing `portfolio` row `id=1`, all existing `positions`, `watchlist_items`
  and `alerts` keep `user_id = NULL`.
* Every query that serves user data filters on `user_id = current_user.id`;
  `NULL` never matches, so legacy rows are invisible to normal users.
* `GET /api/portfolio/` for a new account creates that account's own portfolio.
  It does not read or mutate the legacy row.
* Admin listing shows accounts only, never legacy rows.
* Assignment is one explicit operator command:

```bash
# dry run by default — prints counts only
python scripts/manage_users.py assign-legacy --email owner@example.com

# applies only with the literal confirmation token
python scripts/manage_users.py assign-legacy --email owner@example.com --confirm ASSIGN-LEGACY-DATA
```

It refuses if the target already owns a portfolio (no merging), and it assigns
**all** unassigned rows, so it must only be run after a reviewed decision about
who owns the pre-existing paper book.

## 6. Affected files

New:
`app/models/user.py`, `app/services/accounts.py`, `app/services/mailer.py`,
`app/api/deps.py`, `app/api/admin.py`, `app/schemas/admin.py`,
`alembic/versions/0011_multiuser_accounts.py`, `scripts/manage_users.py`,
`tests/multiuser_support.py`, `tests/test_multiuser.py`, this document.

Modified:
`app/core/auth.py` (rewritten), `app/api/auth.py` (rewritten), `app/api/router.py`,
`app/main.py` (session resolution + CSRF middleware, public paths),
`app/api/signals.py` (WebSocket session lookup), `app/config.py` (SMTP/APP_BASE_URL),
`app/models/{portfolio,position,watchlist,alert}.py`, `app/services/paper_trading.py`,
`app/api/{portfolio,watchlist,alerts,analytics}.py`,
`frontend/js/lib/{api,data}.js`, `frontend/js/{routes,shell}.js`,
`frontend/js/pages/public/auth.js`, `frontend/js/pages/app/modules.js`,
`alembic/env.py`, `tests/conftest.py`, `tests/test_auth.py`, and the
fixtures/seed data in `tests/test_stage_a.py`, `test_stage_b.py`,
`test_stage_c_api.py`, `test_dashboard_api.py`, `test_end_to_end_audit.py`,
`test_new_endpoints.py`, `test_new_phase_api.py`.

## 7. Security risks and mitigations

| Risk | Mitigation | Residual risk |
|---|---|---|
| IDOR on positions/alerts/watchlist | every query filtered by `user_id`; foreign ids return 404 | none known; covered by tests |
| Session replay after theft | hashed server-side sessions, revocation on logout/reset/disable | token valid until revoked/expiry (8 h) |
| CSRF | signed double-submit header + Origin/Host check + SameSite=Strict | non-browser clients must send the header |
| Password brute force | scrypt + per-IP rate limits | in-memory limits are per process; multi-instance needs a shared store |
| Account enumeration | generic login error, timing-equalised verify, generic 202 on reset | registration does reveal an existing email (409) |
| Reset token leakage | 32-byte token, SHA-256 at rest, 30 min, single use, all sessions revoked | SMTP is optional; without it an operator must deliver the link |
| Privilege escalation | role checked server-side per request; self-change and last-admin guards | promotes are not audit-logged (no audit table yet) |
| Silent data takeover | `user_id` never backfilled; assignment requires an explicit token | operator must choose the owner deliberately |
| Legacy orphan data | stays `NULL`, excluded from user views | needs an explicit decision/retention plan |
| Email delivery | stdlib SMTP, optional; tokens never logged | no bounce handling |

## 8. Tests

`tests/test_multiuser.py` (19 tests) covers: scrypt-only storage and per-account
portfolio creation; case-insensitive duplicate email; password/email validation;
server-side session revocation on logout; CSRF missing/wrong/valid; cross-origin
rejection; inactive account denial; password-reset single use, session revocation
and old-password failure; forgot-password non-enumeration; alert/watchlist
isolation and foreign-id 404s; portfolio/history/analytics scoping; cross-account
position close blocked; legacy rows invisible; admin authorization, self-change
guard, promote/demote/disable.

Existing authentication tests were rewritten for accounts, and every other suite
fixture now registers its own account. Service-level concurrency tests keep using
the legacy (`user_id = NULL`) portfolio to prove that path still works.

Commands and results are in the final report.

## 9. Rollout gates (approval required)

1. **Review this document and the migration file.** Nothing has been applied.
2. **Back up the TEST database** and confirm the current revision.
3. Run `alembic upgrade head` against the TEST database only.
4. Deploy the branch to the TEST service.
5. Smoke-test: `/health`, `/register`, `/login`, `/api/auth/me`, two-account
   isolation, logout revocation, `/api/admin/users` as admin and as non-admin.
6. Promote the first administrator explicitly:
   `python scripts/manage_users.py promote <email>` (the account must be
   registered first; there is no default admin password).
7. Decide, explicitly, whether the legacy paper book should be assigned to an
   account with `assign-legacy`. Do nothing if unsure — it stays preserved and
   invisible.
8. Set `APP_BASE_URL` and, if password-reset email is wanted, the `SMTP_*`
   variables in the TEST service. No secret value is committed.

Do not run these against production or `main`.
