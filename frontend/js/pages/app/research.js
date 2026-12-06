import { el, icon } from "../../lib/dom.js";
import { api } from "../../lib/api.js";
import { pageLoader } from "../../lib/data.js";
import { demoDiagnostics, demoScan, demoCandles, demoBacktestRuns, demoPrices } from "../../lib/demo.js";
import { inr, num, pct, signedInr, tone, dateTime, dateOnly, timeOnly, riskReward, prettyRuleId, relativeTime, EM_DASH } from "../../lib/format.js";
import { card, stat, dataTag, badge, emptyState, authState, errorState, table, notice, kv, statusBadge, pnlCell, pageHead, segmented, ruleChips } from "../../ui.js";
import { candles, levelLadder, lineChart } from "../../lib/charts.js";

/* ==================== ADVANCED CHARTS ==================== */
export function ChartsPage() {
  const loadPage = pageLoader();
  const canvasSlot = el("div");
  const volumeSlot = el("div");
  const infoSlot = el("div");
  let symbol = "RELIANCE.NS";
  let interval = "15m";
  let overlay = "vwap";

  const symbolInput = el("input", { class: "input", value: symbol, style: { maxWidth: "160px", height: "32px" } });
  const intervalSeg = segmented(
    ["1m", "5m", "15m", "1h", "1d"].map((i) => ({ id: i, label: i })),
    { active: interval, onChange: (id) => { interval = id; draw(); } }
  );
  const overlaySeg = segmented(
    [{ id: "vwap", label: "VWAP" }, { id: "ema", label: "EMA" }, { id: "sma", label: "SMA" }, { id: "all", label: "All" }],
    { active: overlay, onChange: (id) => { overlay = id; draw(); } }
  );

  const draw = async () => {
    canvasSlot.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    volumeSlot.replaceChildren();
    infoSlot.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));

    const [candlesRes, indRes] = await Promise.all([
      loadPage(() => api.marketCandles(symbol, interval), () => null),
      loadPage(() => api.indicators(symbol, interval), () => null),
    ]);

    const series = candlesRes.data;
    if (!series || candlesRes.source === "error" || !series.candles || !series.candles.length) {
      canvasSlot.replaceChildren(errorState(candlesRes.error || "No candle data"));
      infoSlot.replaceChildren(notice(el("span", {}, el("b", {}, "No candles. "), "The provider returned no data for this symbol/interval, or the request failed."), "warn"));
      return;
    }

    const rows = series.candles.map((c) => ({ open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume }));
    const closes = rows.map((r) => r.close);
    const vwapSeries = (() => {
      let pv = 0, vol = 0;
      return rows.map((r) => {
        const typical = (r.high + r.low + r.close) / 3;
        pv += typical * r.volume; vol += r.volume;
        return vol ? pv / vol : typical;
      });
    })();
    const ema = (values, period) => {
      const k = 2 / (period + 1);
      let prev = values[0];
      return values.map((v) => (prev = v * k + prev * (1 - k)));
    };
    const sma = (values, period) => values.map((_, i) => {
      if (i < period - 1) return values[i];
      const slice = values.slice(i - period + 1, i + 1);
      return slice.reduce((a, b) => a + b, 0) / period;
    });

    const overlays = [];
    if (overlay === "vwap" || overlay === "all") overlays.push({ key: "vwap", label: "VWAP", values: vwapSeries, color: "#5b8dff", width: 1.7, fill: false });
    if (overlay === "ema" || overlay === "all") overlays.push({ key: "ema", label: "EMA 20", values: ema(closes, 20), color: "#f5b23c", width: 1.7, fill: false });
    if (overlay === "sma" || overlay === "all") overlays.push({ key: "sma", label: "SMA 20", values: sma(closes, 20), color: "#c084fc", width: 1.7, fill: false });

    canvasSlot.replaceChildren(
      el("div", { class: "chart-frame" },
        el("div", { class: "row-between", style: { marginBottom: "10px" } },
          el("div", { class: "row", style: { gap: "8px", alignItems: "center" } },
            el("span", { class: "strong" }, symbol.replace(".NS", "")),
            el("span", { class: "badge" }, interval),
            dataTag(series.source),
            series.is_stale ? badge("Stale", "warn") : null,
          ),
          el("span", { class: "xs dim" }, `${rows.length} candles`),
        ),
        el("div", { class: "chart-box" }, candles(rows, { width: 760, height: 300, formatY: (v) => v.toFixed(0) })),
        overlays.length
          ? el("div", { style: { marginTop: "-4px" } }, el("div", { class: "chart-box" },
              lineChart(overlays.map((o) => ({ ...o, values: o.values.map((v) => v) })), {
                width: 760, height: 92, pad: { t: 6, r: 10, b: 14, l: 48 }, yTicks: 2, area: false,
                formatY: (v) => v.toFixed(0),
              })))
          : null,
        el("div", { class: "row-between wrap", style: { marginTop: "10px" } },
          el("div", { class: "chart-legend" },
            ...overlays.map((o) => el("span", {}, el("i", { style: { background: o.color } }), o.label)),
          ),
          el("span", { class: "xs dim" }, series.source === "live" ? "Fetched this request" : `${series.source} data — not real-time`),
        ),
      ),
    );

    volumeSlot.replaceChildren(
      el("div", { class: "card", style: { marginTop: "12px" } },
        el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "Volume"), el("div", { class: "card__sub" }, "Per-candle volume from the same series"))),
        el("div", { class: "chart-box" }, barChart(rows.map((r, i) => ({ label: i % 5 === 0 ? String(i) : "", value: r.volume, color: r.close >= r.open ? "#34e5a4" : "#ff6b7a" })), { width: 760, height: 120, formatY: (v) => (v / 1000).toFixed(0) + "k" })),
      ),
    );

    const ind = indRes.data;
    const indRows = (ind && ind.indicators) ? ind.indicators : {};
    infoSlot.replaceChildren(
      card({
        title: "Market data & indicators",
        body: el("div", { class: "stack", style: { gap: "10px" } },
          el("div", { class: "row-between" }, el("span", { class: "small muted" }, "Source"), dataTag(series.source)),
          el("div", { class: "row-between" }, el("span", { class: "small muted" }, "Freshness"), el("span", { class: "small" }, series.is_stale ? "Stale" : "Fresh")),
          ind && ind.insufficient_history ? notice(el("span", {}, "Insufficient history for indicators on this interval."), "warn") : null,
          Object.keys(indRows).length
            ? el("div", { class: "grid grid--2", style: { gap: "6px" } },
                ...Object.entries(indRows).slice(0, 12).map(([k, v]) => el("div", { class: "row-between" },
                  el("span", { class: "xs dim" }, k), el("span", { class: "mono xs" }, v == null ? "—" : (typeof v === "number" ? v.toFixed(2) : String(v)))
                ))
              )
            : el("div", { class: "small muted" }, "No indicator snapshot available."),
        ),
      }),
    );
  };

  const redrawOnSymbol = () => { symbol = symbolInput.value.trim().toUpperCase() || symbol; symbolInput.value = symbol; draw(); };

  setTimeout(draw);

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Advanced charts",
      description: "OHLC candles, volume and indicator overlays from the market-data API. Data is delayed (Yahoo Finance), not real-time.",
      actions: [overlaySeg],
    }),
    el("div", { class: "row wrap", style: { gap: "8px", marginBottom: "8px" } },
      el("label", { class: "small muted" }, "Symbol ", symbolInput),
      el("button", { class: "btn btn--sm", onclick: redrawOnSymbol }, "Load"),
      intervalSeg,
    ),
    el("div", { class: "dash-grid" },
      el("div", { class: "dash-col" }, canvasSlot, volumeSlot),
      el("div", { class: "dash-col" }, infoSlot),
    ),
  );
}
PY
/* ==================== INDICATOR LIBRARY ==================== */
const LIBRARY = [
  { name: "VWAP", family: "Volume", status: "Active", variant: "success", detail: "Session-anchored volume-weighted average. Rule 1 requires a cross above and a two-candle hold.", source: "15m OHLCV" },
  { name: "EMA (20)", family: "Trend", status: "Active", variant: "success", detail: "Used by the Nifty gatekeeper and the sector confirmation rule.", source: "15m closes" },
  { name: "SMA (20)", family: "Trend", status: "Active", variant: "success", detail: "Smoother trend reference; available in the library but not used in a rule.", source: "15m closes" },
  { name: "RSI (14)", family: "Momentum", status: "Active", variant: "success", detail: "Dip below 45 followed by a reclaim of 50 triggers rule 5.", source: "15m closes" },
  { name: "MACD", family: "Momentum", status: "Active", variant: "success", detail: "Signal-line crossover and histogram for momentum context.", source: "15m closes" },
  { name: "ATR (14)", family: "Volatility", status: "Active", variant: "success", detail: "Sets the breakout threshold, stop distance and position sizing.", source: "15m OHLC" },
  { name: "Volume ratio", family: "Participation", status: "Active", variant: "success", detail: "Current volume versus the 10-period mean; rule 3 requires 1.5×.", source: "15m volume" },
  { name: "Support / resistance", family: "Structure", status: "Active", variant: "success", detail: "Pivot levels from prior session ranges, shown in diagnostics.", source: "15m OHLC" },
  { name: "Relative strength", family: "Cross-sectional", status: "Active", variant: "success", detail: "Stock return versus mapped sector proxy over the lookback window.", source: "15m closes" },
  { name: "Volume profile", family: "Auction", status: "Needs tick data", variant: "warn", detail: "Requires traded volume at each price; candles cannot reconstruct it.", source: "Tick / depth feed" },
  { name: "Footprint", family: "Order flow", status: "Needs tick data", variant: "warn", detail: "Bid/ask aggressor volume per price level.", source: "Tick / depth feed" },
  { name: "Delta", family: "Order flow", status: "Needs tick data", variant: "warn", detail: "Buy versus sell aggressor volume, per bar.", source: "Tick / depth feed" },
  { name: "CVD", family: "Order flow", status: "Needs tick data", variant: "warn", detail: "Cumulative delta across the session.", source: "Tick / depth feed" },
  { name: "Zone finder", family: "Structure", status: "Design", variant: "info", detail: "Supply/demand zones from swing highs and lows.", source: "15m OHLC" },
  { name: "Trendline finder", family: "Structure", status: "Design", variant: "info", detail: "Automated trendline fitting across swing points.", source: "15m OHLC" },
  { name: "Range finder", family: "Structure", status: "Design", variant: "info", detail: "Consolidation range detection for breakout context.", source: "15m OHLC" },
];

export function IndicatorLibraryPage() {
  const loadPage = pageLoader();
  let family = "ALL";
  const grid = el("div", { class: "grid grid--3" });
  const families = ["ALL", ...Array.from(new Set(LIBRARY.map((i) => i.family)))];

  const draw = () => {
    const rows = LIBRARY.filter((i) => family === "ALL" || i.family === family);
    grid.replaceChildren(...rows.map((i) => card({
      title: i.name,
      source: null,
      actions: [badge(i.status, i.variant)],
      body: el("div", { class: "stack", style: { gap: "8px" } },
        el("span", { class: "xs upper dim" }, i.family),
        el("p", { class: "small muted" }, i.detail),
        el("div", { class: "row", style: { gap: "6px" } }, el("span", { class: "xs dim" }, "Input:"), el("span", { class: "xs mono", style: { color: "var(--text-2)" } }, i.source)),
      ),
    })));
  };

  const symbolInput = el("input", { class: "input", value: "RELIANCE.NS", style: { maxWidth: "180px", height: "32px" } });
  const snapshotSlot = el("div");
  let interval = "15m";
  const loadSnapshot = async () => {
    snapshotSlot.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const symbol = (symbolInput.value || "").trim().toUpperCase() || "RELIANCE.NS";
    const res = await loadPage(() => api.indicators(symbol, interval), () => null);
    const ind = res.data;
    if (!ind || res.source === "error") {
      snapshotSlot.replaceChildren(res.source === "auth" ? authState() : errorState(res.error || "No data"));
      return;
    }
    const rows = (ind.indicators && typeof ind.indicators === "object") ? Object.entries(ind.indicators) : [];
    snapshotSlot.replaceChildren(
      card({
        title: `Live indicator snapshot — ${symbol}`,
        subtitle: `${interval} · source ${ind.source || "—"}${ind.is_stale ? " (stale)" : ""}`,
        source: res.source,
        body: el("div", { class: "stack", style: { gap: "10px" } },
          ind.insufficient_history ? notice(el("span", {}, "Insufficient history for indicators on this interval."), "warn") : null,
          ind.error ? notice(el("span", {}, "Error: ", String(ind.error)), "warn") : null,
          rows.length
            ? el("div", { class: "grid grid--2", style: { gap: "6px" } },
                ...rows.slice(0, 24).map(([k, v]) => el("div", { class: "row-between" },
                  el("span", { class: "xs dim" }, k),
                  el("span", { class: "mono xs" }, v == null ? "—" : (typeof v === "number" ? v.toFixed(4) : String(v)))
                ))
              )
            : el("div", { class: "small muted" }, "No indicator snapshot available."),
        ),
      }),
    );
  };
  const intervalSeg = segmented(
    ["1m", "5m", "15m", "1h", "1d"].map((i) => ({ id: i, label: i })),
    { active: "15m", onChange: (id) => { interval = id; loadSnapshot(); } }
  );

  setTimeout(() => { draw(); loadSnapshot(); });

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Indicator library",
      description: "What each indicator is, which rule consumes it, and what data it would need if it is not available today.",
      actions: [segmented(families.slice(0, 5).map((f) => ({ id: f, label: f === "ALL" ? "All" : f })), { active: "ALL", onChange: (id) => { family = id; draw(); } })],
    }),
    notice(el("span", {}, el("b", {}, "Availability is literal. "), "Indicators marked “needs tick data” are not approximated from candles anywhere in this product."), "warn"),
    grid,
    card({
      title: "Live snapshot",
      subtitle: "Computed from real market data via /api/indicators/{symbol}.",
      body: el("div", { class: "stack", style: { gap: "10px" } },
        el("div", { class: "row wrap", style: { gap: "8px" } },
          el("label", { class: "small muted" }, "Symbol ", symbolInput),
          el("button", { class: "btn btn--sm", onclick: () => { loadSnapshot(); } }, "Load"),
          intervalSeg,
        ),
        snapshotSlot,
      ),
    }),
  );
}

/* ==================== SCANNER ==================== */
export function AppScannerPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });

  (async () => {
    const [diag, scan] = await Promise.all([
      loadPage(() => api.diagnostics(), () => demoDiagnostics),
      loadPage(() => api.signals(), () => demoScan),
    ]);
    const d = diag.data;
    if (!d) { body.replaceChildren(diag.source === "auth" ? authState() : errorState(diag.error)); return; }

    const rows = (d.diagnostics || []).filter((r) => r.data_available);
    const institutional = rows.filter((r) => r.tier === "INSTITUTIONAL").length;
    const developing = rows.filter((r) => r.tier === "DEVELOPING").length;

    statsRow.replaceChildren(
      stat({ label: "Symbols evaluated", value: String((d.diagnostics || []).length), meta: `${rows.length} with data`, source: diag.source, accent: true }),
      stat({ label: "Institutional", value: String(institutional), meta: "6 / 6 rules", source: diag.source }),
      stat({ label: "Developing", value: String(developing), meta: "4–5 / 6", source: diag.source }),
      stat({ label: "Regime", value: d.market_regime || EM_DASH, meta: d.market_regime_detail?.note ? "gatekeeper active" : "index 20-EMA", source: diag.source }),
    );

    let tierFilter = "ALL";
    let search = "";
    const slot = el("div");

    const draw = () => {
      const filtered = (d.diagnostics || [])
        .filter((r) => tierFilter === "ALL" || r.tier === tierFilter)
        .filter((r) => !search || r.symbol.toLowerCase().includes(search.toLowerCase()))
        .sort((a, b) => b.rules_passed_count - a.rules_passed_count);
      slot.replaceChildren(
        filtered.length
          ? table({
              columns: [
                { label: "Symbol", render: (r) => el("span", { class: "sym" }, r.symbol.replace(".NS", ""), el("small", {}, r.asset_type)) },
                { label: "Tier", render: (r) => statusBadge(r.tier) },
                { label: "Rules", render: (r) => el("div", { class: "row", style: { gap: "7px" } },
                    el("span", { class: "mono" }, `${r.rules_passed_count}/${r.total_rules}`),
                    el("div", { class: "row", style: { gap: "2px" } }, ...Array.from({ length: r.total_rules }, (_, i) => el("span", { class: `rule-dot ${i < r.rules_passed_count ? "is-pass" : ""}` })))) },
                { label: "Blocking condition", render: (r) => {
                    const failed = (r.rules || []).find((x) => !x.passed);
                    return el("span", { class: "small muted" }, failed ? failed.detail : "All conditions satisfied");
                  } },
                { label: "Window", render: (r) => badge(r.in_time_window ? "In window" : "Out of window", r.in_time_window ? "success" : "") },
              ],
              rows: filtered,
            })
          : emptyState({ title: "No symbols match", text: "Change the tier filter or clear the search.", iconName: "filter" }),
      );
    };

    body.replaceChildren(
      card({
        title: "Scan result",
        subtitle: "Every symbol, including the ones that did not qualify",
        source: diag.source,
        actions: [
          segmented([{ id: "ALL", label: "All" }, { id: "INSTITUTIONAL", label: "Institutional" }, { id: "DEVELOPING", label: "Developing" }, { id: "WEAK", label: "Weak" }], {
            active: "ALL", onChange: (id) => { tierFilter = id; draw(); },
          }),
          el("input", { class: "input", placeholder: "Search symbol…", style: { maxWidth: "170px", height: "32px" }, oninput: (e) => { search = e.target.value; draw(); } }),
        ],
        body: slot,
        flush: true,
        foot: el("div", { class: "row-between wrap" },
          el("span", { class: "small muted" }, d.scan_timestamp ? `Scan ${relativeTime(d.scan_timestamp)}` : "No scan timestamp", d.market_session ? ` · session ${d.market_session}` : "", d.data_stale ? " · stale data" : "", d.scan_status && d.scan_status !== "ok" ? ` · ${d.scan_status}` : ""),
          el("span", { class: "small dim" }, "Trigger a scan from Diagnostics when the market window is open."),
        ),
      }),
      notice(el("span", {}, el("b", {}, "Scanner scope: "), "the universe is fixed server-side. Filtering here is client-side over the returned scan; it does not change what the engine evaluates.")),
    );
    draw();
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Market scanner", description: "Ranks the universe by rule completion and shows exactly what blocked each setup.", actions: [el("a", { class: "btn btn--sm", href: "/app/diagnostics" }, icon("gauge"), "Diagnostics")] }),
    statsRow,
    body,
  );
}

/* ==================== STRATEGY EXPLORER ==================== */
const RULE_DOCS = [
  ["01", "Institutional VWAP cross & hold", "Price must cross above session VWAP and remain above it for at least two closed candles — a single-tick poke is rejected.", "VWAP, closes"],
  ["02", "Multi-period ATR breakout", "Close must exceed the prior 20-period high by at least 0.25 × ATR(14), separating a volatility-adjusted break from a marginal new high.", "Highs, ATR"],
  ["03", "Relative volume spike", "Current candle volume must be at least 1.5× the 10-period average, confirming participation.", "Volume"],
  ["04", "Nifty trend gatekeeper", "Nifty 50 must be above its own 15-minute 20-EMA. Otherwise no long signal is emitted at all.", "Index candles"],
  ["05", "RSI momentum reversal", "RSI(14) must dip below 45 within five candles and then reclaim 50, timing entry after a momentum reset.", "Closes"],
  ["06", "Sector / ETF correlation", "The stock's mapped sector ETF must also be above its 20-EMA, filtering isolated single-stock spikes.", "Sector proxy"],
];

export function StrategyExplorerPage() {
  const loadPage = pageLoader();
  const catalogueSlot = el("div");

  const load = async () => {
    catalogueSlot.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.strategies(), () => ({ strategies: [] }));
    const list = res.data?.strategies || [];
    if (res.source === "error" || !list.length) {
      catalogueSlot.replaceChildren(res.source === "auth" ? authState() : notice(el("span", {}, "Strategy catalogue unavailable."), "warn"));
      return;
    }
    catalogueSlot.replaceChildren(
      card({
        title: "Strategy catalogue",
        subtitle: "Server-side strategies available for paper trading.",
        source: res.source,
        body: table({
          columns: [
            { label: "Name", render: (s) => el("span", { class: "strong" }, s.name || s.id) },
            { label: "Type", render: (s) => badge(s.type || s.category || "—", "") },
            { label: "Parameters", render: (s) => el("span", { class: "xs mono" }, s.parameters ? Object.entries(s.parameters).map(([k, v]) => `${k}=${v}`).join(", ") : (s.description || EM_DASH)) },
            { label: "Risk/Reward", render: (s) => el("span", { class: "mono xs" }, s.risk_reward != null ? num(s.risk_reward, 2) : (s.reward_risk != null ? num(s.reward_risk, 2) : EM_DASH)) },
            { label: "Status", render: (s) => badge(s.enabled === false ? "Disabled" : "Active", s.enabled === false ? "warn" : "success") },
          ],
          rows: list,
        }),
        flush: true,
      }),
    );
  };

  setTimeout(load);

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Strategy explorer", description: "The engine is six mandatory rules, not a configurable indicator soup. Tiers are derived from how many pass." }),
    el("div", { class: "grid grid--3" },
      ...RULE_DOCS.map(([n, title, text, inputs]) => el("article", { class: "feature" },
        el("div", { class: "row-between" },
          el("div", { class: "row", style: { gap: "8px" } },
            el("span", { class: "chip" }, n), el("h3", { style: { fontSize: "var(--fs-13)" } }, title)),
          badge("Active", "success"),
        ),
        el("p", {}, text),
        el("div", { class: "feature__meta" }, el("span", { class: "xs dim" }, "Inputs · " + inputs)),
      )),
    ),
    catalogueSlot,
    el("div", { class: "dash-grid" },
      el("div", { class: "dash-col" },
        card({
          title: "Tier logic",
          body: table({
            compact: true,
            columns: [
              { label: "Tier", render: (r) => badge(r[0], r[2]) },
              { label: "Rules", render: (r) => el("span", { class: "mono" }, r[1]) },
              { label: "Behaviour", render: (r) => el("span", { class: "small muted" }, r[3]) },
            ],
            rows: [
              ["Institutional", "6 / 6", "success", "Persisted, broadcast and eligible for a paper position."],
              ["Developing", "4–5 / 6", "warn", "Shown dashed; persisted only if you open a position from it."],
              ["Weak", "< 4 / 6", "", "Diagnostics only."],
              ["No data", "—", "", "Insufficient closed candles."],
            ],
          }),
        }),
        card({
          title: "Exit logic",
          subtitle: "Applied server-side by the scan cycle",
          body: el("div", { class: "stack", style: { gap: "10px" } },
            exitRow("Stop loss", "Checked before target on the same candle, so an ambiguous bar is recorded as a loss."),
            exitRow("Target", "Closed when the target price is touched."),
            exitRow("End of day", "Any remaining position is squared off at 15:15 IST."),
            exitRow("Manual", "Only through an endpoint that currently trusts a client-supplied price — scheduled for change."),
          ),
        }),
      ),
      el("div", { class: "dash-col" },
        card({
          title: "What is not in the engine",
          body: el("div", { class: "stack", style: { gap: "12px" } },
            ...["Short / sell setups", "Options or futures logic", "News or sentiment signals", "Machine-learned ranking", "Portfolio-level correlation limits"].map((t) =>
              el("div", { class: "row", style: { gap: "8px" } }, icon("minus", 14), el("span", { class: "small muted" }, t))),
          ),
        }),
        notice(el("span", {}, el("b", {}, "Long-only by construction. "), "Any SELL badge in this interface is a display state for future use, not a signal the engine currently emits."), "warn"),
        card({
          title: "Research discipline",
          body: el("div", { class: "small muted" }, "New strategies follow the same path as the current six: written rule, unit test with crafted pass/fail candles, walk-forward backtest using the live decision function, then a shadow period before promotion."),
        }),
      ),
    ),
  );
}
PY

function exitRow(label, text) {
  return el("div", {},
    el("div", { class: "row", style: { gap: "7px" } }, icon("check", 13), el("span", { class: "small strong" }, label)),
    el("p", { class: "xs muted", style: { marginLeft: "20px" } }, text),
  );
}

/* ==================== BACKTESTING ==================== */
export function BacktestingPage() {
  const loadPage = pageLoader();
  const listSlot = el("div");
  const detailSlot = el("div", { class: "stack", style: { gap: "var(--sp-3)" } });
  const statsRow = el("div", { class: "stat-grid" });

  (async () => {
    const runs = await loadPage(() => api.backtestRuns(20), () => demoBacktestRuns);
    const rows = runs.data || [];

    if (!rows.length) {
      listSlot.replaceChildren(runs.source === "auth" ? authState() : emptyState({
        title: "No backtest runs yet",
        text: "A run requires the price cache to be populated for the symbol set and date range.",
        iconName: "flask",
      }));
      return;
    }

    const completed = rows.filter((r) => r.status === "COMPLETE");
    const withResults = completed.filter((r) => r.total_trades > 0);
    const avgWin = withResults.length ? withResults.reduce((s, r) => s + (r.win_rate_pct || 0), 0) / withResults.length : null;

    statsRow.replaceChildren(
      stat({ label: "Backtest runs", value: String(rows.length), meta: `${completed.length} completed`, source: runs.source, accent: true }),
      stat({ label: "Simulated trades", value: String(rows.reduce((s, r) => s + (r.total_trades || 0), 0)), meta: "across all runs", source: runs.source }),
      stat({ label: "Average win rate", value: avgWin == null ? EM_DASH : `${num(avgWin, 1)}%`, meta: "runs with trades", source: runs.source }),
      stat({ label: "Costs modelled", value: "None", meta: "no brokerage or slippage", source: runs.source }),
    );

    listSlot.replaceChildren(table({
      columns: [
        { label: "Run", render: (r) => el("div", {}, el("span", { class: "strong" }, r.label || `Run #${r.id}`), el("small", { class: "dim" }, `${r.symbols?.length || 0} symbols · ${r.interval}`)) },
        { label: "Period", render: (r) => el("span", { class: "small muted" }, `${dateOnly(r.start_date)} → ${dateOnly(r.end_date)}`) },
        { label: "Trades", align: "right", render: (r) => el("span", { class: "mono" }, String(r.total_trades ?? 0)) },
        { label: "Win rate", align: "right", render: (r) => el("span", { class: "mono" }, r.win_rate_pct == null ? EM_DASH : num(r.win_rate_pct, 1) + "%") },
        { label: "P&L", align: "right", render: (r) => pnlCell(r.total_pnl) },
        { label: "Status", render: (r) => statusBadge(r.status) },
        { label: "", align: "right", render: (r) => el("button", { class: "btn btn--sm btn--ghost", onclick: () => openRun(r.id) }, "Open", icon("chevronRight")) },
      ],
      rows,
    }));

    const openRun = async (id) => {
      detailSlot.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
      const detail = await loadPage(() => api.backtestRun(id), () => demoBacktestRuns.find((r) => r.id === id) || demoBacktestRuns[0]);
      const run = detail.data;
      if (!run) { detailSlot.replaceChildren(errorState(detail.error)); return; }
      detailSlot.replaceChildren(
        el("div", { class: "row-between" },
          el("div", {}, el("div", { class: "card__title" }, run.label || `Run #${run.id}`), el("div", { class: "card__sub" }, `${dateOnly(run.start_date)} → ${dateOnly(run.end_date)} · ${run.interval} · ${run.symbols?.join(", ")}`)),
          dataTag(detail.source),
        ),
        el("div", { class: "grid grid--4" },
          miniStat("Trades", String(run.total_trades ?? 0)),
          miniStat("Institutional", String(run.institutional_trades ?? 0)),
          miniStat("Win rate", run.win_rate_pct == null ? EM_DASH : run.win_rate_pct.toFixed(1) + "%"),
          miniStat("Profit factor", run.profit_factor == null ? EM_DASH : run.profit_factor.toFixed(2)),
          miniStat("Max drawdown", run.max_drawdown_pct == null ? EM_DASH : run.max_drawdown_pct.toFixed(2) + "%"),
          miniStat("Total P&L", run.total_pnl == null ? EM_DASH : signedInr(run.total_pnl)),
          miniStat("Developing trades", String(run.developing_trades ?? 0)),
          miniStat("Completed", run.completed_at ? timeOnly(run.completed_at) : EM_DASH),
        ),
        run.error_detail ? notice(el("span", {}, el("b", {}, "Run note: "), run.error_detail), "warn") : null,
        run.trades && run.trades.length
          ? table({
              compact: true,
              columns: [
                { label: "Symbol", render: (t) => el("span", { class: "sym" }, t.symbol.replace(".NS", ""), el("small", {}, t.tier)) },
                { label: "Entry", align: "right", render: (t) => el("span", { class: "mono" }, inr(t.entry_price)) },
                { label: "Exit", align: "right", render: (t) => el("span", { class: "mono" }, t.exit_price == null ? EM_DASH : inr(t.exit_price)) },
                { label: "P&L", align: "right", render: (t) => pnlCell(t.pnl) },
                { label: "Return", align: "right", render: (t) => el("span", { class: `mono ${tone(t.pnl_pct)}` }, t.pnl_pct == null ? EM_DASH : pct(t.pnl_pct)) },
                { label: "Exit reason", render: (t) => el("span", { class: "small muted" }, t.exit_reason || EM_DASH) },
              ],
              rows: run.trades.slice(0, 40),
            })
          : el("div", { class: "small muted" }, "No simulated trades were returned for this run. If the cache did not cover the range, the run records that in its error detail."),
        notice(el("span", {}, el("b", {}, "Interpretation: "), "trades here include developing-tier setups, and no brokerage, taxes or slippage are applied. Treat results as an upper bound on the rule set, not a live expectation."), "warn"),
      );
    };
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Backtesting",
      description: "Completed walk-forward runs. The engine is the same evaluate_symbol() used live — not a second implementation.",
      actions: [el("button", { class: "btn btn--sm", disabled: true, title: "Starting a run is a long synchronous POST and needs the price cache pre-populated" }, icon("play"), "New run")],
    }),
    statsRow,
    card({ title: "Runs", subtitle: "Newest first", actions: [badge("New run disabled")], body: listSlot, flush: true }),
    el("div", { class: "card" }, el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "Run detail"), el("div", { class: "card__sub" }, "Select a run to load its simulated trades"))), detailSlot),
    notice(el("span", {}, el("b", {}, "Why “New run” is disabled: "), "starting a backtest is a long-running synchronous POST that also requires cached history. Re-enabling it needs progress reporting and cache controls, planned after the dashboard integration stage."), "warn"),
  );
}

function miniStat(label, value) {
  return el("div", { class: "stat", style: { padding: "12px" } },
    el("div", { class: "stat__label" }, label),
    el("div", { class: "mono", style: { fontSize: "var(--fs-15)", marginTop: "3px" } }, value),
  );
}

function humanKey(key) {
  const words = key.replace(/_/g, " ").split(" ");
  return words.map((w, i) => {
    if (i === 0) return w.charAt(0).toUpperCase() + w.slice(1);
    if (/^(ema|atr|rsi|vwap|mtf|cvd|pc|id)\d*$/i.test(w)) return w.toUpperCase();
    return w;
  }).join(" ").replace(/^(.*)$/, (m) => m.replace(/ (\d+)$/, " ($1)"));
}

/* ==================== DIAGNOSTICS ==================== */
export function DiagnosticsPage() {
  const loadPage = pageLoader();
  const statsRow = el("div", { class: "stat-grid" });
  const body = el("div");
  let expanded = new Set();

  (async () => {
    const diag = await loadPage(() => api.diagnostics(), () => demoDiagnostics);
    const d = diag.data;
    if (!d) { body.replaceChildren(diag.source === "auth" ? authState() : errorState(diag.error)); return; }

    const rows = d.diagnostics || [];
    const counts = rows.reduce((acc, r) => { acc[r.tier] = (acc[r.tier] || 0) + 1; return acc; }, {});
    const regime = d.market_regime_detail;

    statsRow.replaceChildren(
      stat({ label: "Symbols evaluated", value: String(rows.length), meta: "including no-data", source: diag.source, accent: true }),
      stat({ label: "Institutional", value: String(counts.INSTITUTIONAL || 0), meta: "6 / 6", source: diag.source }),
      stat({ label: "Developing", value: String(counts.DEVELOPING || 0), meta: "4–5 / 6", source: diag.source }),
      stat({ label: "Regime", value: d.market_regime || EM_DASH, meta: regime?.status || "index 20-EMA", source: diag.source }),
    );

    const tableCard = el("div", { class: "card card--flush" });
    const draw = () => {
      tableCard.replaceChildren(
        el("div", { class: "card__head", style: { padding: "16px 16px 10px" } },
          el("div", {}, el("div", { class: "card__title" }, "Per-symbol rule breakdown"),
            el("div", { class: "card__sub" }, d.scan_timestamp ? `Scan ${dateTime(d.scan_timestamp)}` : "No scan timestamp", d.market_session ? ` · session ${d.market_session}` : "", d.data_stale ? " · stale data" : "", d.scan_status && d.scan_status !== "ok" ? ` · ${d.scan_status}` : "")),
          dataTag(diag.source),
        ),
        el("div", { class: "table-wrap" },
          el("table", { class: "table table--compact" },
            el("thead", {}, el("tr", {}, ...["Symbol", "Tier", "Rules", "Time window", "Closest miss", ""].map((h) => el("th", {}, h)))),
            el("tbody", {}, ...rows.sort((a, b) => b.rules_passed_count - a.rules_passed_count).flatMap((r) => {
              const failed = (r.rules || []).find((x) => !x.passed);
              const open = expanded.has(r.symbol);
              return [
                el("tr", {},
                  el("td", {}, el("span", { class: "sym" }, r.symbol.replace(".NS", ""), el("small", {}, r.asset_type))),
                  el("td", {}, statusBadge(r.tier)),
                  el("td", { class: "tnum" }, `${r.rules_passed_count} / ${r.total_rules}`),
                  el("td", {}, badge(r.in_time_window ? "Open" : "Closed", r.in_time_window ? "success" : "")),
                  el("td", { class: "muted small" }, failed ? failed.detail : "All conditions satisfied"),
                  el("td", {}, el("button", {
                    class: "btn btn--sm btn--ghost",
                    "aria-expanded": String(open),
                    onclick: () => { open ? expanded.delete(r.symbol) : expanded.add(r.symbol); draw(); },
                  }, open ? "Hide" : "Rules")),
                ),
                open ? el("tr", {}, el("td", { colspan: "6", style: { background: "var(--bg-elev)" } },
                  el("div", { class: "diag-body" },
                    ...(r.rules || []).map((rule) => el("div", { class: "diag-rule" },
                      el("b", { class: rule.passed ? "pos" : "neg" }, rule.passed ? "✓ " : "✕ ", prettyRuleId(rule.rule_id)),
                      el("span", { class: "muted" }, rule.detail),
                    )),
                    r.market_regime_detail ? el("div", { class: "small dim", style: { marginTop: "8px" } }, "Regime detail: ", JSON.stringify(r.market_regime_detail)) : null,
                    r.confidence_breakdown ? el("div", { class: "small dim" }, "Score components: ", el("span", { class: "mono" }, JSON.stringify(r.confidence_breakdown))) : null,
                  ),
                )) : null,
              ];
            })),
          ),
        ),
      );
    };
    draw();

    body.replaceChildren(
      regime ? card({
        title: "Market regime",
        source: diag.source,
        body: el("div", { class: "stack", style: { gap: "10px" } },
          kv(Object.entries(regime).map(([k, v]) => [humanKey(k), typeof v === "object" ? JSON.stringify(v) : String(v)])),
          el("p", { class: "small muted" }, "Rule 4 blocks every long setup unless the index is above its 15-minute 20-EMA."),
        ),
      }) : null,
      tableCard,
      notice(el("span", {}, el("b", {}, "Reading this table: "), "a symbol with 5/6 rules passed is a near-miss, not a nearly-safe trade. The bar for institutional signals is all six rules, unchanged.")),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Diagnostics",
      description: "The audit trail behind every scan: which rules passed, which failed, and the exact numbers involved.",
      actions: [el("a", { class: "btn btn--sm", href: "/app/signals" }, icon("activity"), "Signals")],
    }),
    statsRow,
    body,
  );
}
