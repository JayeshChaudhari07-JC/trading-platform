/* Cashback, wallet and withdrawal surfaces.

   These pages only show ledger-backed values. A module that is not enabled says
   so plainly and its action buttons explain the missing prerequisite. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, table, emptyState, pageHead, authState, errorState, stat } from "../../ui.js";
import { pageLoader } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { inrPaise, dateTime, EM_DASH } from "../../lib/format.js";

const CASHBACK_STATUS = {
  pending: ["Pending", "warn"],
  approved: ["Approved", "info"],
  paid: ["Credited", "success"],
  rejected: ["Rejected", "danger"],
  reversed: ["Reversed", "danger"],
};

const WITHDRAWAL_STATUS = {
  pending: ["Pending", "warn"],
  approved: ["Approved", "info"],
  processing: ["Processing", "info"],
  paid: ["Paid", "success"],
  rejected: ["Rejected", "danger"],
  failed: ["Failed", "danger"],
  cancelled: ["Cancelled", ""],
};

const BANK_STATUS = {
  verified: ["Verified", "success"],
  unverified: ["Unverified", "warn"],
  rejected: ["Rejected", "danger"],
};

function badgeFor(map, status) {
  const [label, variant] = map[status] || [status || "Unknown", ""];
  return badge(label, variant, { dot: status === "pending" || status === "approved" });
}

function totals(summary, keys) {
  const by = summary?.by_status || {};
  return keys.reduce(
    (acc, key) => {
      acc.count += by[key]?.count || 0;
      acc.amount += by[key]?.amount_paise || 0;
      return acc;
    },
    { count: 0, amount: 0 },
  );
}

/* ==================== CASHBACK ==================== */
export function CashbackPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.cashback(), () => null);
    if (res.source === "auth") { body.replaceChildren(authState()); return; }
    if (res.source === "error") { body.replaceChildren(errorState(res.error, { retry: load })); return; }

    const entries = res.data?.entries || [];
    const summary = res.data?.summary || {};
    const config = res.data?.config || {};
    const pending = totals(summary, ["pending"]);
    const approved = totals(summary, ["approved"]);
    const paid = totals(summary, ["paid"]);
    const reversed = totals(summary, ["reversed"]);

    statsRow.replaceChildren(
      stat({ label: "Pending", value: inrPaise(pending.amount), meta: `${pending.count} awaiting review`, source: res.source, accent: true }),
      stat({ label: "Approved", value: inrPaise(approved.amount), meta: `${approved.count} ready to credit`, source: res.source }),
      stat({ label: "Credited", value: inrPaise(paid.amount), meta: `${paid.count} in wallet`, source: res.source }),
      stat({ label: "Reversed", value: inrPaise(reversed.amount), meta: `${reversed.count} corrections`, source: res.source }),
    );

    body.replaceChildren(
      config.enabled
        ? notice(el("span", {}, el("b", {}, `Cashback is active at ${(config.rate_bps / 100).toFixed(2)}%. `), "Accrual uses verified broker trades only; nothing is estimated from paper trading."), "info")
        : notice(el("span", {}, el("b", {}, "Cashback is disabled. "), "It requires a broker revenue-share agreement and a verified trade feed. No amount is shown because none has been earned."), "warn"),
      entries.length
        ? card({
            title: "Cashback ledger",
            subtitle: "Immutable entries. Each row references one verified broker trade.",
            source: res.source,
            flush: true,
            body: table({
              columns: [
                { label: "Date", render: (e) => el("span", { class: "small muted" }, dateTime(e.created_at)) },
                { label: "Symbol", render: (e) => el("span", { class: "sym" }, (e.symbol || "").replace(".NS", "") || EM_DASH) },
                { label: "Brokerage", align: "right", render: (e) => el("span", { class: "mono" }, inrPaise(e.gross_brokerage_paise)) },
                { label: "Rate", align: "right", render: (e) => el("span", { class: "mono" }, `${(e.rate_bps / 100).toFixed(2)}%`) },
                { label: "Cashback", align: "right", render: (e) => el("span", { class: "mono" }, inrPaise(e.amount_paise)) },
                { label: "Status", render: (e) => badgeFor(CASHBACK_STATUS, e.status) },
              ],
              rows: entries,
            }),
          })
        : emptyState({
            title: "No cashback entries",
            text: config.enabled
              ? "Entries appear only after a verified broker trade is attributed to your account."
              : "Cashback is disabled until a broker agreement and verified trade attribution exist.",
            iconName: "repeat",
          }),
      notice(el("span", {}, el("b", {}, "Not real money. "), "\"Credited\" means the amount was posted to your platform wallet ledger. Bank payouts are a separate, blocked module."), "info"),
    );
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Cashback",
      description: "Incentives calculated from verified brokerage, reviewed before credit.",
      actions: [badge("Verified trades only", "success")],
    }),
    statsRow,
    body,
  );
}

/* ==================== WALLET ==================== */
export function WalletPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.wallet(), () => null);
    if (res.source === "auth") { body.replaceChildren(authState()); return; }
    if (res.source === "error") { body.replaceChildren(errorState(res.error, { retry: load })); return; }

    const data = res.data || {};
    const module = data.module || {};
    const transactions = data.transactions || [];
    const entries = data.entries || [];

    statsRow.replaceChildren(
      stat({ label: "Wallet balance", value: inrPaise(data.balance_paise), meta: "derived from ledger entries", source: res.source, accent: true }),
      stat({ label: "Currency", value: "INR", meta: "integer paise storage" }),
      stat({ label: "Transactions", value: String(transactions.length), meta: "posted journal entries", source: res.source }),
      stat({ label: "Deposits", value: module.deposits_enabled ? "Enabled" : "Blocked", meta: module.deposits_enabled ? "operator enabled" : "no licensed entity or provider" }),
    );

    body.replaceChildren(
      !module.enabled
        ? notice(el("span", {}, el("b", {}, "Real-money wallet is disabled. "), "Only module credits (cashback, referral rewards, partner commissions) can ever appear here. Deposits, custody and transfers require a licensed entity and a payment provider; none is configured."), "warn")
        : notice(el("span", {}, el("b", {}, "Wallet enabled by the operator. "), "Deposits and transfers remain separate switches and are still off unless explicitly enabled."), "info"),
      notice(el("span", {}, el("b", {}, "Strict separation. "), "The paper-trading portfolio uses virtual capital and is not connected to this wallet. A wallet balance can never be withdrawn against paper profits."), "info"),
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Journal transactions",
            subtitle: "Every movement is one balanced entry; corrections are opposite entries.",
            source: res.source,
            flush: true,
            body: transactions.length
              ? table({
                  columns: [
                    { label: "Date", render: (t) => el("span", { class: "small muted" }, dateTime(t.created_at)) },
                    { label: "Kind", render: (t) => el("span", { class: "small" }, (t.kind || "").replace(/_/g, " ")) },
                    { label: "Reference", render: (t) => el("span", { class: "mono xs" }, t.reference_type ? `${t.reference_type}:${t.reference_id ?? ""}` : EM_DASH) },
                    { label: "Status", render: (t) => badge(t.status === "posted" ? "Posted" : "Reversed", t.status === "posted" ? "success" : "warn") },
                  ],
                  rows: transactions,
                })
              : emptyState({ title: "No wallet transactions", text: "Cashback credits, referral rewards and withdrawals appear here.", iconName: "wallet" }),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Ledger lines",
            subtitle: "Debit/credit detail for audit. Each transaction balances to zero.",
            source: res.source,
            flush: true,
            body: entries.length
              ? table({
                  compact: true,
                  columns: [
                    { label: "Txn", render: (e) => el("span", { class: "mono xs" }, `#${e.transaction_id}`) },
                    { label: "Account", render: (e) => el("span", { class: "small" }, (e.account || "").replace(/_/g, " ")) },
                    { label: "Direction", render: (e) => badge(e.direction === "credit" ? "Credit" : "Debit", e.direction === "credit" ? "success" : "warn") },
                    { label: "Amount", align: "right", render: (e) => el("span", { class: "mono" }, inrPaise(e.amount_paise)) },
                  ],
                  rows: entries,
                })
              : emptyState({ title: "No ledger lines yet", text: "The ledger is empty until a credited event occurs.", iconName: "scale" }),
          }),
        ),
      ),
    );
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Wallet",
      description: "Double-entry ledger for module credits. Not a bank account and not a store of customer funds.",
      actions: [badge("Double-entry", "success")],
    }),
    statsRow,
    body,
  );
}

/* ==================== WITHDRAWALS ==================== */
export function WithdrawalsPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });
  const actionStatus = el("div");

  const amountInput = el("input", { class: "input", type: "number", min: "1", step: "0.01", placeholder: "Amount in ₹" });
  const bankSelect = el("select", { class: "input" });
  const submit = el("button", { class: "btn btn--primary btn--sm", type: "button" }, "Request withdrawal");

  // Bank account form
  const holderInput = el("input", { class: "input", placeholder: "Account holder name", autocomplete: "name" });
  const last4Input = el("input", { class: "input", inputmode: "numeric", maxlength: "4", placeholder: "Last 4 digits" });
  const ifscInput = el("input", { class: "input", placeholder: "IFSC (e.g. HDFC0001234)", style: { textTransform: "uppercase" } });
  const bankSubmit = el("button", { class: "btn btn--sm", type: "button" }, "Add bank account");

  let state = null;

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const [wdRes, bankRes] = await Promise.all([
      loadPage(() => api.withdrawals(), () => null),
      loadPage(() => api.bankAccounts(), () => null),
    ]);
    if (wdRes.source === "auth" || bankRes.source === "auth") { body.replaceChildren(authState()); return; }
    if (wdRes.source === "error") { body.replaceChildren(errorState(wdRes.error, { retry: load })); return; }

    const requests = wdRes.data?.requests || [];
    const config = wdRes.data?.config || {};
    const banks = bankRes.data?.accounts || [];
    const verified = banks.filter((b) => b.status === "verified");
    state = { requests, config, banks, verified };

    const pending = requests.filter((r) => r.status === "pending");
    const approved = requests.filter((r) => r.status === "approved");
    const paid = requests.filter((r) => r.status === "paid");

    statsRow.replaceChildren(
      stat({ label: "Pending", value: String(pending.length), meta: "awaiting review", source: wdRes.source, accent: true }),
      stat({ label: "Approved", value: String(approved.length), meta: config.payouts_enabled ? "awaiting payout" : "payout provider missing", source: wdRes.source }),
      stat({ label: "Paid", value: String(paid.length), meta: "provider-confirmed only", source: wdRes.source }),
      stat({ label: "Verified banks", value: String(verified.length), meta: `${banks.length} on file` }),
    );

    bankSelect.replaceChildren(
      ...(verified.length
        ? verified.map((b) => el("option", { value: String(b.id) }, `${b.holder_name} · ••••${b.account_last4}`))
        : [el("option", { value: "" }, "No verified bank account")]),
    );

    body.replaceChildren(
      actionStatus,
      !config.enabled
        ? notice(el("span", {}, el("b", {}, "Withdrawals are disabled. "), "Enabling them requires a licensed entity, a compliance review, verified bank accounts and a payout provider. Requests cannot be created until an operator enables the module."), "warn")
        : !config.payout_provider_configured || !config.payouts_enabled
          ? notice(el("span", {}, el("b", {}, "Payouts are not configured. "), "Requests can be reviewed but cannot be settled; no payout is ever marked successful without a provider reference."), "warn")
          : notice(el("span", {}, el("b", {}, "Payouts configured. "), "Maker-checker approval applies: the administrator who approves a request cannot also settle it."), "info"),
      config.fee_paise ? notice(el("span", {}, `A fee of ${inrPaise(config.fee_paise)} applies. Limits: ${inrPaise(config.min_paise)} – ${inrPaise(config.max_paise)}.`), "info") : null,
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Request a withdrawal",
            subtitle: "Only a verified bank account can receive funds, and only from your wallet balance.",
            body: el("div", { class: "stack", style: { gap: "10px" } },
              el("label", { class: "xs muted", for: "wd-bank" }, "Bank account"),
              bankSelect,
              el("label", { class: "xs muted", for: "wd-amount" }, "Amount"),
              amountInput,
              submit,
              el("div", { class: "xs dim" }, "Funds are held in the ledger immediately, so the same balance cannot be requested twice."),
            ),
          }),
          card({
            title: "Bank accounts",
            subtitle: "Only the last four digits are stored. Verification is manual in this build.",
            body: el("div", { class: "stack", style: { gap: "10px" } },
              banks.length
                ? el("div", { class: "stack", style: { gap: "6px" } },
                    ...banks.map((b) => el("div", { class: "row-between", style: { padding: "8px 0", borderBottom: "1px solid var(--line-soft)" } },
                      el("div", {},
                        el("div", { class: "small strong" }, b.holder_name),
                        el("div", { class: "xs muted" }, `${b.ifsc} · ••••${b.account_last4}`),
                      ),
                      badgeFor(BANK_STATUS, b.status),
                    )),
                  )
                : el("p", { class: "small muted" }, "No bank account on file."),
              el("div", { class: "divider" }),
              holderInput, last4Input, ifscInput, bankSubmit,
            ),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Withdrawal history",
            source: wdRes.source,
            flush: true,
            body: requests.length
              ? table({
                  columns: [
                    { label: "Requested", render: (r) => el("span", { class: "small muted" }, dateTime(r.requested_at)) },
                    { label: "Amount", align: "right", render: (r) => el("span", { class: "mono" }, inrPaise(r.amount_paise)) },
                    { label: "Fee", align: "right", render: (r) => el("span", { class: "mono" }, inrPaise(r.fee_paise)) },
                    { label: "Status", render: (r) => badgeFor(WITHDRAWAL_STATUS, r.status) },
                    {
                      label: "",
                      align: "right",
                      render: (r) => r.status === "pending"
                        ? el("button", {
                            class: "btn btn--sm btn--ghost", type: "button",
                            onclick: async (event) => {
                              if (!confirm("Cancel this withdrawal request? The held amount returns to your wallet.")) return;
                              event.currentTarget.disabled = true;
                              try {
                                await api.cancelWithdrawal(r.id);
                                actionStatus.replaceChildren(notice(el("span", {}, "Request cancelled and hold released."), "info"));
                                await load();
                              } catch (err) {
                                actionStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Cancel failed."), "warn"));
                              }
                            },
                          }, "Cancel")
                        : el("span", { class: "xs muted" }, r.provider_ref || ""),
                    },
                  ],
                  rows: requests,
                })
              : emptyState({ title: "No withdrawal requests", text: "Requests appear here after the module is enabled and you submit one.", iconName: "download" }),
          }),
        ),
      ),
    );
  }

  submit.addEventListener("click", async () => {
    if (!state) return;
    const rupees = Number(amountInput.value);
    const bankId = Number(bankSelect.value);
    if (!Number.isFinite(rupees) || rupees <= 0) {
      actionStatus.replaceChildren(notice(el("span", {}, "Enter a positive amount."), "warn"));
      return;
    }
    if (!bankId) {
      actionStatus.replaceChildren(notice(el("span", {}, "Add and verify a bank account first."), "warn"));
      return;
    }
    const paise = Math.round(rupees * 100);
    const key = (crypto.randomUUID && crypto.randomUUID()) || `wd-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    submit.disabled = true;
    try {
      await api.createWithdrawal(paise, bankId, key);
      amountInput.value = "";
      actionStatus.replaceChildren(notice(el("span", {}, "Withdrawal requested and the amount is now held."), "info"));
      await load();
    } catch (err) {
      actionStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Request failed."), "warn"));
    } finally {
      submit.disabled = false;
    }
  });

  bankSubmit.addEventListener("click", async () => {
    if (!holderInput.value.trim() || last4Input.value.trim().length !== 4 || ifscInput.value.trim().length !== 11) {
      actionStatus.replaceChildren(notice(el("span", {}, "Enter the holder name, the last four digits and an 11-character IFSC."), "warn"));
      return;
    }
    bankSubmit.disabled = true;
    try {
      await api.addBankAccount(holderInput.value.trim(), last4Input.value.trim(), ifscInput.value.trim().toUpperCase());
      holderInput.value = ""; last4Input.value = ""; ifscInput.value = "";
      actionStatus.replaceChildren(notice(el("span", {}, "Bank account added. It stays unverified until an administrator verifies it."), "info"));
      await load();
    } catch (err) {
      actionStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Could not add the bank account."), "warn"));
    } finally {
      bankSubmit.disabled = false;
    }
  });

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Withdrawals",
      description: "Request, review and settle wallet balances. Payouts stay blocked without a provider.",
      actions: [badge("Maker-checker", "info")],
    }),
    statsRow,
    body,
  );
}
