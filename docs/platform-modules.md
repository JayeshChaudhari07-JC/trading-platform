# Platform modules (migration 0015)

This document covers the broker, cashback, wallet, referral, partner, withdrawal,
notification, admin, audit and reconciliation modules added on top of the existing
paper-trading platform. It states exactly what runs today and what stays blocked
until an external dependency is configured.

**Nothing here touches the paper-trading portfolio.** `portfolio` and `positions`
remain virtual capital. The wallet is a separate integer-paise ledger.

---

## 1. Module status

| Module | State in this build | What is actually working | What is blocked, and why |
|---|---|---|---|
| A. Broker linking | Architecture complete, linking gated | Catalogue, admin registry, OAuth start/callback with single-use state + PKCE, encrypted token storage, consent record, health, revoke, audit | `POST /link/start` returns **503** until `BROKER_OAUTH_CLIENT_ID` / `BROKER_OAUTH_CLIENT_SECRET` exist and an admin marks the broker configured. No broker partner agreement ships with this repo. |
| B. Cashback | Ledger complete, accrual disabled by default | Immutable entries, idempotent accrual from verified `broker_trades`, admin approve/reject, wallet credit, reversal, per-user history, admin report | No verified trade feed exists without a broker integration, so the module is `enabled: false` and accrues nothing. Paper trades never create cashback. |
| C. Wallet | Ledger active, real-money operations blocked | Double-entry journal in integer paise, balances derived from entries, idempotency keys, reversals, user history, admin totals | Deposits, custody and transfers are off (`wallet.enabled`, `deposits_enabled`, `transfers_enabled` = false). They need a licensed entity and a payment provider. |
| D. Referrals | Active | One code per account, attribution at signup only, self-referral and duplicate blocking, qualification on first closed paper trade, admin release/reject/reverse, wallet credit | Rewards are wallet credits, not bank payouts. Reward amounts are operator-configured. |
| E. Withdrawals | Workflow complete, disabled by default | Request, eligibility, verified-bank check, balance check, funds hold, cancel, admin approve/reject, maker-checker settlement, provider reference, history | Real payouts need `withdrawals.enabled` + `payouts_enabled` + `PAYOUT_PROVIDER` + `PAYOUT_API_KEY`. Until then approved requests cannot be marked paid. |
| F. Partner dashboard | Active when enabled by operator | Application, admin approval with commission rate, referral-scoped dashboard, commission ledger, approve/reject/reverse, wallet credit | Programme disabled by default (`partners.enabled`). Partner sees only its own rows. |
| G. Notifications & alerts | Active (in-app) | Alert CRUD, evaluation, dedupe-keyed notification history, read/unread, mark-all-read, channel status | Email needs SMTP; push needs `PUSH_PROVIDER`/`PUSH_API_KEY`. The API reports both honestly rather than claiming delivery. |
| H. Admin overview | Active | Real account/position/broker/cashback/referral/partner/wallet/withdrawal/audit/reconciliation counters, data-feed and scan status, module states, warnings, recent actions | — |
| I. User management | Active | Search, pagination, role change, enable/disable, last-admin protection, self-change protection, audit, server-side authorization | — |
| J. Broker management | Active | Registry, enable/disable, maintenance, local configuration flags, link counts, availability reason | Cannot create a real broker connection; only removes the local gate. |
| K. Financial audit & reconciliation | Foundation active | Append-only audit log, statement import, matching against real wallet references, matched/unmatched/duplicate statuses, batch close only when fully matched | No external statement ships with the repo. Importing one is required; the screen never invents entries. |

---

## 2. Data model (migration `0015_platform_modules`)

Additive only — no existing table is altered.

| Table | Purpose | Key protections |
|---|---|---|
| `brokers` | Integration registry | unique `code` |
| `broker_accounts` | Per-user link + consent | unique `(user_id, broker_id)`; ciphertext only |
| `broker_link_states` | OAuth state + PKCE verifier | unique `state`, expiry, single use |
| `broker_trades` | External trade attribution | unique `(broker_account_id, external_trade_id)` |
| `cashback_entries` | Cashback ledger | unique `source_ref`; non-negative amount/rate |
| `wallet_transactions` | Journal header | unique `idempotency_key` |
| `wallet_entries` | Debit/credit lines | `amount_paise > 0`; append-only |
| `referral_codes` | One code per user | unique `user_id`, unique `code` |
| `referrals` | Attribution | unique `referred_user_id` |
| `partners` | Partner profile | unique `user_id` |
| `partner_commissions` | Commission ledger | unique `source_ref` |
| `bank_accounts` | Beneficiary (last 4 only) | manual verification |
| `withdrawal_requests` | Payout workflow | unique `idempotency_key`; positive amount |
| `notifications` | In-app history | unique `(user_id, dedupe_key)` |
| `audit_logs` | Append-only action log | no update/delete API |
| `module_configs` | Operator rules | unique `key` |
| `reconciliation_batches` / `reconciliation_items` | Statement matching | real references only |

Money columns are `Integer` paise. No float is used for financial values.

---

## 3. API surface

### User

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/brokers/catalog` | Catalogue with honest `linkable`/`blocked_reason` |
| GET | `/api/brokers/links` | My links (never tokens) |
| POST | `/api/brokers/link/start` | Begin OAuth (state + PKCE) |
| POST | `/api/brokers/link/api-key` | Store API-key credentials encrypted (stays `pending_verification`) |
| GET | `/api/brokers/link/callback` | OAuth redirect; validates state, exchanges code server-side |
| DELETE | `/api/brokers/{id}/link` | Revoke and wipe ciphertext |
| POST | `/api/brokers/{id}/health` | Local token/credential status |
| GET | `/api/brokers/trades` | Attributed trades |
| GET | `/api/cashback` | My cashback + summary |
| GET | `/api/wallet` | Balance, transactions, ledger lines |
| GET/POST | `/api/withdrawals` | List / request (funds hold) |
| POST | `/api/withdrawals/{id}/cancel` | Cancel a pending request |
| GET/POST | `/api/bank-accounts` | List / add (last 4 digits only) |
| GET | `/api/referrals` | My code, referrals, summary |
| GET | `/api/partner`, POST `/api/partner/apply` | Dashboard / application |
| GET | `/api/notifications` | History + unread + channels |
| GET | `/api/notifications/unread-count` | Badge count |
| POST | `/api/notifications/{id}/read`, `/api/notifications/read-all` | Read state |

### Admin (server-side `role == "admin"`)

`GET /api/admin/overview`, `GET/PATCH /api/admin/brokers[/{id}]`,
`GET /api/admin/cashback` + `POST /{id}/review|credit`,
`GET /api/admin/withdrawals` + `POST /{id}/decide|paid`,
`GET /api/admin/bank-accounts` + `POST /{id}/verify`,
`GET /api/admin/referrals` + `POST /{id}/review`,
`GET /api/admin/partners` + `POST /{id}/review`,
`GET /api/admin/partner-commissions` + `POST /{id}/review`,
`GET /api/admin/audit`, `GET/PATCH /api/admin/config`,
`GET/POST /api/admin/reconciliation`, `GET /{id}`, `POST /{id}/close`.

All writes pass through the global Origin check and CSRF double-submit.

---

## 4. Broker integration setup

1. Create an app in the broker's developer console. Obtain client id/secret.
2. Set the redirect URI to `https://<your-test-host>/api/brokers/link/callback`.
3. In Render → Environment, set:
   - `BROKER_OAUTH_CLIENT_ID`
   - `BROKER_OAUTH_CLIENT_SECRET`
   - `BROKER_OAUTH_REDIRECT_URI` (optional if `APP_BASE_URL` is correct)
4. Open **Admin → Broker management**, enable the broker and set its OAuth flag.
5. `/api/brokers/catalog` should now report `linkable: true` for that broker.

Notes:

- Tokens are encrypted with a key derived from `AUTH_SESSION_SECRET`. Rotating
  that secret invalidates stored broker credentials; users must relink.
- API-key brokers store encrypted credentials but remain `pending_verification`
  until a broker-specific verification client exists. They are never shown as
  connected.
- The platform does **not** place orders.

## 5. Payout provider setup (only when legally cleared)

1. Complete the entity/licensing and KYC prerequisites outside this repository.
2. Set `PAYOUT_PROVIDER` and `PAYOUT_API_KEY` in Render.
3. In Admin → Overview, enable **Withdrawal requests** and **Payout settlement**.
4. Verify a user's bank account manually in Admin → Audit & reconciliation → Withdrawals.
5. A payout needs two administrators: the approver cannot settle the request.

Without step 2 the API returns 503 and records nothing as paid.

---

## 6. Security controls

- Every route is authorized from the server-side session; no client role input.
- User resources are scoped by `user_id`; foreign ids return 404.
- CSRF double-submit + Origin check on all mutations, including admin actions.
- Broker credentials encrypted at rest (Fernet, key derived from `AUTH_SESSION_SECRET`),
  never serialized, never logged.
- Bank accounts store only the last four digits.
- OAuth state is random, user-bound, single-use and expires in 10 minutes.
- Journal transactions must balance; idempotency keys prevent double posting.
- Withdrawal holds prevent double-spend of the same balance.
- Audit rows are written in the same transaction as the action they describe.
- Reconciliation matches only existing wallet references; unmatched rows remain visible.

---

## 7. Operator configuration

Stored in `module_configs`, editable at **Admin → Overview → Module configuration**
or `PATCH /api/admin/config`:

```json
{
  "cashback":    {"enabled": false, "rate_bps": 1000, "min_brokerage_paise": 100},
  "referrals":   {"enabled": true,  "reward_paise": 10000, "require_first_trade": true},
  "wallet":      {"enabled": false, "deposits_enabled": false, "transfers_enabled": false},
  "withdrawals": {"enabled": false, "min_paise": 10000, "max_paise": 1000000,
                  "fee_paise": 0, "payouts_enabled": false},
  "partners":    {"enabled": false, "default_commission_bps": 2000}
}
```

`*_bps` = basis points (1000 = 10%). Amounts are paise.

---

## 8. TEST deployment checklist

1. Render service must use the existing TEST database (`DATABASE_URL` pointing at
   `trading_platform_test`). Do not point it at production.
2. Start command must remain:
   `sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"`
3. Deploy branch `freebuff/6339e8b53c2b6e4c98c93360`.
4. Startup runs `alembic upgrade head`, applying `0015_platform_modules`
   (additive: 18 new tables, no data changes).
5. Smoke check:
   - `GET /health` → `{"status":"ok"}`
   - `GET /health/db` → `{"status":"ok"}`
   - register/sign in
   - `/app/broker-linking` shows the catalogue with "blocked" reasons
   - `/app/wallet` balance ₹0.00, module blocked notice
   - `/app/referrals` returns a code
   - `/app/notifications` shows in-app active
   - admin account opens `/app/admin` with real zero counters
6. Confirm `audit` and `backups` folders were not deployed (they are gitignored).

## 9. Rollback

- Application rollback: deploy the previous commit. The app refuses to start if
  the database revision is ahead of the code (`STARTUP FAILED`), which is the
  intended safe failure.
- Schema rollback (only if the new tables must be removed):
  `alembic downgrade 0014_user_preferences` — drops the 18 additive tables.
  This destroys module data. It does not touch users, portfolios or positions.
- Secret rollback: removing broker/payout env vars immediately returns the
  modules to their blocked state; no code change required.

## 10. Known limitations

- No broker partner agreement or OAuth client is bundled; linking is blocked
  until an operator supplies one.
- No payout provider is integrated; settlement is gated.
- No bank-verification provider; verification is manual by an administrator.
- No email/push provider; notifications are in-app only.
- No order placement or custody of funds, by design.
- The 11-page PDF referenced in the request was not present in the workspace or
  chat; implementation follows the enumerated requirements, which cover the same
  eleven modules.
