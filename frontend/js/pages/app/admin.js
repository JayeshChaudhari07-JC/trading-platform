/* Administration: overview, user management, broker registry, finance review,
   audit log and reconciliation. Every request here is rejected server-side for
   non-admin accounts; this file is presentation only. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, table, emptyState, pageHead, tabs, stat } from "../../ui.js";
import { pageLoader, SESSION } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { inrPaise, dateTime, EM_DASH } from "../../lib/format.js";

const statusMap = {
  ready: ["Ready", "success"],
  active: ["Active", "success"],
  in_app: ["In-app", "info"],
  disabled: ["Disabled", "warn"],
  blocked: ["Blocked", "danger"],
};

function moduleState(state) {
  const [label, variant] = statusMap[state] || [state || "Unknown", ""];
  return badge(label, variant, { dot: state === "active" || state === "ready" });
}

function errMessage(err, fallback) {
  return err instanceof ApiError ? err.message : fallback;
}

/* ==================== OVERVIEW ==================== */
export function AdminPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const status = el("div");
  const statsRow = el("div", { class: "stat-grid" });
  let config = null;

  async function saveConfig(key, patch) {
    status.replaceChildren();
    try {
      const res = await api.adminUpdateConfig(key, patch);
      config = { ...(config || {}), [key]: res.value };
      status.append(notice(el("span", {}, `${key} configuration updated.`), "info"));
      await load();
    } catch (err) {
      status.append(notice(el("span", {}, errMessage(err, "Could not update configuration.")), "warn"));
    }
  }

  function toggleRow(label, detail, checked, key, field) {
    const input = el("input", { type: "checkbox" });
    input.checked = !!checked;
    input.addEventListener("change", () => saveConfig(key, { [field]: input.checked }));
    return el("div", { class: "row-between", style: { padding: "8px 0", borderBottom: "1px solid var(--line-soft)" } },
      el("div", {},
        el("div", { class: "small strong" }, label),
        el("div", { class: "xs muted" }, detail),
      ),
      input,
    );
  }

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.adminOverview(), () => null);
    if (res.source === "error" && res.reason === "auth") {
      body.replaceChildren(emptyState({ title: "Sign in required", text: "Your session ended. Sign in again to continue.", iconName: "lock" }));
      return;
    }
    if (res.source === "error") {
      body.replaceChildren(card({
        title: "Administrator access required",
        body: el("p", { class: "small muted" }, "This account does not have administrator access. The API rejected the request server-side; hiding a menu item is never the control."),
      }));
      return;
    }

    const data = res.data || {};
    const accounts = data.accounts || {};
    const modules = data.modules || [];
    const warnings = data.warnings || [];
    config = data.config || {};

    statsRow.replaceChildren(
      stat({ label: "Accounts", value: String(accounts.total || 0), meta: `${accounts.active || 0} active · ${accounts.admins || 0} admins`, source: res.source, accent: true }),
      stat({ label: "Open positions", value: String(data.activity?.open_positions || 0), meta: `${data.activity?.closed_today || 0} closed today`, source: res.source }),
      stat({ label: "Broker links", value: String(data.brokers?.connected_links || 0), meta: `${data.brokers?.catalogue || 0} in catalogue`, source: res.source }),
      stat({ label: "Wallet balances", value: inrPaise(data.wallet?.total_balances_paise || 0), meta: "derived from ledger", source: res.source }),
    );

    body.replaceChildren(
      status,
      warnings.length
        ? notice(el("span", {}, el("b", {}, "Operational warnings: "), warnings.join(" · ")), "warn")
        : notice(el("span", {}, el("b", {}, "No blocking warnings. "), "Every figure below is read from the database; blocked modules say why."), "info"),
      el("div", { class: "grid grid--3" },
        card({
          title: "Cashback",
          actions: [moduleState((modules.find((m) => m.key === "cashback") || {}).state)],
          body: el("div", { class: "stack", style: { gap: "6px" } },
            el("div", { class: "stat__value stat__value--sm" }, inrPaise(data.cashback?.by_status?.paid?.amount_paise || 0)),
            el("div", { class: "xs muted" }, `${data.cashback?.by_status?.pending?.count || 0} pending · ${data.cashback?.by_status?.paid?.count || 0} credited`),
          ),
        }),
        card({
          title: "Referrals",
          actions: [moduleState((modules.find((m) => m.key === "referrals") || {}).state)],
          body: el("div", { class: "stack", style: { gap: "6px" } },
            el("div", { class: "stat__value stat__value--sm" }, String(data.referrals?.total || 0)),
            el("div", { class: "xs muted" }, `${data.referrals?.by_status?.qualified || 0} qualified · ${data.referrals?.by_status?.rewarded || 0} rewarded`),
          ),
        }),
        card({
          title: "Withdrawals",
          actions: [moduleState((modules.find((m) => m.key === "withdrawals") || {}).state)],
          body: el("div", { class: "stack", style: { gap: "6px" } },
            el("div", { class: "stat__value stat__value--sm" }, String(data.withdrawals?.by_status?.pending || 0)),
            el("div", { class: "xs muted" }, `pending · payouts ${data.withdrawals?.payouts_configured ? "configured" : "not configured"}`),
          ),
        }),
        card({
          title: "System",
          body: el("div", { class: "stack", style: { gap: "6px" } },
            el("div", { class: "small" }, "Database: ", badge(data.system?.database ? "OK" : "Error", data.system?.database ? "success" : "danger")),
            el("div", { class: "xs muted" }, `Last scan: ${data.system?.scan_status || "never"}`),
            el("div", { class: "xs muted" }, `Price cache: ${data.system?.data_feed_last_fetch ? dateTime(data.system.data_feed_last_fetch) : "empty"}`),
          ),
        }),
        card({
          title: "Audit trail",
          body: el("div", { class: "stack", style: { gap: "6px" } },
            el("div", { class: "stat__value stat__value--sm" }, String(data.audit?.events || 0)),
            el("div", { class: "xs muted" }, "append-only events"),
            el("a", { class: "btn btn--sm", href: "/app/admin/audit" }, "Open audit"),
          ),
        }),
        card({
          title: "Reconciliation",
          body: el("div", { class: "stack", style: { gap: "6px" } },
            el("div", { class: "stat__value stat__value--sm" }, String(data.reconciliation?.batches || 0)),
            el("div", { class: "xs muted" }, `last: ${data.reconciliation?.last_status || "no batches"}`),
            el("a", { class: "btn btn--sm", href: "/app/admin/audit" }, "Open reconciliation"),
          ),
        }),
      ),
      card({
        title: "Module availability",
        subtitle: "Planned, blocked and active states are reported exactly as configured.",
        body: el("div", { class: "stack", style: { gap: "8px" } },
          ...modules.map((m) => el("div", { class: "row-between", style: { gap: "10px", padding: "6px 0", borderBottom: "1px solid var(--line-soft)" } },
            el("div", {},
              el("div", { class: "small strong" }, m.label),
              el("div", { class: "xs muted" }, m.detail),
            ),
            moduleState(m.state),
          )),
        ),
      }),
      card({
        title: "Module configuration",
        subtitle: "Enable flags are operator decisions. Financial switches default to off.",
        body: el("div", {},
          toggleRow("Cashback accrual", "Uses verified broker trades only", config.cashback?.enabled, "cashback", "enabled"),
          toggleRow("Referral rewards", "Rewards require a verified first trade", config.referrals?.enabled, "referrals", "enabled"),
          toggleRow("Partner programme", "Commission on released referral rewards", config.partners?.enabled, "partners", "enabled"),
          toggleRow("Withdrawal requests", "Requires a licensed entity and verified banks", config.withdrawals?.enabled, "withdrawals", "enabled"),
          toggleRow("Payout settlement", "Needs PAYOUT_PROVIDER and PAYOUT_API_KEY", config.withdrawals?.payouts_enabled, "withdrawals", "payouts_enabled"),
        ),
      }),
      card({
        title: "Recent administrative actions",
        actions: [el("a", { class: "btn btn--sm", href: "/app/admin/audit" }, "Full audit log")],
        flush: true,
        body: (data.recent_actions || []).length
          ? table({
              compact: true,
              columns: [
                { label: "When", render: (a) => el("span", { class: "small muted nowrap" }, dateTime(a.created_at)) },
                { label: "Action", render: (a) => el("span", { class: "mono xs" }, a.action) },
                { label: "Actor", render: (a) => el("span", { class: "small" }, a.actor_email || "system") },
                { label: "Entity", render: (a) => el("span", { class: "small muted" }, `${a.entity_type}:${a.entity_id || ""}`) },
              ],
              rows: data.recent_actions,
            })
          : emptyState({ title: "No administrative actions yet", text: "Reviews, config changes and broker changes are written here.", iconName: "scale" }),
      }),
    );
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Admin overview",
      description: "Real account, module and ledger status. Only administrators can read this page's data.",
      actions: [badge("Admin only", "success")],
    }),
    statsRow,
    body,
  );
}

/* ==================== USER MANAGEMENT ==================== */
export function AdminUsersPage() {
  const body = el("div", { class: "stack", style: { gap: "var(--sp-4)" } });
  const status = el("div");
  const searchInput = el("input", { class: "input", placeholder: "Search by email", type: "search" });
  const searchButton = el("button", { class: "btn btn--sm", type: "button" }, icon("search"), "Search");
  let offset = 0;
  const limit = 25;
  let lastTotal = 0;
  const loadPage = pageLoader();

  const pageLabel = el("span", { class: "small muted" });
  const prevButton = el("button", { class: "btn btn--sm", type: "button" }, "Previous");
  const nextButton = el("button", { class: "btn btn--sm", type: "button" }, "Next");

  async function load() {
    body.replaceChildren(el("p", { class: "small muted" }, "Loading accounts…"));
    try {
      const res = await loadPage(() => api.adminUsers(limit, offset, searchInput.value.trim()), () => null);
      if (res.source !== "live") throw new Error(res.error || "Accounts could not be loaded.");
      const data = res.data;
      lastTotal = data.total || 0;
      const rows = data.items || [];
      pageLabel.textContent = `${offset + 1}–${Math.min(offset + rows.length, lastTotal)} of ${lastTotal}`;
      prevButton.disabled = offset === 0;
      nextButton.disabled = offset + limit >= lastTotal;

      body.replaceChildren(
        card({
          title: "Accounts",
          subtitle: "Role and access changes are enforced server-side. The last active administrator is protected.",
          actions: [searchInput, searchButton],
          body: rows.length
            ? table({
                compact: true,
                columns: [
                  { label: "Email", render: (u) => el("span", { class: "small strong" }, u.email) },
                  { label: "Role", render: (u) => badge(u.role === "admin" ? "Admin" : "User", u.role === "admin" ? "success" : "info") },
                  { label: "Status", render: (u) => badge(u.is_active ? "Active" : "Disabled", u.is_active ? "success" : "warn") },
                  { label: "Paper capital", render: (u) => el("span", { class: "small muted" }, u.available_capital == null ? EM_DASH : `${Number(u.available_capital).toLocaleString()} / ${Number(u.virtual_capital).toLocaleString()}`) },
                  { label: "Created", render: (u) => el("span", { class: "small muted" }, u.created_at ? dateTime(u.created_at) : EM_DASH) },
                  {
                    label: "Actions",
                    render: (u) => {
                      const isSelf = SESSION.user && SESSION.user.id === u.id;
                      return el("div", { class: "row", style: { gap: "6px" } },
                        el("button", {
                          class: "btn btn--sm", type: "button", disabled: isSelf,
                          title: isSelf ? "You cannot change your own access" : null,
                          onclick: () => update(u.id, { role: u.role === "admin" ? "user" : "admin" }),
                        }, u.role === "admin" ? "Make user" : "Make admin"),
                        el("button", {
                          class: "btn btn--sm", type: "button", disabled: isSelf,
                          onclick: () => update(u.id, { is_active: !u.is_active }),
                        }, u.is_active ? "Disable" : "Enable"),
                      );
                    },
                  },
                ],
                rows,
              })
            : emptyState({ title: "No accounts match", text: "Registration creates the first account.", iconName: "users" }),
          foot: el("div", { class: "row-between" }, pageLabel, el("div", { class: "row" }, prevButton, nextButton)),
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
      status.append(notice(el("span", {}, errMessage(err, "Update failed.")), "warn"));
    }
  }

  searchButton.addEventListener("click", () => { offset = 0; void load(); });
  searchInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { offset = 0; void load(); } });
  prevButton.addEventListener("click", () => { offset = Math.max(0, offset - limit); void load(); });
  nextButton.addEventListener("click", () => { offset += limit; void load(); });

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "User management",
      description: "Search, paginate, promote and disable accounts. No password hashes or tokens are ever returned.",
      actions: [badge("Admin only", "success"), el("a", { class: "btn btn--sm", href: "/app/admin" }, icon("grid"), "Admin overview")],
    }),
    status,
    body,
  );
}

/* ==================== BROKER MANAGEMENT ==================== */
export function AdminBrokersPage() {
  const body = el("div");
  const status = el("div");
  const loadPage = pageLoader();

  async function update(id, payload) {
    status.replaceChildren();
    try {
      await api.adminUpdateBroker(id, payload);
      status.append(notice(el("span", {}, "Broker registry updated."), "info"));
      await load();
    } catch (err) {
      status.append(notice(el("span", {}, errMessage(err, "Update failed.")), "warn"));
    }
  }

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    try {
      const res = await loadPage(() => api.adminBrokers(), () => null);
      if (res.source !== "live") throw new Error(res.error || "The broker registry could not be loaded.");
      const data = res.data;
      const brokers = data.brokers || [];
      body.replaceChildren(
        notice(el("span", {}, el("b", {}, "A catalogue row is not a connection. "), "Marking a broker configured only removes the local gate; linking still requires the deployment's OAuth client. Anything else stays blocked."), "info"),
        card({
          title: "Broker registry",
          subtitle: "Credentials for the platform's client live in environment variables, never in this table.",
          flush: true,
          body: brokers.length
            ? table({
                compact: true,
                columns: [
                  { label: "Broker", render: (b) => el("div", {}, el("div", { class: "small strong" }, b.name), el("div", { class: "xs muted mono" }, b.code)) },
                  { label: "Auth", render: (b) => badge(b.auth_type === "oauth" ? "OAuth" : "API key", "info") },
                  { label: "Links", render: (b) => el("span", { class: "small muted" }, Object.entries(b.links || {}).map(([k, v]) => `${k}: ${v}`).join(", ") || "none") },
                  {
                    label: "Local gate",
                    render: (b) => el("div", { class: "row", style: { gap: "10px" } },
                      toggle("Enabled", b.enabled, () => update(b.id, { enabled: !b.enabled })),
                      toggle("Maintenance", b.maintenance, () => update(b.id, { maintenance: !b.maintenance })),
                    ),
                  },
                  {
                    label: "Configured",
                    render: (b) => el("div", { class: "row", style: { gap: "10px" } },
                      b.auth_type === "oauth"
                        ? toggle("OAuth", b.oauth_configured, () => update(b.id, { oauth_configured: !b.oauth_configured }))
                        : toggle("API key", b.api_key_configured, () => update(b.id, { api_key_configured: !b.api_key_configured })),
                    ),
                  },
                  { label: "Availability", render: (b) => b.linkable ? badge("Linkable", "success") : el("span", { class: "xs muted", title: b.blocked_reason || "" }, b.blocked_reason || "blocked") },
                ],
                rows: brokers,
              })
            : emptyState({ title: "No brokers in the registry", text: "The catalogue seeds on first read.", iconName: "building" }),
        }),
      );
    } catch (err) {
      body.replaceChildren(card({
        title: "Broker management unavailable",
        body: el("p", { class: "small muted" }, errMessage(err, "The administration API could not be reached.")),
      }));
    }
  }

  function toggle(label, checked, onchange) {
    const input = el("input", { type: "checkbox", "aria-label": label });
    input.checked = !!checked;
    input.addEventListener("change", onchange);
    return el("label", { class: "row", style: { gap: "4px" } }, input, el("span", { class: "xs" }, label));
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Broker management",
      description: "Registry, local enablement and integration configuration status.",
      actions: [badge("Admin only", "success")],
    }),
    status,
    body,
  );
}

/* ==================== AUDIT + FINANCE REVIEW + RECONCILIATION ==================== */
export function AdminAuditPage() {
  const outlet = el("div");
  const status = el("div");
  const labels = [
    ["audit", "Audit log"],
    ["cashback", "Cashback"],
    ["withdrawals", "Withdrawals"],
    ["referrals", "Referrals"],
    ["partners", "Partners"],
    ["reconciliation", "Reconciliation"],
  ];
  const bar = tabs(labels.map(([id, label]) => ({ id, label })));
  const loadPage = pageLoader();

  /* Reads through the shared loader so the topbar reports live data honestly
     and failures reach the existing error card. */
  async function live(fetcher) {
    const res = await loadPage(fetcher, () => null);
    if (res.source !== "live") throw new Error(res.error || "The API rejected the request.");
    return res.data;
  }

  const renderers = {
    audit: renderAudit,
    cashback: renderCashback,
    withdrawals: renderWithdrawals,
    referrals: renderReferrals,
    partners: renderPartners,
    reconciliation: renderReconciliation,
  };

  async function show(id) {
    outlet.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    try {
      await (renderers[id] || renderAudit)(outlet);
    } catch (err) {
      outlet.replaceChildren(card({
        title: "Section unavailable",
        body: el("p", { class: "small muted" }, errMessage(err, "The API rejected the request.")),
      }));
    }
  }

  bar.addEventListener("tabchange", (event) => void show(event.detail));
  setTimeout(() => void show("audit"));

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Audit & reconciliation",
      description: "Immutable action log, review queues and statement matching.",
      actions: [badge("Admin only", "success")],
    }),
    status,
    bar,
    outlet,
  );

  /* ---------- audit ---------- */
  async function renderAudit(target) {
    const data = await live(() => api.adminAudit(200));
    const rows = data.events || [];
    target.replaceChildren(card({
      title: "Administrative action log",
      subtitle: "Append-only. Each row records actor, action, entity and timestamp.",
      flush: true,
      body: rows.length
        ? table({
            compact: true,
            columns: [
              { label: "When", render: (a) => el("span", { class: "small muted nowrap" }, dateTime(a.created_at)) },
              { label: "Action", render: (a) => el("span", { class: "mono xs" }, a.action) },
              { label: "Actor", render: (a) => el("span", { class: "small" }, a.actor_email || "system") },
              { label: "Entity", render: (a) => el("span", { class: "small muted" }, `${a.entity_type}:${a.entity_id || ""}`) },
              { label: "Detail", render: (a) => el("span", { class: "xs muted mono" }, a.detail ? JSON.stringify(a.detail).slice(0, 80) : EM_DASH) },
            ],
            rows,
          })
        : emptyState({ title: "No audit events", text: "Actions appear here as administrators use the system.", iconName: "scale" }),
    }));
  }

  /* ---------- cashback ---------- */
  async function renderCashback(target) {
    const data = await live(() => api.adminCashback());
    const rows = data.entries || [];
    target.replaceChildren(
      notice(el("span", {}, el("b", {}, "Verified activity only. "), "Entries appear only from broker-attributed trades. There is no way to create one by hand."), "info"),
      card({
        title: "Cashback review queue",
        flush: true,
        body: rows.length
          ? table({
              columns: [
                { label: "Created", render: (e) => el("span", { class: "small muted" }, dateTime(e.created_at)) },
                { label: "User", render: (e) => el("span", { class: "mono xs" }, `#${e.user_id}`) },
                { label: "Source", render: (e) => el("span", { class: "mono xs" }, e.source_ref) },
                { label: "Amount", align: "right", render: (e) => el("span", { class: "mono" }, inrPaise(e.amount_paise)) },
                { label: "Status", render: (e) => badge(e.status, e.status === "paid" ? "success" : e.status === "pending" ? "warn" : e.status === "rejected" || e.status === "reversed" ? "danger" : "info") },
                { label: "Actions", render: (e) => cashbackActions(e) },
              ],
              rows,
            })
          : emptyState({ title: "No cashback entries", text: "Nothing accrues until broker trades are synced.", iconName: "repeat" }),
      }),
    );
  }

  function cashbackActions(entry) {
    const act = async (fn, label) => {
      try { await fn(); status.replaceChildren(notice(el("span", {}, `${label} recorded.`), "info")); await show("cashback"); }
      catch (err) { status.replaceChildren(notice(el("span", {}, errMessage(err, "Action failed.")), "warn")); }
    };
    if (entry.status === "pending") {
      return el("div", { class: "row", style: { gap: "6px" } },
        el("button", { class: "btn btn--sm", type: "button", onclick: () => act(() => api.adminCashbackReview(entry.id, "approve"), "Approval") }, "Approve"),
        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act(() => api.adminCashbackReview(entry.id, "reject"), "Rejection") }, "Reject"),
      );
    }
    if (entry.status === "approved") {
      return el("button", { class: "btn btn--sm", type: "button", onclick: () => act(() => api.adminCashbackCredit(entry.id), "Wallet credit") }, "Credit wallet");
    }
    if (entry.status === "paid") {
      return el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act(() => api.adminCashbackReview(entry.id, "reverse", "operator reversal"), "Reversal") }, "Reverse");
    }
    return el("span", { class: "xs muted" }, "—");
  }

  /* ---------- withdrawals + banks ---------- */
  async function renderWithdrawals(target) {
    const [wd, banks] = await live(() => Promise.all([api.adminWithdrawals(), api.adminBankAccounts()]));
    const rows = wd.requests || [];
    const bankRows = banks.accounts || [];
    target.replaceChildren(
      notice(el("span", {}, el("b", {}, "Settlement requires a provider. "), `Payouts are ${wd.summary?.payouts_configured ? "configured" : "NOT configured"}; without a provider reference a request stops at approved.`), wd.summary?.payouts_configured ? "info" : "warn"),
      card({
        title: "Bank verification",
        flush: true,
        body: bankRows.length
          ? table({
              compact: true,
              columns: [
                { label: "User", render: (b) => el("span", { class: "mono xs" }, `#${b.user_id || "—"}`) },
                { label: "Holder", render: (b) => el("span", { class: "small" }, b.holder_name) },
                { label: "Account", render: (b) => el("span", { class: "mono" }, `••••${b.account_last4}`) },
                { label: "IFSC", render: (b) => el("span", { class: "mono xs" }, b.ifsc) },
                { label: "Status", render: (b) => badge(b.status, b.status === "verified" ? "success" : b.status === "rejected" ? "danger" : "warn") },
                {
                  label: "Actions",
                  render: (b) => b.status === "unverified"
                    ? el("div", { class: "row", style: { gap: "6px" } },
                        el("button", { class: "btn btn--sm", type: "button", onclick: () => bankAct(b.id, true) }, "Verify"),
                        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => bankAct(b.id, false) }, "Reject"),
                      )
                    : el("span", { class: "xs muted" }, "—"),
                },
              ],
              rows: bankRows,
            })
          : emptyState({ title: "No bank accounts", text: "Users add beneficiary accounts from the withdrawals page.", iconName: "building" }),
      }),
      card({
        title: "Withdrawal requests",
        flush: true,
        body: rows.length
          ? table({
              columns: [
                { label: "Requested", render: (w) => el("span", { class: "small muted" }, dateTime(w.requested_at)) },
                { label: "User", render: (w) => el("span", { class: "mono xs" }, `#${w.user_id}`) },
                { label: "Amount", align: "right", render: (w) => el("span", { class: "mono" }, inrPaise(w.amount_paise)) },
                { label: "Status", render: (w) => badge(w.status, w.status === "paid" ? "success" : w.status === "pending" || w.status === "approved" ? "warn" : w.status === "rejected" || w.status === "failed" ? "danger" : "info") },
                { label: "Actions", render: (w) => withdrawalActions(w) },
              ],
              rows,
            })
          : emptyState({ title: "No withdrawal requests", text: "Requests appear once the module is enabled.", iconName: "download" }),
      }),
    );
  }

  async function bankAct(id, verified) {
    try {
      await api.adminVerifyBank(id, verified);
      status.replaceChildren(notice(el("span", {}, verified ? "Bank verified." : "Bank rejected."), "info"));
      await show("withdrawals");
    } catch (err) {
      status.replaceChildren(notice(el("span", {}, errMessage(err, "Verification failed.")), "warn"));
    }
  }

  function withdrawalActions(w) {
    const act = async (fn, label) => {
      try { await fn(); status.replaceChildren(notice(el("span", {}, label), "info")); await show("withdrawals"); }
      catch (err) { status.replaceChildren(notice(el("span", {}, errMessage(err, "Action failed.")), "warn")); }
    };
    if (w.status === "pending") {
      return el("div", { class: "row", style: { gap: "6px" } },
        el("button", { class: "btn btn--sm", type: "button", onclick: () => act(() => api.adminWithdrawalDecide(w.id, "approve"), "Request approved.") }, "Approve"),
        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act(() => api.adminWithdrawalDecide(w.id, "reject"), "Request rejected and hold released.") }, "Reject"),
      );
    }
    if (w.status === "approved") {
      const btn = el("button", { class: "btn btn--sm", type: "button" }, "Mark paid");
      btn.addEventListener("click", async () => {
        const ref = prompt("Payout provider reference (required):");
        if (!ref) return;
        await act(() => api.adminWithdrawalPaid(w.id, ref), "Withdrawal settled with provider reference.");
      });
      return btn;
    }
    return el("span", { class: "xs muted" }, w.provider_ref || "—");
  }

  /* ---------- referrals ---------- */
  async function renderReferrals(target) {
    const data = await live(() => api.adminReferrals());
    const rows = data.referrals || [];
    target.replaceChildren(card({
      title: "Referral review",
      subtitle: "Rewards are released only after qualification, and are reversible.",
      flush: true,
      body: rows.length
        ? table({
            columns: [
              { label: "Created", render: (r) => el("span", { class: "small muted" }, dateTime(r.created_at)) },
              { label: "Referrer", render: (r) => el("span", { class: "small" }, r.referrer_email || `#${r.referrer_user_id}`) },
              { label: "Referred", render: (r) => el("span", { class: "small" }, r.referred_email || `#${r.referred_user_id}`) },
              { label: "Reward", align: "right", render: (r) => el("span", { class: "mono" }, inrPaise(r.reward_paise)) },
              { label: "Status", render: (r) => badge(r.status, r.status === "rewarded" ? "success" : r.status === "pending" || r.status === "qualified" ? "warn" : "danger") },
              { label: "Actions", render: (r) => referralActions(r) },
            ],
            rows,
          })
        : emptyState({ title: "No referrals", text: "Attributed registrations appear here.", iconName: "users" }),
    }));
  }

  function referralActions(r) {
    const act = async (decision, label) => {
      try { await api.adminReviewReferral(r.id, decision); status.replaceChildren(notice(el("span", {}, label), "info")); await show("referrals"); }
      catch (err) { status.replaceChildren(notice(el("span", {}, errMessage(err, "Action failed.")), "warn")); }
    };
    if (r.status === "qualified") {
      return el("div", { class: "row", style: { gap: "6px" } },
        el("button", { class: "btn btn--sm", type: "button", onclick: () => act("approve", "Reward credited to wallet.") }, "Release reward"),
        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act("reject", "Referral rejected.") }, "Reject"),
      );
    }
    if (r.status === "rewarded") {
      return el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act("reverse", "Reward reversed.") }, "Reverse");
    }
    return el("span", { class: "xs muted" }, "—");
  }

  /* ---------- partners ---------- */
  async function renderPartners(target) {
    const [partners, commissions] = await live(() => Promise.all([api.adminPartners(), api.adminPartnerCommissions()]));
    const rows = partners.partners || [];
    const commissionRows = commissions.commissions || [];
    target.replaceChildren(
      card({
        title: "Partners",
        flush: true,
        body: rows.length
          ? table({
              columns: [
                { label: "Partner", render: (p) => el("div", {}, el("div", { class: "small strong" }, p.display_name || `#${p.user_id}`), el("div", { class: "xs muted" }, p.email || "")) },
                { label: "Rate", render: (p) => el("span", { class: "mono" }, `${(p.commission_rate_bps / 100).toFixed(2)}%`) },
                { label: "Status", render: (p) => badge(p.status, p.status === "active" ? "success" : p.status === "pending" ? "warn" : "danger") },
                { label: "Actions", render: (p) => partnerActions(p) },
              ],
              rows,
            })
          : emptyState({ title: "No partners", text: "Applications appear here for review.", iconName: "briefcase" }),
      }),
      card({
        title: "Commission ledger",
        flush: true,
        body: commissionRows.length
          ? table({
              compact: true,
              columns: [
                { label: "Source", render: (c) => el("span", { class: "mono xs" }, c.source_ref) },
                { label: "Amount", align: "right", render: (c) => el("span", { class: "mono" }, inrPaise(c.amount_paise)) },
                { label: "Status", render: (c) => badge(c.status, c.status === "approved" ? "success" : c.status === "pending" ? "warn" : "danger") },
                { label: "Actions", render: (c) => commissionActions(c) },
              ],
              rows: commissionRows,
            })
          : emptyState({ title: "No commissions", text: "Commission accrues from released referral rewards.", iconName: "scale" }),
      }),
    );
  }

  function partnerActions(p) {
    const act = async (decision, rate) => {
      try { await api.adminReviewPartner(p.id, decision, rate); status.replaceChildren(notice(el("span", {}, `Partner ${decision === "approve" ? "approved" : decision === "reject" ? "rejected" : "suspended"}.`), "info")); await show("partners"); }
      catch (err) { status.replaceChildren(notice(el("span", {}, errMessage(err, "Action failed.")), "warn")); }
    };
    if (p.status === "pending") {
      const btn = el("button", { class: "btn btn--sm", type: "button" }, "Approve");
      btn.addEventListener("click", () => {
        const raw = prompt("Commission rate in basis points (e.g. 2000 = 20%):", "2000");
        if (raw == null) return;
        const rate = Number(raw);
        if (!Number.isInteger(rate) || rate < 0 || rate > 10000) {
          status.replaceChildren(notice(el("span", {}, "Rate must be an integer between 0 and 10000."), "warn"));
          return;
        }
        void act("approve", rate);
      });
      return el("div", { class: "row", style: { gap: "6px" } }, btn,
        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act("reject") }, "Reject"));
    }
    if (p.status === "active") {
      return el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act("suspend") }, "Suspend");
    }
    return el("span", { class: "xs muted" }, "—");
  }

  function commissionActions(c) {
    const act = async (decision) => {
      try { await api.adminReviewCommission(c.id, decision); status.replaceChildren(notice(el("span", {}, `Commission ${decision === "approve" ? "approved" : decision === "reject" ? "rejected" : "reversed"}.`), "info")); await show("partners"); }
      catch (err) { status.replaceChildren(notice(el("span", {}, errMessage(err, "Action failed.")), "warn")); }
    };
    if (c.status === "pending") {
      return el("div", { class: "row", style: { gap: "6px" } },
        el("button", { class: "btn btn--sm", type: "button", onclick: () => act("approve") }, "Approve"),
        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act("reject") }, "Reject"));
    }
    if (c.status === "approved") {
      return el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => act("reverse") }, "Reverse");
    }
    return el("span", { class: "xs muted" }, "—");
  }

  /* ---------- reconciliation ---------- */
  async function renderReconciliation(target) {
    const data = await live(() => api.adminReconciliation());
    const batches = data.batches || [];

    const sourceSelect = el("select", { class: "input" },
      el("option", { value: "broker" }, "Broker statement"),
      el("option", { value: "payment" }, "Payment provider statement"),
    );
    const refInput = el("input", { class: "input", placeholder: "Statement reference (optional)" });
    const csvInput = el("textarea", { class: "input", rows: "6", placeholder: "ref,amount_paise,note\nWITHDRAWAL-12,50000,payout\n..." });
    const importButton = el("button", { class: "btn btn--sm btn--primary", type: "button" }, "Import and match");
    const importStatus = el("div");

    importButton.addEventListener("click", async () => {
      const lines = csvInput.value.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      const rows = [];
      for (const line of lines) {
        const [ref, amountRaw, ...rest] = line.split(",");
        const amount = Number((amountRaw || "").trim());
        if (!ref || !Number.isInteger(amount)) {
          importStatus.replaceChildren(notice(el("span", {}, `Invalid row: ${line}`), "warn"));
          return;
        }
        rows.push({ ref: ref.trim(), amount_paise: amount, note: rest.join(",").trim() || null });
      }
      if (!rows.length) {
        importStatus.replaceChildren(notice(el("span", {}, "Paste at least one statement row."), "warn"));
        return;
      }
      importButton.disabled = true;
      try {
        const now = new Date();
        await api.adminImportStatement({
          source: sourceSelect.value,
          statement_ref: refInput.value.trim() || null,
          period_start: new Date(now.getFullYear(), now.getMonth(), 1).toISOString(),
          period_end: now.toISOString(),
          opening_paise: 0,
          closing_paise: 0,
          rows,
        });
        csvInput.value = "";
        importStatus.replaceChildren(notice(el("span", {}, "Statement imported. Unmatched rows are listed as exceptions — they are not invented matches."), "info"));
        await show("reconciliation");
      } catch (err) {
        importStatus.replaceChildren(notice(el("span", {}, errMessage(err, "Import failed.")), "warn"));
      } finally {
        importButton.disabled = false;
      }
    });

    target.replaceChildren(
      notice(el("span", {}, el("b", {}, "No statement, no reconciliation. "), "Rows are matched to real wallet transactions by reference. A batch with unmatched rows stays open as exceptions."), "info"),
      card({
        title: "Import a statement",
        body: el("div", { class: "stack", style: { gap: "10px" } },
          sourceSelect, refInput, csvInput, importButton, importStatus,
          el("div", { class: "xs dim" }, "CSV columns: reference, amount in paise, optional note."),
        ),
      }),
      card({
        title: "Batches",
        flush: true,
        body: batches.length
          ? table({
              columns: [
                { label: "Created", render: (b) => el("span", { class: "small muted" }, dateTime(b.created_at)) },
                { label: "Source", render: (b) => badge(b.source, "info") },
                { label: "Ref", render: (b) => el("span", { class: "mono xs" }, b.statement_ref || EM_DASH) },
                { label: "Status", render: (b) => badge(b.status, b.status === "closed" || b.status === "matched" ? "success" : b.status === "exceptions" ? "danger" : "warn") },
                { label: "Note", render: (b) => el("span", { class: "xs muted" }, b.note || EM_DASH) },
                {
                  label: "",
                  align: "right",
                  render: (b) => el("div", { class: "row", style: { gap: "6px" } },
                    el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => openBatch(b.id) }, "Items"),
                    b.status !== "closed"
                      ? el("button", { class: "btn btn--sm", type: "button", onclick: () => closeBatch(b.id) }, "Close")
                      : el("span", { class: "xs muted" }, "closed"),
                  ),
                },
              ],
              rows: batches,
            })
          : emptyState({ title: "No reconciliation batches", text: "Import a provider statement to begin.", iconName: "scale" }),
      }),
    );
  }

  async function openBatch(id) {
    try {
      const data = await live(() => api.adminReconciliationDetail(id));
      const rows = data.items || [];
      status.replaceChildren(card({
        title: `Batch #${id} items`,
        flush: true,
        body: table({
          compact: true,
          columns: [
            { label: "External ref", render: (i) => el("span", { class: "mono xs" }, i.external_ref) },
            { label: "Amount", align: "right", render: (i) => el("span", { class: "mono" }, inrPaise(i.amount_paise)) },
            { label: "Internal", render: (i) => el("span", { class: "mono xs" }, i.internal_ref || EM_DASH) },
            { label: "Status", render: (i) => badge(i.status, i.status === "matched" ? "success" : i.status === "duplicate" ? "warn" : "danger") },
          ],
          rows,
        }),
      }));
    } catch (err) {
      status.replaceChildren(notice(el("span", {}, errMessage(err, "Could not load batch.")), "warn"));
    }
  }

  async function closeBatch(id) {
    try {
      await api.adminCloseReconciliation(id);
      status.replaceChildren(notice(el("span", {}, "Batch closed."), "info"));
      await show("reconciliation");
    } catch (err) {
      status.replaceChildren(notice(el("span", {}, errMessage(err, "Batch could not be closed.")), "warn"));
    }
  }
}
