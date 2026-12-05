/*
 * API client for the existing FastAPI service.
 *
 * Contract verified from the repository (app/api/*): no endpoint here is invented.
 * Every call is read-only unless explicitly named POST, and the UI gates writes
 * behind a "Stage 3" confirmation state.
 */
export const API_BASE = "/api";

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
      headers: { Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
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
  /* --- authentication (existing endpoints) --- */
  login: (password) => request("/auth/login", { method: "POST", body: { password } }),
  logout: () => request("/auth/logout", { method: "POST" }),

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
  closePosition: (id) => request(`/portfolio/positions/${id}/close`, { method: "POST" }),
  tradeHistory: (limit = 100) => request(`/portfolio/history?limit=${limit}`),

  /* --- shadow ledger (existing read-only endpoint) --- */
  shadowLedger: (limit = 200) => request(`/shadow-ledger/?limit=${limit}`),

  /* --- backtesting (existing read-only listing endpoints) --- */
  backtestRuns: (limit = 20) => request(`/backtest/runs?limit=${limit}`),
  backtestRun: (id) => request(`/backtest/runs/${id}`),
  analyticsPerformance: () => request("/analytics/performance"),
};

/* Documented-but-missing endpoints, surfaced in the UI instead of faked. */
export const UNAVAILABLE_ENDPOINTS = [
  { path: "GET /api/auth/me", why: "No session-identity endpoint; dashboard confirms the session by calling a protected endpoint." },
  { path: "POST /api/auth/register", why: "Single-password auth only — no user table, no per-user portfolio." },
  { path: "POST /api/auth/forgot-password", why: "No email delivery, token store or reset flow exists." },
  { path: "GET /api/market/candles/{symbol}", why: "Candles exist only inside the price cache/backtest engine, not as a chart API." },
  { path: "GET /api/indicators/{symbol}", why: "Indicators are computed inside the scan, not exposed per symbol." },
  { path: "GET /api/watchlist", why: "The watchlist is static server config, not a user-owned list." },
  { path: "GET /api/strategies", why: "Strategies are code (six rules), not a database-backed catalogue." },
  { path: "GET /api/notifications", why: "Notification module not implemented yet." },
];
