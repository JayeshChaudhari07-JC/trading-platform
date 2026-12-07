/* Account pages, future platform modules and admin scaffolding.
 * Every future module states plainly that it is not implemented and what it needs. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, kv, table, emptyState, statusBadge, pageHead, dataTag } from "../../ui.js";
import { SESSION } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { dateTime } from "../../lib/format.js";

const statusMap = {
  planned: ["Planned", "info"],
  blocked: ["Blocked", "warn"],
  design: ["In design", ""],
};

function modulePage({ title, kicker, summary, status = "planned", requires = [], contract = [], steps = [], warning = null, stats = [] }) {
  const [label, variant] = statusMap[status] || statusMap.planned;
  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title,
      description: summary,
      actions: [badge(label, variant), el("a", { class: "btn btn--sm", href: "/app" }, icon("grid"), "Overview")],
    }),
    el("div", { class: "module-hero" },
      el("div", { class: "row", style: { gap: "12px", alignItems: "flex-start" } },
        el("div", { class: "feature__icon", style: { flex: "none" } }, icon("layers")),
        el("div", {},
          el("div", { class: "kicker" }, kicker || "Platform module"),
          el("h1", { style: { fontSize: "var(--fs-24)" } }, `${title} is not implemented yet`),
          el("p", { style: { marginTop: "8px" } }, "This page exists so the navigation, information architecture and data contract are defined before code is written. It does not process money, link accounts, or store anything."),
        ),
      ),
      el("div", { class: "module-meta" },
        badge("No database writes", ""), badge("No third-party calls", ""), badge("No real money", "warn"),
      ),
    ),
    warning ? notice(el("span", {}, warning), "warn") : null,
    stats.length ? el("div", { class: "stat-grid" }, ...stats.map((s) => el("div", { class: "stat" },
      el("div", { class: "stat__label" }, s.label),
      el("div", { class: "stat__value stat__value--sm" }, s.value),
      el("div", { class: "stat__meta" }, s.meta || "Not available"),
    ))) : null,
    el("div", { class: "dash-grid" },
      el("div", { class: "dash-col" },
        card({
          title: "What it will require",
          subtitle: "Backend and compliance prerequisites, in dependency order",
          body: steps.length
            ? el("div", { class: "module-steps" }, ...steps.map((s, i) => el("div", { class: "module-step" },
                el("h4", {}, el("span", {}, String(i + 1)), s.title),
                el("p", {}, s.text),
              )))
            : emptyState({ title: "Not scoped yet", text: "This module has no approved plan.", iconName: "file" }),
        }),
        contract.length ? card({
          title: "Proposed API contract",
          subtitle: "Design only — none of these endpoints exist",
          body: table({
            compact: true,
            columns: [
              { label: "Endpoint", render: (r) => el("span", { class: "mono small" }, r[0]) },
              { label: "Purpose", render: (r) => el("span", { class: "small muted" }, r[1]) },
              { label: "Status", render: () => badge("Proposed", "info") },
            ],
            rows: contract,
          }),
        }) : null,
      ),
      el("div", { class: "dash-col" },
        card({
          title: "Data model impact",
          body: requires.length
            ? el("ul", { class: "stack", style: { gap: "9px" } }, ...requires.map((r) => el("li", { class: "row", style: { gap: "8px", alignItems: "flex-start" } },
                icon("alert", 14, ""), el("span", { class: "small muted" }, r))))
            : el("p", { class: "small muted" }, "No schema change has been designed."),
        }),
        notice(el("span", {}, el("b", {}, "Ordering note: "), "money-handling modules (wallet, withdrawals, cashback, payouts) must not be built before the production safety net, integer money migration and audit logging are in place. Building them first would encode float rounding into financial records."), "warn"),
      ),
    ),
  );
}

/* ==================== PROFILE ==================== */
export function ProfilePage() {
  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Profile", description: "What the platform actually knows about the current session.", actions: [badge("Single-user build", "warn")] }),
    el("div", { class: "dash-grid" },
      el("div", { class: "dash-col" },
        card({
          title: "Session",
          body: el("div", { class: "stack", style: { gap: "16px" } },
            el("div", { class: "row", style: { gap: "14px", alignItems: "center" } },
              el("span", { class: "avatar", style: { width: "46px", height: "46px", fontSize: "15px" } }, "JT"),
              el("div", {},
                el("div", { class: "strong" }, "Trading desk"),
                el("div", { class: "small dim" }, SESSION.authenticated ? "Authenticated session" : "Preview mode — not signed in"),
              ),
            ),
            el("div", { class: "divider" }),
            kv([
              ["Account type", "Shared deployment password"],
              ["User identifier", "None stored"],
              ["Email", "Not collected"],
              ["Portfolio scope", "Single row (id = 1)"],
              ["Session TTL", "8 hours"],
              ["Session storage", "Signed HttpOnly cookie"],
            ]),
            notice(el("span", {}, el("b", {}, "There is no user profile in the database. "), "The platform can confirm a session is valid, but cannot identify a person, change a display name, or attach a portfolio to an individual."), "warn"),
          ),
        }),
      ),
      el("div", { class: "dash-col" },
        card({
          title: "When accounts exist",
          body: el("div", { class: "stack", style: { gap: "10px" } },
            ...["Display name and avatar", "Verified email with change flow", "Per-user portfolio and history", "Two-factor authentication", "Session and device management", "Data export and account deletion"].map((t) =>
              el("div", { class: "row", style: { gap: "8px" } }, icon("minus", 14), el("span", { class: "small muted" }, t))),
          ),
        }),
        card({
          title: "Security posture",
          body: kv([
            ["Password storage", "scrypt verifier in secrets"],
            ["Origin checks", "On all write requests"],
            ["Rate limiting", "Per-IP on sign-in"],
            ["Cookie flags", "HttpOnly · Secure · SameSite=Strict"],
          ]),
        }),
      ),
    ),
  );
}

/* ==================== SETTINGS ==================== */
export function SettingsPage() {
  const toggleRow = (title, text, enabled, note) => el("div", { class: "row-between", style: { padding: "12px 0", borderBottom: "1px solid var(--line-soft)" } },
    el("div", {}, el("div", { class: "small strong" }, title), el("div", { class: "xs muted", style: { maxWidth: "50ch" } }, text)),
    el("span", { class: "badge" + (enabled ? " badge--success" : "") }, note || (enabled ? "Enabled" : "Disabled")),
  );

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Account settings", description: "Preferences are limited because preferences would need somewhere to be stored. None of these controls write anything." }),
    el("div", { class: "dash-grid" },
      el("div", { class: "dash-col" },
        card({
          title: "Interface",
          body: el("div", {},
            toggleRow("Theme", "JAYU ships a single dark trading theme; a light theme is not designed.", true, "Dark"),
            toggleRow("Reduced motion", "Respects the operating system's reduced-motion preference automatically.", true),
            toggleRow("Compact tables", "Density is fixed per view so columns stay readable on mobile.", false, "Fixed"),
            toggleRow("Currency", "All monetary values are INR; the backend has no currency field.", true, "INR"),
          ),
        }),
        card({
          title: "Notifications",
          body: el("div", {},
            toggleRow("Signal alerts", "Requires an email or push provider, neither of which is configured.", false),
            toggleRow("Exit alerts", "Same dependency as signal alerts.", false),
            toggleRow("Daily summary", "No scheduled mail job exists.", false),
          ),
        }),
      ),
      el("div", { class: "dash-col" },
        card({
          title: "Security",
          body: el("div", { class: "stack", style: { gap: "12px" } },
            el("p", { class: "small muted" }, "The password is an scrypt verifier stored as a deployment secret. Changing it is an operator action, not a self-service screen."),
            el("a", { class: "btn btn--sm", href: "/forgot-password" }, "How to change the password", icon("arrowRight")),
          ),
        }),
        card({
          title: "Danger zone",
          body: el("div", { class: "stack", style: { gap: "12px" } },
            el("p", { class: "small muted" }, "Resetting the paper portfolio would delete positions and history. That is a destructive, irreversible database operation and is deliberately not exposed in the interface."),
            el("div", { class: "row" },
              el("button", { class: "btn btn--sm btn--danger", disabled: true }, "Reset portfolio"),
              el("button", { class: "btn btn--sm", disabled: true }, "Export data"),
            ),
            el("div", { class: "xs dim" }, "Both actions require a backend endpoint and an explicit confirmation flow."),
          ),
        }),
      ),
    ),
  );
}

/* ==================== FUTURE MODULES ==================== */
export function BrokerLinkingPage() {
  return modulePage({
    title: "Broker account linking",
    kicker: "Broker integration",
    summary: "Connect a broker account to mirror holdings or place orders. Neither capability exists today.",
    steps: [
      { title: "Broker partnership", text: "A commercial agreement and API credentials per broker. Redirect URIs and scopes are broker-specific." },
      { title: "OAuth and token vault", text: "Encrypted per-user token storage, refresh handling and revocation. Tokens must never reach the browser." },
      { title: "Consent record", text: "A signed, timestamped consent per account, with the scope of data and execution authority clearly stated." },
      { title: "Order gateway", text: "Risk checks, idempotency keys, order state machine and reconciliation against broker positions." },
    ],
    requires: [
      "A users table, because a broker account must belong to an identified person.",
      "An encrypted credentials table with rotation and revocation.",
      "An order audit log written before any external call.",
      "A kill switch and per-account rate limits.",
    ],
    contract: [
      ["GET /api/brokers/catalog", "List supported brokers and their capabilities."],
      ["POST /api/brokers/link/start", "Begin OAuth for the current user."],
      ["GET /api/brokers/link/callback", "Exchange the code and store tokens server-side."],
      ["DELETE /api/brokers/{id}", "Revoke tokens and detach the account."],
    ],
    warning: el("span", {}, el("b", {}, "No broker connection is possible in this build. "), "There is no OAuth client, no token store and no order gateway. The broker directory elsewhere on this site is informational only."),
  });
}

export function CashbackPage() {
  return modulePage({
    title: "Cashback & incentives",
    kicker: "Revenue module",
    summary: "Brokerage cashback programmes require broker agreements, per-trade brokerage data and a payout ledger.",
    steps: [
      { title: "Broker agreement", text: "Define the revenue-share basis and what qualifies as an eligible trade." },
      { title: "Trade attribution", text: "Match eligible executions to a referred user without storing broker credentials." },
      { title: "Accrual ledger", text: "Append-only accrual entries in integer paise, each with a source reference." },
      { title: "Payout pipeline", text: "Batch approval, bank verification and statutory reporting." },
    ],
    requires: [
      "Identified users and a referral graph.",
      "Integer money columns — computing rebates in floats will not reconcile.",
      "Double-entry accounting with an immutable ledger.",
      "Tax treatment review for incentive payments.",
    ],
    warning: el("span", {}, el("b", {}, "Nothing is earned or paid here. "), "This module is a placeholder. No cashback amount on this platform is real, and no payout can be requested."),
  });
}

export function WalletPage() {
  return modulePage({
    title: "Wallet",
    kicker: "Money module",
    summary: "A wallet would hold client funds — a regulated activity, not a UI feature.",
    status: "blocked",
    steps: [
      { title: "Legal structure", text: "Determine whether balances constitute client funds, and which entity may hold them." },
      { title: "Payment provider", text: "A PCI-compliant provider for collections; card data must never touch this server." },
      { title: "Ledger", text: "Double-entry, integer minor units, reconciliation against the provider's settlement report." },
      { title: "Controls", text: "Segregation, daily reconciliation, dispute handling and audit export." },
    ],
    requires: [
      "A licensed entity and a compliance opinion before any code.",
      "KYC for any real balance.",
      "An immutable ledger and settlement reconciliation.",
      "Replacement of float money columns with integer minor units.",
    ],
    warning: el("span", {}, el("b", {}, "Blocked on purpose. "), "Holding funds without the correct legal structure would be unlawful regardless of code quality. The paper portfolio here is virtual and has no cash value."),
  });
}

export function WithdrawalsPage() {
  return modulePage({
    title: "Withdrawal requests",
    kicker: "Money module",
    summary: "Withdrawals depend on a funded wallet, bank verification and a payout ledger — none of which exist.",
    status: "blocked",
    steps: [
      { title: "Eligibility rules", text: "Define what balance is withdrawable and what stays locked for pending settlements." },
      { title: "Bank verification", text: "Verified beneficiary accounts with change cooling-off periods." },
      { title: "Approval workflow", text: "Maker-checker approval, daily limits and manual review for anomalies." },
      { title: "Payout & reconciliation", text: "Provider payout API, webhook handling, retry policy and ledger settlement." },
    ],
    requires: [
      "A wallet with real balances (currently blocked).",
      "KYC and bank account verification.",
      "An audit trail the operator cannot silently edit.",
    ],
    warning: el("span", {}, el("b", {}, "No withdrawal can be requested. "), "There is no balance to withdraw and no payout integration."),
  });
}

export function PartnerPage() {
  return modulePage({
    title: "Partner dashboard",
    kicker: "Distribution",
    summary: "A partner view would aggregate referred users, activity and commissions. It needs identity and attribution first.",
    steps: [
      { title: "Partner identity", text: "Separate partner accounts with their own authentication and scopes." },
      { title: "Attribution", text: "A referral code or link tied to a user at signup, stored immutably." },
      { title: "Commission rules", text: "Versioned rate cards so historical payouts never change retroactively." },
      { title: "Reporting", text: "Read-only aggregates over the ledger, with export and dispute handling." },
    ],
    requires: [
      "Users and referrals.",
      "A commission ledger in integer minor units.",
      "Access control that prevents one partner seeing another's downline.",
    ],
  });
}

export function ReferralsPage() {
  return modulePage({
    title: "Referral management",
    kicker: "Growth",
    summary: "Referral links, codes and attribution history. Not implemented, and not safe to fake.",
    steps: [
      { title: "Code issuance", text: "Deterministic, non-guessable codes issued per user, with expiry and limits." },
      { title: "Attribution record", text: "Capture at signup, before any identity ambiguity, and never reassign." },
      { title: "Abuse controls", text: "Detect self-referral, duplicate devices and incentivised fraud." },
      { title: "Reporting", text: "Show a user their own referrals without exposing anyone else's data." },
    ],
    requires: [
      "User accounts and a verified email flow.",
      "An immutable attribution table.",
      "A privacy review covering referred individuals.",
    ],
  });
}

export function NotificationsPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });

  const reload = async () => {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.alerts(), () => ({ alerts: [] }));
    const alerts = res.data?.alerts || res.data || [];
    const list = Array.isArray(alerts) ? alerts : [];
    if (res.source === "error") {
      body.replaceChildren(res.source === "auth" ? authState() : errorState(res.error));
      return;
    }
    if (!list.length) {
      body.replaceChildren(emptyState({ title: "No alerts", text: "Create an alert to track a symbol condition.", iconName: "bell" }));
      return;
    }
    const enabled = list.filter((a) => a.enabled !== false).length;
    statsRow.replaceChildren(
      stat({ label: "Alerts", value: String(list.length), meta: `${enabled} enabled`, source: res.source, accent: true }),
      stat({ label: "Enabled", value: String(enabled), meta: "toggleable", source: res.source }),
      stat({ label: "Disabled", value: String(list.length - enabled), meta: "paused", source: res.source }),
      stat({ label: "Delivery", value: "None", meta: "evaluation not built", source: res.source }),
    );
    body.replaceChildren(
      card({
        title: "Alerts",
        subtitle: "Stored server-side and toggleable. Automatic evaluation and delivery (email/push) are NOT implemented.",
        source: res.source,
        body: table({
          columns: [
            { label: "Symbol", render: (a) => el("span", { class: "sym" }, (a.symbol || "").replace(".NS", "")) },
            { label: "Condition", render: (a) => el("span", { class: "small" }, a.condition || a.rule || a.type || EM_DASH) },
            { label: "Threshold", render: (a) => el("span", { class: "mono xs" }, a.threshold != null ? num(a.threshold, 2) : (a.value != null ? num(a.value, 2) : EM_DASH)) },
            { label: "Enabled", render: (a) => badge(a.enabled === false ? "Disabled" : "Enabled", a.enabled === false ? "warn" : "success") },
            { label: "", align: "right", render: (a) => el("div", { class: "row", style: { gap: "6px" } },
              el("button", { class: "btn btn--sm btn--ghost", onclick: async () => { try { await api.alertToggle(a.id); await reload(); } catch (e) { alert(e.message || "Toggle failed"); } } }, a.enabled === false ? "Enable" : "Disable"),
              el("button", { class: "btn btn--sm btn--ghost", onclick: async () => { if (!confirm("Delete alert?")) return; try { await api.alertDelete(a.id); await reload(); } catch (e) { alert(e.message || "Delete failed"); } } }, "Delete"),
            ) },
          ],
          rows: list,
        }),
        flush: true,
      }),
      notice(el("span", {}, el("b", {}, "Honest status: "), "Alerts are stored and toggleable, but automatic evaluation, email and push delivery are not implemented. Do not rely on them for notifications.")),
    );
  };

  setTimeout(reload);

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Notifications & alerts", description: "Stored alerts and their honest delivery status.", actions: [badge("Partial", "warn")] }),
    statsRow,
    body,
  );
}
/* ==================== ADMIN ==================== */
export function AdminPage() {
  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Admin overview", description: "Accounts, roles and per-user data ownership are enforced by the API. Only administrators can open user management.", actions: [badge("Admin role active", "success")] }),
    notice(el("span", {}, el("b", {}, "Access control: "), "administration endpoints require role=admin on the server; hiding a menu item is never the control. Administrators cannot demote or disable themselves, and the last active admin is protected."), "info"),
    el("div", { class: "grid grid--3" },
      card({
        title: "User management",
        actions: [badge("Available", "success")],
        body: el("div", { class: "stack", style: { gap: "var(--sp-2)" } },
          el("p", { class: "small muted" }, "List accounts, change roles and enable or disable access."),
          el("a", { class: "btn btn--sm", href: "/app/admin/users" }, icon("users"), "Open user management"),
        ),
      }),
      ...["Broker management", "Audit & reconciliation", "Plan & entitlements", "Data feed status", "Feature flags"].map((t) => card({
        title: t,
        actions: [badge("Planned", "info")],
        body: el("p", { class: "small muted" }, "No screen, endpoint or table exists for this capability yet."),
      })),
    ),
    card({
      title: "Platform facts an admin would need",
      body: kv([
        ["Service", "Single FastAPI process (nse-signal-platform)"],
        ["Database", "PostgreSQL via DATABASE_URL, Alembic-managed"],
        ["Migrations", "0001 → 0011 (0011 adds multi-user accounts)"],
        ["Scheduler", "In-process APScheduler during market hours"],
        ["Auth", "Per-account scrypt password + DB-backed session"],
        ["Users", "users table with user/admin roles"],
      ]),
    }),
  );
}

export function AdminUsersPage() {
  const body = el("div", { class: "stack", style: { gap: "var(--sp-4)" } });
  const status = el("div");

  async function load() {
    body.replaceChildren(el("p", { class: "small muted" }, "Loading accounts…"));
    try {
      const data = await api.adminUsers(200, 0);
      const rows = data.items || [];
      body.replaceChildren(
        card({
          title: `Accounts (${data.total})`,
          subtitle: "Role and access changes are enforced server-side; the last active administrator cannot be removed.",
          body: rows.length
            ? table({
                compact: true,
                columns: [
                  { label: "Email", render: (u) => el("span", { class: "small strong" }, u.email) },
                  { label: "Role", render: (u) => badge(u.role === "admin" ? "Admin" : "User", u.role === "admin" ? "success" : "info") },
                  { label: "Status", render: (u) => badge(u.is_active ? "Active" : "Disabled", u.is_active ? "success" : "warn") },
                  { label: "Capital", render: (u) => el("span", { class: "small muted" }, u.available_capital == null ? "—" : `${Number(u.available_capital).toLocaleString()} / ${Number(u.virtual_capital).toLocaleString()}`) },
                  { label: "Created", render: (u) => el("span", { class: "small muted" }, u.created_at ? dateTime(u.created_at) : "—") },
                  {
                    label: "Actions",
                    render: (u) => {
                      const isSelf = SESSION.user && SESSION.user.id === u.id;
                      const roleBtn = el("button", {
                        class: "btn btn--sm", type: "button", disabled: isSelf,
                        title: isSelf ? "You cannot change your own access" : null,
                        onclick: () => update(u.id, { role: u.role === "admin" ? "user" : "admin" }),
                      }, u.role === "admin" ? "Make user" : "Make admin");
                      const activeBtn = el("button", {
                        class: "btn btn--sm", type: "button", disabled: isSelf,
                        onclick: () => update(u.id, { is_active: !u.is_active }),
                      }, u.is_active ? "Disable" : "Enable");
                      return el("div", { class: "row", style: { gap: "6px" } }, roleBtn, activeBtn);
                    },
                  },
                ],
                rows,
              })
            : emptyState({ title: "No accounts yet", text: "Registration creates the first account.", iconName: "users" }),
        }),
      );
    } catch (err) {
      body.replaceChildren(card({
        title: "User management unavailable",
        body: el("p", { class: "small muted" }, err instanceof ApiError && err.status === 403
          ? "Your account does not have administrator access."
          : "The administration API could not be reached."),
      }));
    }
  }

  async function update(id, payload) {
    status.replaceChildren();
    try {
      await api.adminUpdateUser(id, payload);
      status.append(notice(el("span", {}, "Account updated."), "info"));
      await load();
    } catch (err) {
      status.append(notice(el("span", {}, err instanceof ApiError ? err.message : "Update failed."), "warn"));
    }
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "User management",
      description: "Accounts, roles and access. Every request is authorized by role on the server; this screen never receives password hashes or session tokens.",
      actions: [badge("Admin only", "success"), el("a", { class: "btn btn--sm", href: "/app" }, icon("grid"), "Overview")],
    }),
    status,
    body,
  );
}

export function AdminBrokersPage() {
  return modulePage({
    title: "Broker management",
    kicker: "Administration",
    summary: "Configuring broker integrations, credentials and entitlements. Nothing is configured today.",
    steps: [
      { title: "Broker registry", text: "A table of supported brokers, API endpoints, scopes and status." },
      { title: "Secret handling", text: "Per-broker secrets in a managed vault, never in the repository or the browser." },
      { title: "Health checks", text: "Scheduled verification of token validity and API reachability." },
      { title: "Enable / disable", text: "A kill switch per broker that stops new links and revokes tokens." },
    ],
    requires: [
      "Broker partnerships and API credentials.",
      "A vault-backed secret store with rotation.",
      "An operator audit trail.",
    ],
  });
}

export function AdminAuditPage() {
  return modulePage({
    title: "Financial audit & reconciliation",
    kicker: "Administration",
    summary: "Reconciliation compares internal records against an external source of truth. There is neither a ledger of real money nor an external statement to reconcile against.",
    status: "blocked",
    steps: [
      { title: "Define the books", text: "A double-entry ledger in integer minor units, with an account per fund flow." },
      { title: "Source of truth", text: "Broker contract notes or payment-provider settlements, imported and matched." },
      { title: "Exception handling", text: "A queue for unmatched entries with owner assignment and resolution notes." },
      { title: "Reporting", text: "Daily trial balance, period close and exportable evidence for an auditor." },
    ],
    requires: [
      "Integer money migration (the current schema uses 33 float columns).",
      "An immutable ledger — not an editable balance column.",
      "External settlement data from a broker or payment provider.",
      "A named accounting owner and a retention policy.",
    ],
    warning: el("span", {}, el("b", {}, "Reconciliation cannot be simulated. "), "A reconciliation screen populated with invented entries would be actively misleading, so this page shows the prerequisites instead of a fake ledger."),
  });
}

/* ==================== 404 ==================== */
export function NotFoundPage({ path }) {
  return el("div", { class: "card", style: { margin: "48px auto", maxWidth: "560px" } },
    el("h1", { class: "sr-only" }, "Page not found"),
    emptyState({
      title: "Page not found",
      text: `No route is registered for ${path || location.pathname}. Check the address or return to the terminal.`,
      iconName: "search",
      action: el("div", { class: "row" },
        el("a", { class: "btn btn--sm btn--primary", href: "/app" }, "Open terminal"),
        el("a", { class: "btn btn--sm", href: "/" }, "Home"),
      ),
    }),
  );
}
