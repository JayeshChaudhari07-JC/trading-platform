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
  register: (email, password) => request("/auth/register", { method: "POST", body: { email, password } }),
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
  adminUsers: (limit = 100, offset = 0) => request(`/admin/users?limit=${limit}&offset=${offset}`),
  adminUpdateUser: (id, payload) => request(`/admin/users/${id}`, { method: "PATCH", body: payload }),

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
  { path: "GET /api/notifications", why: "Notification delivery (email/push) not implemented; in-app alerts available via /api/alerts." },
];
