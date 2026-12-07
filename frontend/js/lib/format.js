/* Number, currency, date and label formatting. Unknown values are explicit, never faked. */

export const EM_DASH = "—";

export function isNum(v) { return typeof v === "number" && Number.isFinite(v); }

export function inr(value, { compact = false, decimals = 2 } = {}) {
  if (!isNum(value)) return EM_DASH;
  if (compact) return "₹" + compactNumber(value);
  return "₹" + value.toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

/** Integer paise -> ₹ string. Financial values are never floats upstream. */
export function inrPaise(paise) {
  if (typeof paise !== "number" || !Number.isFinite(paise)) return EM_DASH;
  return "₹" + (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function num(value, decimals = 2) {
  if (!isNum(value)) return EM_DASH;
  return value.toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

export function compactNumber(value) {
  if (!isNum(value)) return EM_DASH;
  const abs = Math.abs(value);
  if (abs >= 1e7) return (value / 1e7).toFixed(2) + " Cr";
  if (abs >= 1e5) return (value / 1e5).toFixed(2) + " L";
  if (abs >= 1e3) return (value / 1e3).toFixed(1) + " K";
  return value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

export function pct(value, decimals = 2) {
  if (!isNum(value)) return EM_DASH;
  return `${value > 0 ? "+" : ""}${value.toFixed(decimals)}%`;
}

export function signedInr(value, decimals = 2) {
  if (!isNum(value)) return EM_DASH;
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}₹${Math.abs(value).toLocaleString("en-IN", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals,
  })}`;
}

export function tone(value) {
  if (!isNum(value)) return "muted";
  return value > 0 ? "pos" : value < 0 ? "neg" : "muted";
}

export function dateTime(iso, { withSeconds = false, timeZone = "Asia/Kolkata" } = {}) {
  if (!iso) return EM_DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return EM_DASH;
  return d.toLocaleString("en-IN", {
    timeZone, day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", ...(withSeconds ? { second: "2-digit" } : {}),
    hour12: false,
  }) + " IST";
}

export function timeOnly(iso) {
  if (!iso) return EM_DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return EM_DASH;
  return d.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });
}

export function dateOnly(iso) {
  if (!iso) return EM_DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return EM_DASH;
  return d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric" });
}

export function relativeTime(iso) {
  if (!iso) return EM_DASH;
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return EM_DASH;
  const mins = Math.round((Date.now() - then) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.round(hrs / 24)}d ago`;
}

export function agoFrom(iso) {
  if (!iso) return "no timestamp";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (!Number.isFinite(mins)) return "no timestamp";
  if (mins < 1) return "updated moments ago";
  if (mins < 60) return `updated ${mins} min ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `updated ${hrs} h ago`;
  return `updated ${Math.round(hrs / 24)} d ago`;
}

export function riskReward(entry, stop, target) {
  if (!isNum(entry) || !isNum(stop) || !isNum(target)) return null;
  const risk = entry - stop;
  if (risk <= 0) return null;
  return (target - entry) / risk;
}

export function prettyRuleId(id) {
  const map = {
    RULE_VWAP: "VWAP cross & hold",
    RULE_ATR_BREAKOUT: "ATR breakout",
    RULE_VOLUME: "Volume spike",
    RULE_MARKET_TREND: "Nifty gatekeeper",
    RULE_RSI: "RSI momentum",
    RULE_SECTOR: "Sector correlation",
  };
  return map[id] || (id || "").replace(/^RULE_/, "").replace(/_/g, " ").toLowerCase();
}

export function titleCase(s) {
  return String(s || "").toLowerCase().replace(/(^|\s|_)\S/g, (m) => m.toUpperCase()).replace(/_/g, " ");
}

export function initials(name) {
  return String(name || "JY").trim().split(/\s+/).slice(0, 2).map((p) => p[0]).join("").toUpperCase();
}
