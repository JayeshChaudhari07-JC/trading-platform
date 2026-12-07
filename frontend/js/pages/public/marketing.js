import { el, icon } from "../../lib/dom.js";
import { badge, sectionHead, notice, table, pageHead, dataTag } from "../../ui.js";
import { demoSignals, demoScan } from "../../lib/demo.js";
import { inr, riskReward, timeOnly } from "../../lib/format.js";

/* ---------- shared ---------- */
function page({ crumb, title, lede, children }) {
  return el("div", {},
    el("div", { class: "container" },
      el("header", { class: "page-head" },
        el("nav", { class: "breadcrumb" }, el("a", { href: "/" }, "Home"), icon("chevronRight"), el("span", {}, title)),
        el("h1", {}, title),
        lede ? el("p", {}, lede) : null,
      ),
      children,
    ),
  );
}

function featureCards(items) {
  return el("div", { class: "grid grid--3" }, ...items.map((f) => el("article", { class: "feature" },
    el("div", { class: "feature__icon" }, icon(f.icon)),
    el("h3", {}, f.title),
    el("p", {}, f.text),
    f.meta ? el("div", { class: "feature__meta" }, badge(f.meta[0], f.meta[1] || "")) : null,
  )));
}

function cta(title, text, primary, secondary) {
  return el("div", { class: "cta-band", style: { marginTop: "var(--sp-8)" } },
    el("div", {}, el("h2", {}, title), el("p", {}, text)),
    el("div", { class: "row" },
      el("a", { class: "btn btn--primary", href: primary[1] }, primary[0], icon("arrowRight")),
      secondary ? el("a", { class: "btn", href: secondary[1] }, secondary[0]) : null,
    ),
  );
}

/* ---------- Features ---------- */
export function FeaturesPage() {
  return page({
    title: "Features",
    lede: "A complete intraday research workflow: scan, filter, audit, simulate and review. Each capability below maps to code that already exists in the backend.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-7)" } },
      featureCards([
        { icon: "layers", title: "Six-rule qualification", text: "VWAP cross-and-hold, volatility-adjusted breakout, relative volume, Nifty regime gate, RSI reclaim and sector confirmation must all pass.", meta: ["Engine · live", "success"] },
        { icon: "radar", title: "Universe scanning", text: "135 liquid F&O stocks plus 5 ETFs are fetched concurrently and evaluated every cycle during market hours.", meta: ["140 instruments", "success"] },
        { icon: "gauge", title: "Diagnostics per symbol", text: "Rules passed, rules failed, and the numeric reason — including for symbols that never became signals.", meta: ["Read-only API", "success"] },
        { icon: "flask", title: "Walk-forward backtests", text: "Replays the same evaluate_symbol() decision function over cached candles, then reports trades, win rate and drawdown.", meta: ["Reuses live engine", "success"] },
        { icon: "briefcase", title: "Paper execution", text: "ATR-based position sizing against a virtual capital pool, with atomic capital reservation and stop-first exit handling.", meta: ["Simulated only", "warn"] },
        { icon: "book2", title: "Shadow ledger", text: "An append-only replay record of what the scanner would have done, written by the scan cycle, exposed read-only.", meta: ["Immutable", "success"] },
        { icon: "chart", title: "Performance analytics", text: "Win rate, realised P&L, per-symbol and per-tier breakdowns derived strictly from closed paper positions.", meta: ["From history API", "success"] },
        { icon: "shield", title: "Session security", text: "Single-password access with a signed HttpOnly cookie, same-origin write checks and login rate limiting.", meta: ["Implemented", "success"] },
        { icon: "cpu", title: "No build step", text: "The terminal is served by the same FastAPI process as the API — no separate frontend deployment or CORS surface.", meta: ["Single service", "success"] },
      ]),
      el("div", { class: "card" },
        el("div", { class: "card__head" },
          el("div", {}, el("div", { class: "card__title" }, "Feature availability, stated plainly"),
            el("div", { class: "card__sub" }, "Multi-user accounts, broker linking and wallet features are not implemented in the current backend.")),
        ),
        table({
          compact: true,
          columns: [
            { label: "Capability", render: (r) => el("span", { class: "strong" }, r[0]) },
            { label: "Status", render: (r) => badge(r[1], r[2]) },
            { label: "Note", render: (r) => el("span", { class: "muted" }, r[3]) },
          ],
          rows: [
            ["Signal engine & tiers", "Available", "success", "Institutional and developing tiers computed every scan."],
            ["Diagnostics", "Available", "success", "Per-rule detail for all scanned symbols."],
            ["Paper portfolio", "Available", "success", "Separate paper portfolio per account."],
            ["Backtesting", "Available", "success", "Requires the price cache to be populated first."],
            ["Per-user accounts", "Available", "success", "Email + password sign-in with per-user portfolio, watchlist and alerts."],
            ["Live broker execution", "Not built", "warn", "No broker API integration exists."],
            ["Payments, wallet, payouts", "Not built", "warn", "No payment provider or ledger of real money."],
            ["Tick / depth data", "Not available", "danger", "Current source provides OHLCV candles only."],
          ],
        }),
      ),
    ),
  });
}

/* ---------- Trading indicators ---------- */
const INDICATOR_ROWS = [
  ["VWAP", "Session", "Volume-weighted average price from the session open; rule 1 requires a cross and a two-candle hold.", "Available", "success"],
  ["EMA 20", "Trend", "Exponential moving average used for the Nifty regime gate and sector confirmation.", "Available", "success"],
  ["SMA", "Trend", "Simple moving average for smoother trend context on the chart.", "Available", "success"],
  ["RSI 14", "Momentum", "Rule 5 looks for a dip below 45 followed by a reclaim of 50.", "Available", "success"],
  ["MACD", "Momentum", "Signal-line crossover and histogram, computed from closing prices.", "Available", "success"],
  ["ATR 14", "Volatility", "Drives the breakout threshold (0.25× ATR), stop distance and position size.", "Available", "success"],
  ["Volume ratio", "Participation", "Current volume versus the 10-period average; rule 3 requires 1.5×.", "Available", "success"],
  ["Support / resistance", "Structure", "Pivot-derived levels from prior session ranges.", "Available", "success"],
  ["Relative strength", "Cross-sectional", "Stock return versus its mapped sector proxy over the lookback window.", "Available", "success"],
  ["Volume profile", "Auction", "Requires per-price traded volume, which candle data cannot reconstruct.", "Needs tick data", "warn"],
  ["Footprint", "Order flow", "Requires bid/ask aggressor volume per price level.", "Needs tick data", "warn"],
  ["Delta", "Order flow", "Requires buy/sell aggressor split — not derivable from OHLCV.", "Needs tick data", "warn"],
  ["CVD", "Order flow", "Cumulative volume delta needs the same aggressor data as delta.", "Needs tick data", "warn"],
  ["Zone finder", "Structure", "Supply/demand zone detection over swing highs and lows.", "Design", "info"],
  ["Trendline finder", "Structure", "Automated trendline fitting across swing points.", "Design", "info"],
  ["Range finder", "Structure", "Consolidation-range detection for breakout context.", "Design", "info"],
];

export function IndicatorsPage() {
  return page({
    title: "Trading Indicators",
    lede: "Thirty indicators are shown across the platform; this is the honest availability map. Anything requiring order-flow data is marked as such rather than approximated from candles.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-6)" } },
      notice(el("span", {}, el("b", {}, "Why the distinction matters: "), "footprint, delta and CVD cannot be derived from OHLCV candles. Displaying a candle-based estimate as order flow would be fabrication, so those panels stay disabled until a tick or depth feed is licensed."), "warn"),
      el("div", { class: "card card--flush" },
        table({
          compact: true,
          columns: [
            { label: "Indicator", render: (r) => el("span", { class: "strong" }, r[0]) },
            { label: "Family" },
            { label: "How it is used", render: (r) => el("span", { class: "muted" }, r[2]) },
            { label: "Status", render: (r) => badge(r[3], r[4]) },
          ],
          rows: INDICATOR_ROWS.map((r, i) => ({ ...r, id: i, 0: r[0], 1: r[1], 2: r[2], 3: r[3], 4: r[4] })),
        }),
      ),
      el("div", { class: "grid grid--3" },
        el("div", { class: "card" }, el("div", { class: "card__title" }, "Computed where"), el("p", { class: "small muted", style: { marginTop: "8px" } }, "Indicators are calculated inside the scan pipeline in app/services/indicators.py and re-used by the backtester. They are not yet exposed as a per-symbol chart endpoint.")),
        el("div", { class: "card" }, el("div", { class: "card__title" }, "Data granularity"), el("p", { class: "small muted", style: { marginTop: "8px" } }, "The scanner operates on 15-minute candles. Intra-candle behaviour is not visible, so no indicator claims tick precision.")),
        el("div", { class: "card" }, el("div", { class: "card__title" }, "Licensed feeds"), el("p", { class: "small muted", style: { marginTop: "8px" } }, "Order-flow and full-depth indicators require a licensed exchange feed with redistribution rights — a commercial decision, not a code change.")),
      ),
      cta("See the indicators in context", "The terminal shows each indicator's value on every signal card, alongside the rule that consumed it.", ["Open terminal", "/login"], ["How signals work", "/ai-signals"]),
    ),
  });
}

/* ---------- AI signals ---------- */
export function AiSignalsPage() {
  const s = demoSignals[0];
  const rr = riskReward(s.entry_price, s.stop_loss, s.target);

  return page({
    title: "AI Signals",
    lede: "The engine is deterministic, not a neural network. Each signal is the intersection of six explicit rules — and the score attached to it is a heuristic, not a probability.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-6)" } },
      notice(el("span", {}, el("b", {}, "Terminology: "), "“AI Signals” is the product name for the rules engine. JAYU does not currently run a trained model, and the setup score is a weighted composite of rule strengths — not a calibrated win probability."), "warn"),

      el("div", { class: "dash-grid" },
        el("div", { class: "card" },
          el("div", { class: "card__head" },
            el("div", {}, el("div", { class: "card__title" }, "Signal anatomy")),
            dataTag("demo"),
          ),
          el("div", { class: "stack", style: { gap: "18px" } },
            el("div", { class: "row-between" },
              el("div", {},
                el("div", { class: "row" }, el("h3", {}, s.symbol.replace(".NS", "")), badge("BUY", "success"), badge("Institutional", "success")),
                el("div", { class: "small muted", style: { marginTop: "4px" } }, "15-minute · ", timeOnly(s.generated_at), " IST · ", s.asset_type),
              ),
              el("div", { class: "right" },
                el("div", { class: "stat__value stat__value--sm" }, inr(s.entry_price)),
                el("div", { class: "xs dim" }, "entry"),
              ),
            ),
            el("div", { class: "signal__prices" },
              ...[["Stop loss", s.stop_loss], ["Target", s.target], ["Risk / reward", null]].map(([label, value]) => el("div", { class: "signal__price" },
                el("span", {}, label),
                el("b", {}, value == null ? `${rr.toFixed(2)} : 1` : inr(value)),
              )),
            ),
            el("div", {},
              el("div", { class: "section__head", style: { marginBottom: "10px" } }, el("div", { class: "card__title" }, "Rule checklist")),
              el("div", { class: "stack", style: { gap: "6px" } },
                ...[
                  ["RULE_VWAP", "VWAP cross & hold", `Price crossed above VWAP at ${inr(s.vwap_value)} and held for two closed candles.`],
                  ["RULE_ATR_BREAKOUT", "ATR breakout", `Close cleared the prior 20-period high by more than 0.25 × ATR (${s.atr_value.toFixed(2)}).`],
                  ["RULE_VOLUME", "Relative volume", `Volume ran at ${s.volume_ratio.toFixed(2)}× the 10-period average against a 1.5× bar.`],
                  ["RULE_MARKET_TREND", "Nifty gatekeeper", "Nifty 50 is above its 15-minute 20-EMA, permitting long setups."],
                  ["RULE_RSI", "RSI reclaim", `RSI14 dipped below 45 then reclaimed 50 (last ${s.rsi_value.toFixed(1)}).`],
                  ["RULE_SECTOR", "Sector confirmation", `Mapped sector proxy ${s.sector_proxy.replace(".NS", "")} is above its own 20-EMA.`],
                ].map(([id, label, detail]) => el("div", { class: "diag-rule" },
                  el("b", { class: "pos" }, "✓ ", label),
                  el("span", { class: "muted" }, detail),
                )),
              ),
            ),
            el("div", { class: "small dim" }, "Composite setup score: ", el("b", { class: "mono", style: { color: "var(--text-2)" } }, String(s.strength_score)), " / 100 — a weighted heuristic, not a probability. Demo fixture."),
          ),
        ),
        el("div", { class: "stack" },
          el("div", { class: "card" },
            el("div", { class: "card__title" }, "Tiers"),
            el("div", { class: "stack", style: { marginTop: "12px", gap: "12px" } },
              tierRow("Institutional", "6 / 6 rules", "Persisted to signal history and broadcast over the websocket.", "success"),
              tierRow("Developing", "4–5 / 6 rules", "Shown dashed; persisted only when you open a paper position from it.", "warn"),
              tierRow("Weak", "< 4 / 6 rules", "Visible in diagnostics only — never presented as a tradeable signal.", ""),
              tierRow("No data", "—", "Insufficient closed candles for an evaluation.", ""),
            ),
          ),
          el("div", { class: "card" },
            el("div", { class: "card__title" }, "Latency & freshness"),
            el("dl", { class: "kv", style: { marginTop: "12px" } },
              el("dt", {}, "Timeframe"), el("dd", {}, "15 minutes"),
              el("dt", {}, "Scan interval"), el("dd", {}, "5 minutes"),
              el("dt", {}, "Signal window"), el("dd", {}, "09:15–15:15 IST"),
              el("dt", {}, "Data source"), el("dd", {}, "Unofficial Yahoo chart API"),
              el("dt", {}, "Order execution"), el("dd", {}, "None (paper only)"),
            ),
          ),
        ),
      ),
      cta("Read a live scan", "Sign in to see the current signal feed, developing setups and the full diagnostics table.", ["Open terminal", "/login"], ["View strategies", "/strategies"]),
    ),
  });
}

function tierRow(name, rules, text, variant) {
  return el("div", {},
    el("div", { class: "row", style: { marginBottom: "3px" } }, badge(name, variant), el("span", { class: "small mono dim" }, rules)),
    el("p", { class: "small muted" }, text),
  );
}

/* ---------- Strategies ---------- */
export function StrategiesPage() {
  const strategies = [
    { name: "Institutional momentum continuation", status: "Active", variant: "success", rules: "All six rules", text: "The primary long-only setup: a volume-backed break above prior structure while the index and sector agree.", horizon: "Intraday · 15m" },
    { name: "Developing near-miss watch", status: "Observation", variant: "warn", rules: "4–5 rules", text: "Not a signal. Tracked in diagnostics so a strengthening setup is visible before it qualifies.", horizon: "Intraday · 15m" },
    { name: "Sector rotation confirmation", status: "Active", variant: "success", rules: "Rule 6 emphasis", text: "Filters stock breakouts by whether the mapped sector ETF is above its own 20-EMA.", horizon: "Intraday" },
    { name: "Regime-gated long", status: "Active", variant: "success", rules: "Rule 4", text: "Suppresses every long setup while Nifty trades below its 20-EMA on the 15-minute chart.", horizon: "Intraday" },
    { name: "Gap-and-go", status: "Not implemented", variant: "", rules: "—", text: "Requires opening-auction data and a pre-open feed that are not part of the current data source.", horizon: "Open" },
    { name: "Mean reversion to VWAP", status: "Not implemented", variant: "", rules: "—", text: "The current engine is breakout-oriented; a reversion strategy needs a separate rule set and its own backtests.", horizon: "Intraday" },
  ];

  return page({
    title: "Strategies",
    lede: "Strategies are code, not a marketplace of promises. Two are active, two exist as documented design, and everything is measured by the same walk-forward harness.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-6)" } },
      el("div", { class: "grid grid--3" }, ...strategies.map((s) => el("article", { class: "feature" },
        el("div", { class: "row-between" }, el("h3", {}, s.name), badge(s.status, s.variant)),
        el("p", {}, s.text),
        el("div", { class: "feature__meta row-between" },
          el("span", { class: "xs dim" }, s.rules),
          el("span", { class: "xs dim" }, s.horizon),
        ),
      ))),
      notice(el("span", {}, el("b", {}, "Long-only by design: "), "the engine produces BUY or no-trade. Short setups are not generated, so the UI never shows a SELL signal it cannot justify.")),
      el("div", { class: "card" },
        el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "How new strategies get added"),
          el("div", { class: "card__sub" }, "The same path every rule took: hypothesis, unit test, backtest, shadow period, then live scan."))),
        el("div", { class: "steps" },
          step("Hypothesis", "Write the condition in plain language with explicit numeric thresholds."),
          step("Golden test", "Craft pass and fail candles; assert the rule fires only when it should."),
          step("Backtest", "Replay over cached history with the real engine, not a simplified replica."),
          step("Shadow", "Run alongside live scans and compare outcomes before promoting it."),
        ),
      ),
      cta("Explore strategy performance", "The backtesting view lists completed runs with win rate, profit factor and drawdown.", ["Open backtesting", "/login"], ["Read diagnostics", "/trading-indicators"]),
    ),
  });
}

function step(t, p) { return el("div", { class: "step" }, el("h4", {}, t), el("p", {}, p)); }

/* ---------- Market scanner ---------- */
export function ScannerPage() {
  const rows = [...demoScan.signals, ...demoScan.developing_signals].map((s, i) => ({
    ...s,
    rulesLabel: `${s.rules_passed_count ?? s.rules_passed.length} / 6`,
    rr: riskReward(s.entry_price, s.stop_loss, s.target),
    block: s.rules_passed_count === 6 ? "All conditions satisfied" : "Volume below 1.5× average",
    id: i,
  }));

  return page({
    title: "Market Scanner",
    lede: "One pass over the universe, ranked by how close each symbol came to qualifying. The public preview uses labelled fixtures; the terminal reads the live scan.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-5)" } },
      el("div", { class: "row-between wrap" },
        el("div", { class: "row" }, badge("Bullish regime", "success", { dot: true }), el("span", { class: "small dim" }, "140 instruments · 15-minute candles")),
        el("div", { class: "row" }, dataTag("demo"), el("a", { class: "btn btn--sm", href: "/login" }, "Open live scanner", icon("arrowRight"))),
      ),
      el("div", { class: "card card--flush" },
        table({
          compact: true,
          columns: [
            { label: "Symbol", render: (r) => el("span", { class: "sym" }, r.symbol.replace(".NS", ""), el("small", {}, r.asset_type)) },
            { label: "Tier", render: (r) => badge(r.tier === "INSTITUTIONAL" ? "Institutional" : r.tier === "DEVELOPING" ? "Developing" : "Weak", r.tier === "INSTITUTIONAL" ? "success" : r.tier === "DEVELOPING" ? "warn" : "") },
            { label: "Rules", render: (r) => el("span", { class: "mono" }, r.rulesLabel) },
            { label: "Entry", align: "right", render: (r) => el("span", { class: "mono" }, inr(r.entry_price)) },
            { label: "R:R", align: "right", render: (r) => el("span", { class: "mono" }, r.rr ? r.rr.toFixed(2) : "—") },
            { label: "Blocking condition", render: (r) => el("span", { class: "small muted" }, r.block) },
          ],
          rows,
        }),
      ),
      el("div", { class: "grid grid--3" },
        el("div", { class: "card" }, el("div", { class: "card__title" }, "Filters"), el("p", { class: "small muted", style: { marginTop: "8px" } }, "By tier, rule, sector proxy, asset type and time window. The live scanner exposes the same dimensions per symbol.")),
        el("div", { class: "card" }, el("div", { class: "card__title" }, "Freshness"), el("p", { class: "small muted", style: { marginTop: "8px" } }, "Each scan carries a timestamp; the terminal shows when the last full scan completed and warns if it is stale.")),
        el("div", { class: "card" }, el("div", { class: "card__title" }, "Export"), el("p", { class: "small muted", style: { marginTop: "8px" } }, "The scan and diagnostics endpoints return JSON; CSV export is a frontend enhancement planned for a later stage.")),
      ),
      cta("Run the live scanner", "Sign in to trigger a scan and inspect every symbol's per-rule outcome.", ["Open terminal", "/login"], ["See indicators", "/trading-indicators"]),
    ),
  });
}

/* ---------- Pricing ---------- */
export function PricingPage() {
  return page({
    title: "Pricing",
    lede: "No plans are configured yet. Rather than publish invented tiers, this page shows exactly what must be decided before pricing can be real.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-6)" } },
      notice(el("span", {}, el("b", {}, "Pricing is not live. "), "There is no subscription table, payment provider, invoice record or entitlement check in the backend. Any price shown here would be fictional, so none is shown."), "warn"),
      el("div", { class: "plan-grid" },
        plan("Research", "Paper trading, diagnostics, backtesting", ["Six-rule signal feed", "Per-symbol diagnostics", "Paper portfolio & shadow ledger", "Walk-forward backtesting", "Single-password access"], null, false),
        plan("Desk", "Multi-user workspace — not built", ["Per-user accounts & portfolios", "Broker account linking", "Team roles and permissions", "Priority scan scheduling", "Exports and API keys"], null, true),
        plan("Data", "Licensed market data — requires a contract", ["Exchange-licensed feed", "Tick / depth order flow", "Redistribution rights", "SLA and support", "Audit trail for compliance"], null, false),
      ),
      el("div", { class: "card" },
        el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "What must be true before a price can be published"))),
        table({
          compact: true,
          columns: [
            { label: "Prerequisite", render: (r) => el("span", { class: "strong" }, r[0]) },
            { label: "Owner", render: (r) => el("span", { class: "muted" }, r[1]) },
            { label: "Status", render: (r) => badge(r[2], r[3]) },
          ],
          rows: [
            ["Market-data licence with redistribution rights", "Owner / legal", "Undecided", "warn"],
            ["SEBI classification of the service", "Owner / legal", "Undecided", "warn"],
            ["Payment provider and tax handling", "Owner", "Not started", "warn"],
            ["Entitlement model (per user, per seat)", "Engineering", "Not started", "warn"],
            ["Support and refund policy", "Owner", "Not started", "warn"],
          ],
        }),
      ),
      cta("Use the platform while it is in research mode", "The terminal is fully usable for paper trading today; nothing is paywalled.", ["Open terminal", "/login"], ["Read the risk disclosure", "/risk-disclosure"]),
    ),
  });
}

function plan(name, tagline, features, price, focus) {
  return el("div", { class: `plan ${focus ? "plan--focus" : ""}` },
    el("div", { class: "row-between" }, el("span", { class: "plan__name" }, name), focus ? badge("Planned", "info") : null),
    el("p", { class: "small muted" }, tagline),
    el("div", { class: "plan__price" }, price ?? "—", el("small", {}, " pricing not set")),
    el("ul", {}, ...features.map((f) => el("li", {}, icon("check", 14), f))),
    el("button", { class: "btn btn--block", disabled: true }, "Not available yet"),
  );
}

/* ---------- Brokers ---------- */
export function BrokersPage() {
  const brokers = [
    ["Zerodha", "Kite Connect", "Retail broking", "https://zerodha.com", "API access is a separate paid product with its own terms."],
    ["Upstox", "Upstox API", "Retail broking", "https://upstox.com", "Developer API available; not integrated here."],
    ["Fyers", "Fyers API", "Retail broking", "https://fyers.in", "Developer API available; not integrated here."],
    ["Angel One", "SmartAPI", "Retail broking", "https://www.angelone.in", "Developer API available; not integrated here."],
    ["Dhan", "DhanHQ API", "Retail broking", "https://dhan.co", "Developer API available; not integrated here."],
    ["ICICI Direct", "Breeze API", "Bank-led broking", "https://www.icicidirect.com", "Developer API available; not integrated here."],
  ];

  return page({
    title: "Broker Directory",
    lede: "A reference list of Indian brokers that publish developer APIs. JAYU is not affiliated with any of them and does not place orders.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-5)" } },
      notice(el("span", {}, el("b", {}, "No affiliation, no affiliate links. "), "This directory is informational. No broker account can be linked from JAYU today, and no commission or cashback is paid for referrals."), "warn"),
      el("div", { class: "card card--flush" },
        table({
          columns: [
            { label: "Broker", render: (r) => el("span", { class: "strong" }, r[0]) },
            { label: "API", render: (r) => el("span", { class: "mono small" }, r[1]) },
            { label: "Segment" },
            { label: "Integration", render: () => badge("Not connected", "warn") },
            { label: "Note", render: (r) => el("span", { class: "small muted" }, r[4]) },
            { label: "", align: "right", render: (r) => el("a", { class: "btn btn--sm btn--ghost", href: r[3], target: "_blank", rel: "noopener noreferrer" }, "Site", icon("external")) },
          ],
          rows: brokers.map((b, i) => ({ ...b, id: i, 0: b[0], 1: b[1], 2: b[2], 3: b[3], 4: b[4] })),
        }),
      ),
      el("div", { class: "card" },
        el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "What linking a broker would require"))),
        el("div", { class: "module-steps" },
          ...[["Broker OAuth / API keys", "Per-broker authentication, token refresh and revocation handling."],
            ["Order routing layer", "A tested, risk-checked path to place and reconcile real orders."],
            ["Compliance & agreements", "Broker partnership, exchange rules, and client consent records."],
            ["Reconciliation", "Positions and funds mirrored against the broker as the source of truth."]].map(([t, p], i) => el("div", { class: "module-step" },
            el("h4", {}, el("span", {}, String(i + 1)), t), el("p", {}, p))),
        ),
      ),
      cta("Trade on paper while you evaluate", "Every order in JAYU is simulated against a virtual capital pool.", ["Open terminal", "/login"], ["Read risk disclosure", "/risk-disclosure"]),
    ),
  });
}

/* ---------- About ---------- */
export function AboutPage() {
  return page({
    title: "About JAYU",
    lede: "An intraday research terminal built around one idea: a signal should be explainable before it is actionable.",
    children: el("div", { class: "dash-grid dash-grid--even" },
      el("div", { class: "prose" },
        el("h2", {}, "Why it exists"),
        el("p", {}, "Most retail signal products show a direction and a number. The reasoning is hidden, the track record is unaudited, and the language implies certainty that does not exist. JAYU was built the other way around: the rules are explicit, the score is labelled as a heuristic, and every scan keeps the evidence for and against each setup."),
        el("h2", {}, "How it is built"),
        el("p", {}, "One FastAPI service, PostgreSQL for state, Alembic for schema. The scanner evaluates six rules on 15-minute NSE candles; the paper-trading layer sizes positions with ATR and closes them on target, stop or end-of-day; the backtester replays the identical decision function over cached history."),
        el("h2", {}, "What is deliberately missing"),
        el("p", {}, "No real order execution. No payment or wallet. No per-user accounts yet. No order-flow indicators without a licensed feed. These are omissions by choice — shipping them as theatre would be worse than leaving them out."),
        el("h2", {}, "Principles"),
        el("ul", {},
          el("li", {}, "Label the data source on every screen."),
          el("li", {}, "Never present a heuristic score as a probability."),
          el("li", {}, "Show the losing trades as prominently as the winning ones."),
          el("li", {}, "Make missing endpoints visible instead of faking a response."),
        ),
      ),
      el("div", { class: "stack" },
        el("div", { class: "card" },
          el("div", { class: "card__title" }, "Platform at a glance"),
          el("dl", { class: "kv", style: { marginTop: "14px" } },
            el("dt", {}, "Asset universe"), el("dd", {}, "NSE F&O stocks + ETFs"),
            el("dt", {}, "Timeframe"), el("dd", {}, "15 minutes"),
            el("dt", {}, "Rule count"), el("dd", {}, "6 (all mandatory)"),
            el("dt", {}, "Execution"), el("dd", {}, "Paper only"),
            el("dt", {}, "Backend"), el("dd", {}, "FastAPI · PostgreSQL"),
            el("dt", {}, "Hosting"), el("dd", {}, "Render (single service)"),
          ),
        ),
        el("div", { class: "card" },
          el("div", { class: "card__title" }, "Important status"),
          el("p", { class: "small muted", style: { marginTop: "10px" } },
            "The platform is in research mode. Market data comes from an unofficial public endpoint, which is adequate for paper trading but not for a commercial, real-money product. Licensing and regulatory classification are open owner decisions."),
        ),
      ),
    ),
  });
}

/* ---------- Contact ---------- */
export function ContactPage() {
  const form = el("form", {
    class: "stack", novalidate: true,
    onsubmit: (e) => { e.preventDefault(); showContactState(result); },
  },
    el("div", { class: "grid grid--2" },
      el("div", { class: "field" }, el("label", { class: "field__label", for: "cname" }, "Name"),
        el("input", { class: "input", id: "cname", name: "name", placeholder: "Your name", required: true })),
      el("div", { class: "field" }, el("label", { class: "field__label", for: "cemail" }, "Email"),
        el("input", { class: "input", id: "cemail", name: "email", type: "email", placeholder: "you@example.com", required: true })),
    ),
    el("div", { class: "field" }, el("label", { class: "field__label", for: "ctopic" }, "Topic"),
      el("select", { class: "select", id: "ctopic" },
        el("option", {}, "Product question"),
        el("option", {}, "Data licensing"),
        el("option", {}, "Bug report"),
        el("option", {}, "Partnership"),
      )),
    el("div", { class: "field" }, el("label", { class: "field__label", for: "cmsg" }, "Message"),
      el("textarea", { class: "textarea", id: "cmsg", name: "message", placeholder: "How can we help?", required: true })),
    el("div", { class: "row-between" },
      el("span", { class: "small dim" }, "No message will be delivered until a contact endpoint is configured."),
      el("button", { class: "btn btn--primary", type: "submit" }, "Continue", icon("arrowRight")),
    ),
  );

  const result = el("div");

  return page({
    title: "Contact",
    lede: "There is no contact endpoint in the backend yet, so this form validates and then tells you exactly what is missing rather than pretending to send.",
    children: el("div", { class: "dash-grid" },
      el("div", { class: "card" }, el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "Send a message"))), form, result),
      el("div", { class: "stack" },
        el("div", { class: "card" },
          el("div", { class: "card__title" }, "Direct channels"),
          el("dl", { class: "kv", style: { marginTop: "14px" } },
            el("dt", {}, "Support email"), el("dd", {}, "Not configured"),
            el("dt", {}, "Response time"), el("dd", {}, "Not committed"),
            el("dt", {}, "Repository"), el("dd", {}, el("a", { class: "pos", href: "https://github.com/JayeshChaudhari07-JC/trading-platform", target: "_blank", rel: "noopener noreferrer" }, "GitHub ↗")),
          ),
        ),
        el("div", { class: "card" },
          el("div", { class: "card__title" }, "For data or licensing enquiries"),
          el("p", { class: "small muted", style: { marginTop: "10px" } }, "JAYU currently consumes an unofficial public market-data endpoint for research. Any commercial deployment requires a licensed feed with redistribution rights and a legal review of the service's classification."),
        ),
      ),
    ),
  });
}

function showContactState(container) {
  container.replaceChildren(
    el("div", { class: "notice notice--warn", style: { marginTop: "var(--sp-4)" } },
      icon("alert"),
      el("div", {}, el("b", {}, "Not sent. "), "This form has no backend endpoint. Your message stayed in the browser. To enable delivery, a contact route and email provider must be added and configured first."),
    ),
  );
}

/* ---------- FAQ ---------- */
const FAQS = [
  ["Does JAYU place real trades?", "No. Every position is simulated against a virtual capital pool. There is no broker integration and no order-routing code in the backend."],
  ["Is the setup score a win probability?", "No. It is a weighted composite of the six rule strengths. It has not been calibrated against outcomes, so it is presented as a relative ranking, not a probability."],
  ["Why do I see developing signals?", "Four or five of six rules passed. They are shown for visibility but labelled as developing, and are only persisted when you choose to open a paper position from one."],
  ["Where does the market data come from?", "An unofficial public chart endpoint providing OHLCV candles. It is adequate for research and paper trading, not for commercial redistribution."],
  ["Why are footprint, delta and CVD unavailable?", "They require per-price aggressor volume. Candle data cannot produce that, and estimating it would misrepresent the metric."],
  ["Can I have my own account and portfolio?", "Yes. Each account signs in with its own email and password and owns a separate portfolio, positions, trade history, watchlist and alerts."],
  ["How are positions closed?", "By target, stop loss, end-of-day square-off at 15:15 IST, or a manual close from the dashboard. Stops are checked before targets on the same candle."],
  ["Do backtests include costs and slippage?", "No. The current engine simulates entry and exit at candle prices without brokerage, taxes or slippage, so results are optimistic relative to live trading."],
  ["Is short selling supported?", "No. The engine is long-only and produces BUY or no-trade signals."],
  ["Is my data private?", "Your portfolio, watchlist and alerts are scoped to your account and are not visible to other users. The operator can read the database, so this is not end-to-end encryption. See the privacy policy for detail."],
];

export function FaqPage() {
  return page({
    title: "Frequently asked questions",
    lede: "Straight answers, including the limitations.",
    children: el("div", { class: "stack", style: { gap: "var(--sp-5)" } },
      el("div", { class: "faq" }, ...FAQS.map(([q, a]) => el("details", {},
        el("summary", {}, q),
        el("div", { class: "faq__body" }, a),
      ))),
      el("div", { class: "card" },
        el("div", { class: "card__title" }, "Still have a question?"),
        el("p", { class: "small muted", style: { marginTop: "8px" } }, "Use the contact page — it will tell you honestly whether a message can be delivered."),
        el("div", { style: { marginTop: "14px" } }, el("a", { class: "btn", href: "/contact" }, "Contact", icon("arrowRight"))),
      ),
    ),
  });
}
