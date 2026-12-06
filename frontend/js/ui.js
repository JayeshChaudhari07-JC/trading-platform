/* Shared presentational components. Every surface declares its data source. */
import { el, icon } from "./lib/dom.js";
import { EM_DASH, inr, num, pct, dateTime, timeOnly, riskReward, tone, prettyRuleId } from "./lib/format.js";

export { el, icon };

export function dataTag(source) {
  if (source === "live") return el("span", { class: "ds ds--live", title: "Values returned by the trading backend API" }, "Live API");
  if (source === "demo") return el("span", { class: "ds ds--demo", title: "Illustrative fixture — not market data" }, "Demo data");
  return el("span", { class: "ds ds--off" }, "Not connected");
}

export function badge(text, variant = "", extra = {}) {
  return el("span", { class: `badge ${variant ? "badge--" + variant : ""} ${extra.dot ? "badge--dot" : ""}`, ...extra }, text);
}

export function pageHead({ title, description, actions = [], crumb = null }) {
  return el("div", { class: "content__head" },
    el("div", {},
      crumb ? el("nav", { class: "breadcrumb" }, ...crumb) : null,
      el("h1", {}, title),
      description ? el("p", {}, description) : null,
    ),
    actions.length ? el("div", { class: "content__actions" }, ...actions) : null,
  );
}

export function sectionHead({ kicker, title, description, aside = null, wide = false }) {
  const copy = el("div", {},
    kicker ? el("div", { class: "kicker" }, kicker) : null,
    el("h2", {}, title),
    description ? el("p", {}, description) : null,
  );
  return el("div", { class: `section__head ${wide ? "section__head--wide" : ""}` }, copy, aside);
}

export function card({ title, subtitle, source, actions = [], body, foot, flush = false, className = "" }) {
  const head = (title || subtitle || source || actions.length)
    ? el("div", { class: "card__head" },
        el("div", {},
          el("div", { class: "row", style: { gap: "8px" } },
            title ? el("div", { class: "card__title" }, title) : null,
            source ? dataTag(source) : null,
          ),
          subtitle ? el("div", { class: "card__sub" }, subtitle) : null,
        ),
        actions.length ? el("div", { class: "row", style: { gap: "6px" } }, ...actions) : null,
      )
    : null;
  return el("section", { class: `card ${flush ? "card--flush" : ""} ${className}` },
    head,
    el("div", { class: "card__body" }, body),
    foot ? el("div", { class: "card__foot" }, foot) : null,
  );
}

export function stat({ label, value, meta, source, accent = false, trend = null }) {
  return el("div", { class: `stat ${accent ? "stat--accent" : ""}` },
    el("div", { class: "row-between" },
      el("span", { class: "stat__label" }, label),
      source ? dataTag(source) : null,
    ),
    el("div", { class: "stat__value" }, value),
    meta ? el("div", { class: `stat__meta ${trend ? tone(trend) : ""}` }, ...(Array.isArray(meta) ? meta : [meta])) : null,
  );
}

export function notice(text, variant = "info", iconName = null) {
  const ic = variant === "warn" ? "alert" : iconName || "info";
  return el("div", { class: `notice ${variant === "warn" ? "notice--warn" : variant === "info" ? "notice--info" : ""}`, role: variant === "warn" ? "status" : undefined },
    icon(ic), el("div", { class: "grow" }, text));
}

export function emptyState({ title, text, action = null, iconName = "search" }) {
  return el("div", { class: "empty" },
    el("div", { class: "empty__icon" }, icon(iconName)),
    el("p", { class: "empty__title" }, title),
    text ? el("p", { class: "empty__text" }, text) : null,
    action ? el("div", { style: { marginTop: "10px" } }, action) : null,
  );
}

export function errorState(message, { retry = null } = {}) {
  return el("div", { class: "empty", role: "alert" },
    el("div", { class: "empty__icon" }, icon("wifiOff")),
    el("p", { class: "empty__title" }, "Backend unavailable"),
    el("p", { class: "empty__text" }, message || "The trading API could not be reached."),
    retry ? el("div", { style: { marginTop: "10px" } }, el("button", { class: "btn btn--sm", onclick: retry }, icon("refresh"), "Retry")) : null,
  );
}

export function authState() {
  return el("div", { class: "empty", role: "status" },
    el("div", { class: "empty__icon" }, icon("lock")),
    el("p", { class: "empty__title" }, "Sign in to load live data"),
    el("p", { class: "empty__text" }, "This view is protected by the platform session. Sign in with your dashboard password, or continue browsing the labelled demo preview."),
    el("div", { class: "row", style: { marginTop: "12px" } },
      el("a", { class: "btn btn--primary btn--sm", href: "/login" }, "Sign in"),
      el("a", { class: "btn btn--sm", href: "/features" }, "See features"),
    ),
  );
}

export function skeletonList(rows = 3) {
  return el("div", { class: "stack", "aria-busy": "true" },
    ...Array.from({ length: rows }, () => el("div", { class: "skeleton skeleton--block" })));
}

export function tabs(items, { active = items[0].id, onChange = null } = {}) {
  const bar = el("div", { class: "tabs", role: "tablist" });
  let current = active;
  const buttons = items.map((item) => {
    const btn = el("button", {
      class: "tab", role: "tab", type: "button",
      "aria-selected": String(item.id === active),
      onclick: () => {
        current = item.id;
        buttons.forEach((b) => b.setAttribute("aria-selected", String(b === btn)));
        bar.dispatchEvent(new CustomEvent("tabchange", { detail: item.id }));
        if (onChange) onChange(item.id);
      },
    }, item.label, item.count != null ? el("span", { class: "nav-item__count", style: { marginLeft: "7px" } }, item.count) : null);
    return btn;
  });
  buttons.forEach((b) => bar.append(b));
  bar.value = () => current;
  return bar;
}

export function segmented(options, { active, onChange }) {
  const wrap = el("div", { class: "segmented", role: "group" });
  options.forEach((opt) => {
    wrap.append(el("button", {
      type: "button", class: opt.id === active ? "is-active" : "",
      onclick: (e) => {
        wrap.querySelectorAll("button").forEach((b) => b.classList.remove("is-active"));
        e.currentTarget.classList.add("is-active");
        if (onChange) onChange(opt.id);
      },
    }, opt.label));
  });
  return wrap;
}

export function table({ columns, rows, empty = "No records", compact = false }) {
  if (!rows || !rows.length) return emptyState({ title: empty, text: "Records will appear here once the backend returns them." });
  return el("div", { class: "table-wrap" },
    el("table", { class: `table ${compact ? "table--compact" : ""}` },
      el("thead", {}, el("tr", {}, ...columns.map((c) => el("th", { class: c.align === "right" ? "tright" : "" }, c.label)))),
      el("tbody", {}, ...rows.map((row) => el("tr", {}, ...columns.map((c) => {
        const value = c.render ? c.render(row) : row[c.key];
        return el("td", { class: `${c.align === "right" ? "tright" : ""} ${c.mono === false ? "" : c.mono ? "tnum" : ""}` },
          value == null || value === "" ? EM_DASH : value);
      })))),
    ),
  );
}

export function kv(pairs) {
  return el("dl", { class: "kv" }, ...pairs.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v ?? EM_DASH)]));
}

export function ruleChips(rules = [], total = 6) {
  const ids = ["RULE_VWAP", "RULE_ATR_BREAKOUT", "RULE_VOLUME", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"];
  const set = new Set(rules || []);
  return el("div", { class: "rule-chips" },
    ...ids.slice(0, total).map((id) => el("span", {
      class: `chip ${set.has(id) ? "chip--pass" : "chip--fail"}`,
      title: prettyRuleId(id),
    }, set.has(id) ? "✓" : "✕", prettyRuleId(id))));
}

export function statusBadge(status) {
  const map = {
    OPEN: ["Open", "info"],
    TARGET_HIT: ["Target hit", "success"],
    SL_HIT: ["Stop hit", "danger"],
    STOP_HIT: ["Stop hit", "danger"],
    EOD_EXIT: ["EOD square-off", "warn"],
    EOD_SQUARE_OFF: ["EOD square-off", "warn"],
    MANUALLY_CLOSED: ["Manual close", ""],
    COMPLETE: ["Completed", "success"],
    COMPLETED: ["Completed", "success"],
    RUNNING: ["Running", "info"],
    FAILED: ["Failed", "danger"],
    INSTITUTIONAL: ["Institutional", "success"],
    DEVELOPING: ["Developing", "warn"],
    WEAK: ["Weak", ""],
    NO_DATA: ["No data", ""],
    CLOSED: ["Closed", ""],
  };
  const [label, variant] = map[status] || [status || "Unknown", ""];
  return badge(label, variant, { dot: status === "OPEN" || status === "RUNNING" });
}

export function sideBadge(side) {
  const s = (side || "NO TRADE").toUpperCase();
  if (s === "BUY") return el("span", { class: "signal__side signal__side--buy" }, "BUY");
  if (s === "SELL") return el("span", { class: "signal__side signal__side--sell" }, "SELL");
  return el("span", { class: "signal__side signal__side--none" }, "NO TRADE");
}

export function scoreBar(score) {
  const val = Number.isFinite(score) ? score : null;
  return el("div", { class: "score", title: "Setup strength score — a weighted heuristic, not a probability of success" },
    el("span", { class: "stat__label", style: { fontSize: "10px" } }, "Setup"),
    el("div", { class: "score__bar" }, el("i", { style: { width: `${val ?? 0}%` } })),
    el("b", {}, val == null ? EM_DASH : String(val)),
  );
}

export function signalCard(sig, { source, onOpen = null, demo = false } = {}) {
  const rr = riskReward(sig.entry_price, sig.stop_loss, sig.target);
  const developing = (sig.tier || "").toUpperCase() === "DEVELOPING";
  const noTrade = (sig.signal_type || "BUY").toUpperCase() === "NO TRADE";

  const priceCell = (label, value) => el("div", { class: "signal__price" },
    el("span", {}, label),
    el("b", {}, Number.isFinite(value) ? inr(value) : EM_DASH),
  );

  return el("article", { class: `signal ${developing ? "signal--developing" : ""} ${noTrade ? "signal--notrade" : ""}` },
    el("div", { class: "signal__top" },
      el("div", {},
        el("div", { class: "signal__sym" }, (sig.symbol || "").replace(/\.NS$/, ""), el("small", {}, sig.asset_type || "")),
        el("div", { class: "signal__meta", style: { marginTop: "4px" } },
          el("span", {}, (sig.tier || "INSTITUTIONAL").toLowerCase()),
          sig.mtf_confirmed != null ? el("span", {}, "MTF ", el("b", {}, sig.mtf_confirmed ? "confirmed" : "unconfirmed")) : null,
        ),
      ),
      el("div", { class: "stack", style: { alignItems: "flex-end", gap: "5px" } },
        sideBadge(sig.signal_type),
        dataTag(source),
      ),
    ),
    el("div", { class: "signal__prices" },
      priceCell("Entry", sig.entry_price),
      priceCell("Stop", sig.stop_loss),
      priceCell("Target", sig.target),
    ),
    el("div", { class: "signal__meta" },
      el("span", {}, "R:R ", el("b", {}, rr ? rr.toFixed(2) + ":1" : EM_DASH)),
      el("span", {}, "15m"),
      el("span", {}, "ATR ", el("b", {}, Number.isFinite(sig.atr_value) ? sig.atr_value.toFixed(2) : EM_DASH)),
      el("span", {}, "RSI ", el("b", {}, Number.isFinite(sig.rsi_value) ? sig.rsi_value.toFixed(1) : EM_DASH)),
      el("span", {}, "Vol ", el("b", {}, Number.isFinite(sig.volume_ratio) ? sig.volume_ratio.toFixed(2) + "x" : EM_DASH)),
    ),
    el("div", { class: "signal__rules", "aria-label": `${sig.rules_passed_count ?? sig.rules_passed?.length ?? 0} of 6 rules passed` },
      ...Array.from({ length: 6 }, (_, i) => el("span", {
        class: `rule-dot ${i < (sig.rules_passed_count ?? sig.rules_passed?.length ?? 0) ? "is-pass" : ""}`,
      })),
    ),
    el("div", { class: "signal__foot" },
      scoreBar(sig.strength_score),
      el("span", { class: "small dim", title: dateTime(sig.generated_at) }, timeOnly(sig.generated_at), " IST"),
      onOpen ? el("button", { class: "btn btn--sm btn--ghost", onclick: () => onOpen(sig) }, "Details", icon("chevronRight")) : null,
    ),
    demo ? el("div", { class: "xs dim" }, "Illustrative fixture — not a live signal.") : null,
  );
}

export function loadingRows(n = 3) { return skeletonList(n); }

export function numCell(v, decimals = 2) { return el("span", { class: "mono" }, num(v, decimals)); }
export function moneyCell(v) { return el("span", { class: "mono" }, inr(v)); }
export function pnlCell(v) {
  if (v == null) return el("span", { class: "mono dim" }, EM_DASH);
  return el("span", { class: `mono ${tone(v)}` }, `${v > 0 ? "+" : v < 0 ? "−" : ""}${inr(Math.abs(v))}`);
}
export function pctCell(v) {
  if (v == null) return el("span", { class: "mono dim" }, EM_DASH);
  return el("span", { class: `mono ${tone(v)}` }, pct(v));
}
