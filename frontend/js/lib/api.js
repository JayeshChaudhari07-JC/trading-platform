/*
 * API client for the existing FastAPI service.
 *
 * Contract verified from the repository (app/api/*): no endpoint here is invented.
 * Every call is read-only unless explicitly named POST, and the UI gates writes
 * behind a "Stage 3" confirmation state.
 */
export const API_BASE = "/api";

function readCookie(name) {
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const value = part.trim();
    if (value.startsWith(prefix)) return decodeURIComponent(value.slice(prefix.length));
  }
  return null;
}

/* Double-submit CSRF token: the signed cookie is readable by same-origin JS
   and must be echoed on every state-changing request. */
function csrfToken() {
  return readCookie("csrf_token");
}

export class ApiError extends Error {
  constructor(message, { status = 0, kind = "network" } = {}) {
    super(message);
    this.status = status;
    this.kind = kind; // network | auth | server | notfound | unsupported
  }
}

async function request(path, { method = "GET", body, timeout = 12000, signal } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  if (signal) signal.addEventListener("abort", () => controller.abort(), { once: true });
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method,
      headers: {
        Accept: "application/json",
        ...(body ? { "Content-Type": "application/json" } : {}),
        ...(method !== "GET" && csrfToken() ? { "X-CSRF-Token": csrfToken() } : {}),
      },
      credentials: "same-origin",
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    const text = await res.text();
    let data = null;
    if (text) { try { data = JSON.parse(text); } catch { data = null; } }
    const contentType = res.headers.get("content-type") || "";
    // A static host (or a proxy) can answer with the HTML shell; never treat that as data.
    if (res.ok && text && !contentType.includes("json") && data === null) {
      throw new ApiError("The API returned a non-JSON response — it is not served here", { kind: "network" });
    }
    if (!res.ok) {
      if (res.status === 401) throw new ApiError("Session required", { status: 401, kind: "auth" });
      if (res.status === 404) throw new ApiError(data?.detail || "Not found", { status: 404, kind: "notfound" });
      throw new ApiError(data?.detail || `Request failed (${res.status})`, { status: res.status, kind: "server" });
    }
    return data;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err.name === "AbortError") throw new ApiError("The backend did not respond in time", { kind: "network" });
    throw new ApiError("Cannot reach the trading backend", { kind: "network" });
  } finally {
    clearTimeout(timer);
  }
}

export const api = {
  /* --- authentication --- */
  login: (email, password) => request("/auth/login", { method: "POST", body: { email, password } }),
  register: (email, password, referralCode = null) =>
    request("/auth/register", { method: "POST", body: { email, password, referral_code: referralCode || null } }),
  logout: () => request("/auth/logout", { method: "POST" }),
  me: () => request("/auth/me"),
  forgotPassword: (email) => request("/auth/forgot-password", { method: "POST", body: { email } }),
  resetPassword: (token, newPassword) =>
    request("/auth/reset-password", { method: "POST", body: { token, new_password: newPassword } }),
  changePassword: (currentPassword, newPassword) =>
    request("/auth/change-password", { method: "POST", body: { current_password: currentPassword, new_password: newPassword } }),
  preferences: () => request("/auth/preferences"),
  updatePreferences: (preferences) =>
    request("/auth/preferences", { method: "PATCH", body: { preferences } }),

  /* --- administration (admin role only) --- */
  adminUsers: (limit = 100, offset = 0, search = "") => request(
    `/admin/users?limit=${limit}&offset=${offset}${search ? `&search=${encodeURIComponent(search)}` : ""}`
  ),
  adminUpdateUser: (id, payload) => request(`/admin/users/${id}`, { method: "PATCH", body: payload }),

  /* --- broker linking --- */
  brokerCatalog: () => request("/brokers/catalog"),
  brokerLinks: () => request("/brokers/links"),
  brokerStartLink: (brokerId) => request("/brokers/link/start", { method: "POST", body: { broker_id: brokerId } }),
  brokerLinkApiKey: (brokerId, apiKey, apiSecret) =>
    request("/brokers/link/api-key", { method: "POST", body: { broker_id: brokerId, api_key: apiKey, api_secret: apiSecret } }),
  brokerUnlink: (linkId) => request(`/brokers/${linkId}/link`, { method: "DELETE" }),
  brokerHealth: (linkId) => request(`/brokers/${linkId}/health`, { method: "POST" }),
  brokerTrades: () => request("/brokers/trades"),

  /* --- cashback, wallet, withdrawals --- */
  cashback: () => request("/cashback"),
  wallet: () => request("/wallet"),
  withdrawals: () => request("/withdrawals"),
  createWithdrawal: (amountPaise, bankAccountId, idempotencyKey) =>
    request("/withdrawals", { method: "POST", body: { amount_paise: amountPaise, bank_account_id: bankAccountId, idempotency_key: idempotencyKey } }),
  cancelWithdrawal: (id) => request(`/withdrawals/${id}/cancel`, { method: "POST" }),
  bankAccounts: () => request("/bank-accounts"),
  addBankAccount: (holderName, accountLast4, ifsc) =>
    request("/bank-accounts", { method: "POST", body: { holder_name: holderName, account_last4: accountLast4, ifsc } }),

  /* --- referrals and partners --- */
  referrals: () => request("/referrals"),
  partner: () => request("/partner"),
  applyPartner: (displayName) => request("/partner/apply", { method: "POST", body: { display_name: displayName || null } }),

  /* --- notifications --- */
  notifications: (unreadOnly = false) => request(`/notifications?unread_only=${unreadOnly ? "true" : "false"}`),
  notificationsUnread: () => request("/notifications/unread-count"),
  notificationRead: (id) => request(`/notifications/${id}/read`, { method: "POST" }),
  notificationsReadAll: () => request("/notifications/read-all", { method: "POST" }),

  /* --- admin: platform modules --- */
  adminOverview: () => request("/admin/overview"),
  adminBrokers: () => request("/admin/brokers"),
  adminUpdateBroker: (id, payload) => request(`/admin/brokers/${id}`, { method: "PATCH", body: payload }),
  adminCashback: (status = "") => request(`/admin/cashback${status ? `?status=${status}` : ""}`),
  adminCashbackReview: (id, decision, note = null) =>
    request(`/admin/cashback/${id}/review`, { method: "POST", body: { decision, note } }),
  adminCashbackCredit: (id) => request(`/admin/cashback/${id}/credit`, { method: "POST" }),
  adminWithdrawals: (status = "") => request(`/admin/withdrawals${status ? `?status=${status}` : ""}`),
  adminWithdrawalDecide: (id, decision, note = null) =>
    request(`/admin/withdrawals/${id}/decide`, { method: "POST", body: { decision, note } }),
  adminWithdrawalPaid: (id, providerRef) =>
    request(`/admin/withdrawals/${id}/paid`, { method: "POST", body: { provider_ref: providerRef } }),
  adminBankAccounts: () => request("/admin/bank-accounts"),
  adminVerifyBank: (id, verified, note = null) =>
    request(`/admin/bank-accounts/${id}/verify`, { method: "POST", body: { verified, note } }),
  adminReferrals: (status = "") => request(`/admin/referrals${status ? `?status=${status}` : ""}`),
  adminReviewReferral: (id, decision, note = null) =>
    request(`/admin/referrals/${id}/review`, { method: "POST", body: { decision, note } }),
  adminPartners: () => request("/admin/partners"),
  adminReviewPartner: (id, decision, commissionRateBps = null) =>
    request(`/admin/partners/${id}/review`, { method: "POST", body: { decision, commission_rate_bps: commissionRateBps } }),
  adminPartnerCommissions: (status = "") => request(`/admin/partner-commissions${status ? `?status=${status}` : ""}`),
  adminReviewCommission: (id, decision, note = null) =>
    request(`/admin/partner-commissions/${id}/review`, { method: "POST", body: { decision, note } }),
  adminAudit: (limit = 100, action = "") => request(`/admin/audit?limit=${limit}${action ? `&action=${encodeURIComponent(action)}` : ""}`),
  adminConfig: () => request("/admin/config"),
  adminUpdateConfig: (key, value) => request("/admin/config", { method: "PATCH", body: { key, value } }),
  adminReconciliation: () => request("/admin/reconciliation"),
  adminImportStatement: (payload) => request("/admin/reconciliation", { method: "POST", body: payload }),
  adminReconciliationDetail: (id) => request(`/admin/reconciliation/${id}`),
  adminCloseReconciliation: (id) => request(`/admin/reconciliation/${id}/close`, { method: "POST" }),

  /* --- signals (existing endpoints) --- */
  signals: () => request("/signals/"),
  signalHistory: (limit = 50) => request(`/signals/history?limit=${limit}`),
  marketStatus: () => request("/signals/market-status"),
  diagnostics: () => request("/signals/diagnostics"),
  scanNow: () => request("/signals/scan-now", { method: "POST", timeout: 90000 }),

  /* --- prices (existing endpoint) --- */
  prices: () => request("/prices/"),

  /* --- paper portfolio (existing endpoints) --- */
  portfolio: () => request("/portfolio/"),
  portfolioValuation: () => request("/portfolio/valuation"),
  portfolioExport: () => request("/portfolio/export"),
  portfolioReset: (confirmation) =>
    request("/portfolio/reset", { method: "POST", body: { confirmation } }),
  closePosition: (id) => request(`/portfolio/positions/${id}/close`, { method: "POST" }),
  tradeHistory: (limit = 100) => request(`/portfolio/history?limit=${limit}`),

  /* --- shadow ledger (existing read-only endpoint) --- */
  shadowLedger: (limit = 200) => request(`/shadow-ledger/?limit=${limit}`),

  /* --- backtesting (existing read-only listing endpoints) --- */
  backtestRuns: (limit = 20) => request(`/backtest/runs?limit=${limit}`),
  backtestRun: (id) => request(`/backtest/runs/${id}`),
  analyticsPerformance: () => request("/analytics/performance"),

  /* --- market data (new) --- */
  marketIntervals: () => request("/market/intervals"),
  marketCandles: (symbol, interval = "15m") => request(`/market/candles/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}`),
  marketQuote: (symbol, interval = "15m") => request(`/market/quote/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}`),

  /* --- indicators (new) --- */
  indicators: (symbol, interval = "15m") => request(`/indicators/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}`),

  /* --- watchlist (new) --- */
  watchlist: () => request("/watchlist/"),
  watchlistAdd: (symbol, notes = null) => request("/watchlist/", { method: "POST", body: { symbol, notes } }),
  watchlistRemove: (symbol) => request(`/watchlist/${encodeURIComponent(symbol)}`, { method: "DELETE" }),
  watchlistReorder: (ordered) => request("/watchlist/reorder", { method: "POST", body: { ordered_symbols: ordered } }),
  watchlistSearch: (symbol) => request(`/watchlist/search?symbol=${encodeURIComponent(symbol)}`),
  watchlistQuotes: () => request("/watchlist/quotes"),

  /* --- strategies (new) --- */
  strategies: () => request("/strategies/"),
  strategy: (id) => request(`/strategies/${encodeURIComponent(id)}`),

  /* --- alerts (new) --- */
  alerts: () => request("/alerts/"),
  alertCreate: (payload) => request("/alerts/", { method: "POST", body: payload }),
  alertUpdate: (id, payload) => request(`/alerts/${id}`, { method: "PATCH", body: payload }),
  alertDelete: (id) => request(`/alerts/${id}`, { method: "DELETE" }),
  alertToggle: (id) => request(`/alerts/${id}/toggle`, { method: "POST" }),
};

/* Documented-but-missing endpoints, surfaced in the UI instead of faked. */
export const UNAVAILABLE_ENDPOINTS = [
  { path: "POST /api/wallet/deposit", why: "Deposits and custody are disabled: no licensed entity or payment provider is configured." },
  { path: "POST /api/brokers/{id}/orders", why: "Order placement is not offered; the platform is paper-trading only." },
];
