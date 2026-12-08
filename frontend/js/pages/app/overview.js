import { el, icon } from "../../lib/dom.js";
import { api } from "../../lib/api.js";
import { pageLoader } from "../../lib/data.js";

import { inr, num, signedInr, pct, tone, dateTime, timeOnly, relativeTime, riskReward, prettyRuleId, EM_DASH } from "../../lib/format.js";
import { card, stat, dataTag, badge, signalCard, emptyState, errorState, authState, table, notice, kv, statusBadge, pnlCell, pageHead, skeletonList } from "../../ui.js";
import { lineChart, donut } from "../../lib/charts.js";
import { navigate } from "../../lib/router.js";

export function OverviewPage() {
  const loadPage = pageLoader();
  const statsRow = el("div", { class: "stat-grid" }, skeletonList(6));
  const signalsSlot = el("div", { class: "signal-grid" }, skeletonList(3));
  const activitySlot = el("div", {}, skeletonList(3));
  const marketSlot = el("div", {}, skeletonList(3));
  const riskSlot = el("div", {}, skeletonList(3));
  const universeSlot = el("div", {}, skeletonList(3));
  const tierSlot = el("div", {}, skeletonList(2));
  const scanNote = el("div", { class: "row", style: { gap: "8px" } }, skeletonList(1));
  const signalsCard = card({
    title: "Latest qualified signals",
    subtitle: "Institutional setups from the most recent completed scan",
    source: undefined,
    actions: [el("a", { class: "btn btn--sm btn--ghost", href: "/app/signals" }, "All signals", icon("chevronRight"))],
    body: signalsSlot,
    flush: true,
  });

  (async () => {
    const [portfolio, scan, market, prices] = await Promise.all([
      loadPage(() => api.portfolio(), () => null),
      loadPage(() => api.signals(), () => null),
      loadPage(() => api.marketStatus(), () => null),
      loadPage(() => api.prices(), () => null),
    ]);

    const p = portfolio.data;
    const s = scan.data;
    const m = market.data;
    const pSource = portfolio.source;

    const closedToday = p?.closed_positions_today || [];
    const dayPnl = closedToday.reduce((sum, t) => sum + (t.realized_pnl || 0), 0);
    const openCount = (p?.open_positions || []).length;

    renderStats(statsRow, { p, s, m, dayPnl, openCount, pSource, mSource: market.source });
    renderScanNote(scanNote, s, scan.source);
    renderSignals(signalsSlot, s, scan.source);
    const scanTag = signalsCard.querySelector(".card__head .ds");
    if (scanTag) scanTag.replaceWith(dataTag(scan.source));
    else {
      const headRow = signalsCard.querySelector(".card__head .row");
      if (headRow) headRow.append(dataTag(scan.source));
    }
    renderActivity(activitySlot, closedToday, p, portfolio.source);
    renderMarket(marketSlot, m, market.source, s, scan.source);
    renderRisk(riskSlot, p, portfolio.source);
    renderUniverse(universeSlot, prices.data?.prices || [], prices.source);
    renderTiers(tierSlot, s, scan.source);

    const banner = document.getElementById("overviewBanner");
    if (banner) {
      banner.replaceChildren();
      // Every displayed section counts: live data must never hide a demo,
      // sign-in or failed signals, market or prices section.
      const all = [
        ["Portfolio", portfolio],
        ["Signals", scan],
        ["Market", market],
        ["Prices", prices],
      ];
      const sections = all.filter(([, result]) => result.source !== "live");
      if (sections.length) {
        const namesOf = (state) => sections.filter(([, result]) => result.source === state).map(([name]) => name);
        const demo = namesOf("demo");
        const auth = namesOf("auth");
        const failed = namesOf("error");
        const hasLive = all.some(([, result]) => result.source === "live");
        const reasons = new Set(sections.map(([, result]) => result.reason));
        let title = hasLive ? "Mixed sources. " : "Preview mode. ";
        if (reasons.has("error")) title = "Some sections could not reach the backend. ";
        else if (reasons.has("auth")) title = "Some sections need sign-in. ";
        // Each state gets its own honest sentence — a sign-in prompt or an
        // error is never described as a demo fixture.
        const parts = [];
        if (demo.length) parts.push(`${nameList(demo)} ${demo.length === 1 ? "is showing" : "are showing"} labelled demo fixtures, not live data.`);
        if (auth.length) parts.push(`${nameList(auth)} ${auth.length === 1 ? "needs" : "need"} sign-in; the sign-in prompt is shown instead of data.`);
        if (failed.length) parts.push(`${nameList(failed)} could not reach the backend; an error state is shown instead of data.`);
        banner.append(notice(el("span", {}, el("b", {}, title), parts.join(" ")), "warn"));
      }
    }
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Overview",
      description: "Paper-trading state, today's scan and the evidence behind it. Every number is tagged with where it came from.",
      actions: [
        el("a", { class: "btn btn--sm", href: "/app/diagnostics" }, icon("gauge"), "Diagnostics"),
        el("a", { class: "btn btn--primary btn--sm", href: "/app/signals" }, icon("activity"), "Live signals"),
      ],
    }),
    el("div", { id: "overviewBanner" }),
    statsRow,
    scanNote,
    el("div", { class: "dash-grid" },
      el("div", { class: "dash-col" },
        signalsCard,
        card({ title: "Recent activity", subtitle: "Positions closed today", body: activitySlot }),
      ),
      el("div", { class: "dash-col" },
        card({ title: "Market status", body: marketSlot }),
        card({ title: "Risk snapshot", subtitle: "Derived from open paper positions", body: riskSlot }),
        card({ title: "Universe snapshot", subtitle: "Latest quotes for the configured universe", body: universeSlot }),
        card({ title: "Engine tiers", subtitle: "Distribution across the last scan", body: tierSlot }),
      ),
    ),
  );
}

function nameList(names) {
  if (names.length <= 1) return names[0] || "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function renderStats(root, { p, s, m, dayPnl, openCount, pSource, mSource = null }) {
  const totalPnl = p?.total_realized_pnl;
  root.replaceChildren(
    stat({
      label: "Portfolio capital",
      value: p ? inr(p.virtual_capital, { decimals: 0 }) : EM_DASH,
      meta: p ? `Available ${inr(p.available_capital, { decimals: 0 })}` : "Awaiting portfolio API",
      source: pSource,
      accent: true,
    }),
    stat({
      label: "Daily P&L",
      value: p ? signedInr(dayPnl) : EM_DASH,
      meta: p ? el("span", { class: tone(dayPnl) }, pct(p.virtual_capital ? (dayPnl / p.virtual_capital) * 100 : null), " on capital") : "Closed positions today",
      source: pSource,
      trend: dayPnl,
    }),
    stat({
      label: "Overall P&L",
      value: p ? signedInr(totalPnl) : EM_DASH,
      meta: p ? `${p.total_trades ?? 0} closed trades` : "Realised only",
      source: pSource,
      trend: totalPnl,
    }),
    stat({
      label: "Win rate",
      value: p ? `${num(p.win_rate_pct, 1)}%` : EM_DASH,
      meta: p ? `${p.winning_trades ?? 0} of ${p.total_trades ?? 0} won` : "From closed trades",
      source: pSource,
    }),
    stat({
      label: "Active positions",
      value: p ? String(openCount) : EM_DASH,
      meta: p ? "Open paper positions" : "Awaiting portfolio API",
      source: pSource,
    }),
    stat({
      label: "Market status",
      value: m ? (m.is_market_open ? "Open" : "Closed") : EM_DASH,
      meta: m ? `${m.market_regime || "—"} regime · ${m.is_signal_window ? "signal window open" : "outside signal window"}` : "—",
      source: mSource,
    }),
  );
}

function renderScanNote(root, s, source) {
  const institutional = (s?.signals || []).length;
  const developing = (s?.developing_signals || []).length;
  root.replaceChildren(
    el("span", { class: "small muted" },
      s ? `${institutional} qualified · ${developing} developing in the latest scan` : "Latest scan results unavailable"),
    dataTag(source),
  );
}

function renderSignals(root, s, source) {
  if (!s) { root.replaceChildren(el("div", { style: { padding: "16px" } }, unloadedState(source))); return; }
  const signals = (s.signals || []).slice(0, 4);
  if (!signals.length) {
    root.replaceChildren(emptyState({
      title: "No qualified signals in this scan",
      text: `All ${s.total_scanned ?? 0} symbols were evaluated and none passed all six rules. This is a valid outcome, not an error.`,
      iconName: "radar",
    }));
    return;
  }
  root.replaceChildren(...signals.map((sig) => signalCard(sig, { source, onOpen: () => navigate(`/app/signals/${encodeURIComponent(sig.symbol)}`) })));
}

function renderActivity(root, closed, p, source) {
  const head = el("div", { class: "row-between", style: { marginBottom: "10px" } },
    el("span", { class: "xs dim" }, "Closed today"), dataTag(source));
  if (!p) { root.replaceChildren(head, unloadedState(source)); return; }
  if (!closed.length) {
    root.replaceChildren(head, emptyState({ title: "No closed positions today", text: "Trades closed by target, stop or end-of-day square-off will appear here.", iconName: "clock" }));
    return;
  }
  root.replaceChildren(head, el("div", { class: "activity" },
    ...closed.slice(0, 6).map((t) => el("div", { class: "activity__item" },
      el("div", { class: "activity__dot" }, icon(t.status === "TARGET_HIT" ? "check" : t.status === "SL_HIT" ? "close" : "minus")),
      el("div", { class: "activity__body" },
        el("b", {}, t.symbol.replace(".NS", "")), " ", statusBadge(t.status).textContent, " at ", el("span", { class: "mono" }, inr(t.exit_price)),
        el("div", { class: "xs dim" }, "Entry ", el("span", { class: "mono" }, inr(t.entry_price)), " · Qty ", t.quantity),
      ),
      el("div", { class: "right" },
        pnlCell(t.realized_pnl),
        el("div", { class: "activity__time" }, timeOnly(t.closed_at)),
      ),
    )),
  ));
}

function renderMarket(root, m, source, s, scanSource) {
  if (!m) { root.replaceChildren(unloadedState(source)); return; }
  root.replaceChildren(
    el("div", { class: "row-between", style: { marginBottom: "12px" } },
      el("div", { class: "row" },
        el("i", { class: "pulse", style: m.is_market_open ? {} : { background: "var(--dim)", boxShadow: "none", animation: "none" } }),
        el("span", { class: "small strong" }, m.is_market_open ? "Market open" : "Market closed"),
      ),
      dataTag(source),
    ),
    kv([
      ["Regime", m.market_regime || EM_DASH],
      ["Signal window", m.is_signal_window ? "Open" : "Closed"],
      ["Server time (IST)", m.server_time_ist ? dateTime(m.server_time_ist) : EM_DASH],
    ]),
    el("div", { class: "row-between", style: { marginTop: "14px", marginBottom: "6px" } },
      el("span", { class: "xs dim" }, "Scan results"),
      dataTag(scanSource),
    ),
    kv([
      ["Symbols scanned", s ? String(s.total_scanned ?? EM_DASH) : EM_DASH],
      ["Scan time", s?.scan_timestamp ? relativeTime(s.scan_timestamp) : EM_DASH],
    ]),
    el("div", { class: "small dim", style: { marginTop: "12px" } },
      "Regime is Nifty 50 versus its own 15-minute 20-EMA. The gatekeeper rule blocks all long setups when it is not bullish."),
  );
}

function renderRisk(root, p, source) {
  if (!p) { root.replaceChildren(unloadedState(source)); return; }
  const open = p.open_positions || [];
  const totalRisk = open.reduce((sum, pos) => {
    const perUnit = pos.entry_price - pos.stop_loss;
    return sum + (perUnit > 0 ? perUnit * pos.quantity : 0);
  }, 0);
  const riskPct = p.virtual_capital ? (totalRisk / p.virtual_capital) * 100 : null;
  const avgRr = open.length
    ? open.reduce((sum, pos) => sum + (riskReward(pos.entry_price, pos.stop_loss, pos.target) || 0), 0) / open.length
    : null;

  root.replaceChildren(
    el("div", { class: "row-between", style: { marginBottom: "10px" } }, el("span", { class: "small muted" }, "Capital at risk if every stop fills"), dataTag(source)),
    el("div", { class: "stat__value stat__value--sm" }, inr(totalRisk, { decimals: 0 })),
    el("div", { class: "small dim", style: { marginBottom: "14px" } }, riskPct == null ? EM_DASH : `${num(riskPct, 2)}% of virtual capital`),
    el("div", { class: "progress", style: { marginBottom: "16px" } }, el("span", { style: { width: `${Math.min(100, riskPct || 0)}%` } })),
    kv([
      ["Open positions", String(open.length)],
      ["Average R:R", avgRr ? avgRr.toFixed(2) + " : 1" : EM_DASH],
      ["Available capital", inr(p.available_capital, { decimals: 0 })],
    ]),
  );
}

function renderUniverse(root, prices, source) {
  if (!prices.length) { root.replaceChildren(emptyState({ title: "No quotes returned", text: "The prices endpoint returned no rows.", iconName: "wifiOff" })); return; }
  root.replaceChildren(
    el("div", { class: "row-between", style: { marginBottom: "6px" } },
      el("span", { class: "xs dim" }, `${prices.length} instruments`), dataTag(source)),
    ...prices.slice(0, 6).map((q) => el("div", { class: "watch-row" },
      el("span", { class: "small" }, q.symbol.replace(".NS", "")),
      el("span", { class: "mono small" }, inr(q.last_price)),
      el("span", { class: `mono small ${tone(q.change_pct)}` }, pct(q.change_pct)),
    )),
    el("div", { class: "xs dim", style: { marginTop: "8px" } }, "Quotes come from the server-side 15m candle fetch, not a live tick feed."),
  );
}

function renderTiers(root, s, source) {
  if (!s) { root.replaceChildren(unloadedState(source)); return; }
  const institutional = (s.signals || []).length;
  const developing = (s.developing_signals || []).length;
  const total = s.total_scanned || 0;
  const other = Math.max(0, total - institutional - developing);
  root.replaceChildren(
    el("div", { class: "row", style: { gap: "16px", alignItems: "center" } },
      donut([
        { label: "Institutional", value: institutional, color: "#34e5a4" },
        { label: "Developing", value: developing, color: "#f5b23c" },
        { label: "Weak / no data", value: other, color: "#28394d" },
      ], { size: 122, thickness: 12, centerValue: String(total), centerLabel: "scanned" }),
      el("div", { class: "stack", style: { gap: "9px" } },
        legendRow("#34e5a4", "Institutional", institutional),
        legendRow("#f5b23c", "Developing", developing),
        legendRow("#28394d", "Weak / no data", other),
      ),
    ),
    el("div", { style: { marginTop: "10px" } }, dataTag(source)),
  );
}

/* A section with no data must name why: a failed request is not a sign-in
   problem, and neither is ever described as a demo fixture. */
function unloadedState(source) {
  return source === "auth"
    ? authState()
    : errorState("This section could not reach the backend.", { retry: () => location.reload() });
}

function legendRow(color, label, value) {
  return el("div", { class: "row", style: { gap: "7px" } },
    el("i", { style: { width: "7px", height: "7px", borderRadius: "2px", background: color, display: "block" } }),
    el("span", { class: "small muted grow" }, label),
    el("span", { class: "small mono" }, String(value)),
  );
}

/* ==================== LIVE SIGNALS ==================== */
export function SignalsPage() {
  const loadPage = pageLoader();
  const body = el("div", { class: "stack", style: { gap: "var(--sp-4)" } });
  const summary = el("div", { class: "stat-grid" });

  (async () => {
    const scan = await loadPage(() => api.signals(), () => null);
    const diag = await loadPage(() => api.diagnostics(), () => null);
    const s = scan.data;

    if (!s) { body.replaceChildren(scan.source === "auth" ? authState() : errorState(scan.error)); return; }

    summary.replaceChildren(
      stat({ label: "Market regime", value: s.market_regime || EM_DASH, meta: "Nifty vs 15m 20-EMA", source: scan.source }),
      stat({ label: "Scanned", value: String(s.total_scanned ?? 0), meta: "stocks + ETFs", source: scan.source }),
      stat({ label: "Institutional", value: String((s.signals || []).length), meta: "6 / 6 rules", source: scan.source, accent: true }),
      stat({ label: "Developing", value: String((s.developing_signals || []).length), meta: "4–5 / 6 rules", source: scan.source }),
      stat({ label: "Scan time", value: s.scan_timestamp ? timeOnly(s.scan_timestamp) : EM_DASH, meta: s.scan_timestamp ? relativeTime(s.scan_timestamp) : "—", source: scan.source }),
    );

    const institutional = s.signals || [];
    const developing = s.developing_signals || [];

    body.replaceChildren(
      card({
        title: "Institutional signals",
        subtitle: "All six rules passed. Persisted to signal history and broadcast over the websocket.",
        source: scan.source,
        body: institutional.length
          ? el("div", { class: "signal-grid" }, ...institutional.map((sig) => signalCard(sig, { source: scan.source, onOpen: () => navigate(`/app/signals/${encodeURIComponent(sig.symbol)}`) })))
          : emptyState({ title: "No institutional signals this scan", text: "The engine evaluated the full universe and no symbol passed all six rules. Check diagnostics for the closest misses.", iconName: "radar" }),
        flush: true,
      }),
      card({
        title: "Developing setups",
        subtitle: "Four or five rules passed. Not a tradeable signal — shown for visibility only.",
        source: scan.source,
        body: developing.length
          ? el("div", { class: "signal-grid" }, ...developing.map((sig) => signalCard(sig, { source: scan.source, onOpen: () => navigate(`/app/signals/${encodeURIComponent(sig.symbol)}`) })))
          : emptyState({ title: "No developing setups", text: "Nothing scored in the 4/6–5/6 band this scan.", iconName: "layers" }),
        flush: true,
      }),
      card({
        title: "Why signals did not fire",
        subtitle: "The two closest near-misses from the diagnostics table",
        source: diag.source,
        actions: [el("a", { class: "btn btn--sm btn--ghost", href: "/app/diagnostics" }, "All diagnostics", icon("chevronRight"))],
        body: nearMissTable(diag.data, diag.source),
      }),
      notice(el("span", {}, el("b", {}, "Score disclosure: "), "the setup strength score is a weighted composite of rule strengths on a 0–100 scale. It is not a calibrated probability of a winning trade.")),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Live signals",
      description: "The current scan's qualified setups, developing near-misses and the reasons behind them.",
      actions: [el("a", { class: "btn btn--sm", href: "/app/diagnostics" }, icon("gauge"), "Diagnostics")],
    }),
    summary,
    body,
  );
}

function nearMissTable(diag, source) {
  if (!diag || !diag.diagnostics) return emptyState({ title: "Diagnostics unavailable", text: "No scan diagnostics have been computed yet.", iconName: "gauge" });
  const rows = diag.diagnostics
    .filter((d) => d.data_available)
    .sort((a, b) => b.rules_passed_count - a.rules_passed_count)
    .slice(0, 3);
  return table({
    compact: true,
    columns: [
      { label: "Symbol", render: (d) => el("span", { class: "sym" }, d.symbol.replace(".NS", ""), el("small", {}, d.asset_type)) },
      { label: "Tier", render: (d) => statusBadge(d.tier) },
      { label: "Rules", render: (d) => el("span", { class: "mono" }, `${d.rules_passed_count} / ${d.total_rules}`) },
      { label: "Blocking rule", render: (d) => {
        const failed = (d.rules || []).find((r) => !r.passed);
        return el("span", { class: "small muted" }, failed ? `${prettyRuleId(failed.rule_id)} — ${failed.detail}` : "All passed");
      } },
    ],
    rows,
  });
}

/* ==================== SIGNAL DETAIL ==================== */
export function SignalDetailPage(params) {
  const loadPage = pageLoader();
  const symbol = params.symbol || "";
  const body = el("div", { class: "stack", style: { gap: "var(--sp-4)" } });

  (async () => {
    const [scan, diag, history] = await Promise.all([
      loadPage(() => api.signals(), () => null),
      loadPage(() => api.diagnostics(), () => null),
      loadPage(() => api.signalHistory(100), () => null),
    ]);

    const pool = [...(scan.data?.signals || []), ...(scan.data?.developing_signals || [])];
    const match = pool.find((s) => s.symbol === symbol) || (scan.data?.signals || [])[0];
    const historical = (history.data || []).filter((h) => h.symbol === symbol);
    const sig = match || historical[0];
    const diagRow = (diag.data?.diagnostics || []).find((d) => d.symbol === (sig?.symbol || symbol));

    if (!sig) {
      body.replaceChildren(emptyState({
        title: `No signal data for ${symbol || "this symbol"}`,
        text: "The symbol is not in the current scan output and has no stored signal history. It may not have produced a setup yet.",
        action: el("a", { class: "btn btn--sm", href: "/app/signals" }, "Back to signals"),
        iconName: "search",
      }));
      return;
    }

    const rr = riskReward(sig.entry_price, sig.stop_loss, sig.target);

    body.replaceChildren(
      el("div", { class: "row", style: { gap: "8px" } },
        el("a", { class: "btn btn--sm btn--ghost", href: "/app/signals" }, icon("chevronLeft"), "Signals"),
        badge(sig.tier || "INSTITUTIONAL", sig.tier === "DEVELOPING" ? "warn" : "success"),
        dataTag(scan.source),
      ),
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          el("div", { class: "card" },
            el("div", { class: "row-between", style: { marginBottom: "16px" } },
              el("div", {},
                el("h2", { style: { fontSize: "var(--fs-24)" } }, sig.symbol.replace(".NS", ""), el("span", { class: "dim", style: { fontSize: "var(--fs-14)", fontWeight: "400" } }, "  .NS")),
                el("div", { class: "row", style: { marginTop: "8px" } },
                  badge(sig.signal_type || "BUY", "success"), badge(sig.asset_type || "STOCK"), badge("15m"),
                ),
              ),
              el("div", { class: "right" },
                el("div", { class: "stat__value" }, inr(sig.entry_price)),
                el("div", { class: "xs dim" }, "entry price"),
              ),
            ),
            el("div", { class: "grid grid--4", style: { gap: "1px", background: "var(--line)", border: "1px solid var(--line)", borderRadius: "var(--r-sm)", overflow: "hidden" } },
              ...[["Stop loss", inr(sig.stop_loss)], ["Target", inr(sig.target)], ["Risk : reward", rr ? `${rr.toFixed(2)} : 1` : EM_DASH], ["Setup score", sig.strength_score != null ? `${sig.strength_score} / 100` : EM_DASH]]
                .map(([label, value]) => el("div", { style: { background: "var(--bg-elev)", padding: "12px" } },
                  el("div", { class: "xs dim upper" }, label),
                  el("div", { class: "mono strong", style: { marginTop: "4px" } }, value),
                )),
            ),
            el("div", { class: "scroller", style: { marginTop: "16px" } }),
            el("div", { class: "grid grid--3", style: { marginTop: "16px" } },
              metric("ATR (14)", sig.atr_value),
              metric("RSI (14)", sig.rsi_value),
              metric("VWAP", sig.vwap_value),
              metric("Relative volume", sig.volume_ratio != null ? sig.volume_ratio + "×" : EM_DASH),
              metric("Market regime", sig.market_regime || EM_DASH),
              metric("Sector proxy", sig.sector_proxy ? sig.sector_proxy.replace(".NS", "") : EM_DASH),
            ),
            el("div", { class: "notice", style: { marginTop: "16px" } },
              icon("info"),
              el("div", { class: "small" },
                "Generated ", dateTime(sig.generated_at), ". Outcome: ", el("b", {}, sig.outcome || "OPEN"),
                sig.mtf_confirmed != null ? el("span", {}, " · multi-timeframe ", el("b", {}, sig.mtf_confirmed ? "confirmed" : "unconfirmed")) : null,
                sig.sector_relative_strength_pct != null ? el("span", {}, " · sector RS ", el("b", {}, pct(sig.sector_relative_strength_pct))) : null,
              ),
            ),
          ),
          card({
            title: "Rule evaluation",
            subtitle: diagRow ? "Per-rule detail from the diagnostics table" : "Detailed diagnostics are not available for this symbol yet",
            source: diag.source,
            body: diagRow ? ruleDetail(diagRow) : emptyState({ title: "No diagnostic row", text: "Run a scan to populate rule-level detail for this symbol.", iconName: "gauge" }),
          }),
        ),
        el("div", { class: "dash-col" },
          card({ title: "Trade plan", body: tradePlan(sig, rr) }),
          card({
            title: "Signal history",
            subtitle: `${historical.length} stored signal${historical.length === 1 ? "" : "s"} for this symbol`,
            source: history.source,
            body: historical.length
              ? table({
                  compact: true,
                  columns: [
                    { label: "Time", render: (h) => el("span", { class: "small mono" }, timeOnly(h.generated_at)) },
                    { label: "Entry", align: "right", render: (h) => el("span", { class: "mono" }, inr(h.entry_price)) },
                    { label: "Tier", render: (h) => statusBadge(h.tier) },
                  ],
                  rows: historical.slice(0, 8),
                })
              : emptyState({ title: "No stored history", text: "Only institutional signals are persisted automatically.", iconName: "clock" }),
          }),
          notice(el("span", {}, el("b", {}, "Paper only. "), "This plan is a simulation input. JAYU cannot route an order to a broker."), "warn"),
        ),
      ),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Signal detail", description: `Full evidence for ${symbol.replace(".NS", "")} — prices, rules and plan.` }),
    body,
  );
}

function metric(label, value) {
  return el("div", {},
    el("div", { class: "xs dim upper" }, label),
    el("div", { class: "mono small", style: { marginTop: "3px" } }, typeof value === "number" ? num(value, 2) : (value ?? EM_DASH)),
  );
}

function ruleDetail(row) {
  return el("div", { class: "stack", style: { gap: "0" } },
    ...(row.rules || []).map((r) => el("div", { class: "diag-rule" },
      el("b", { class: r.passed ? "pos" : "neg" }, r.passed ? "✓ " : "✕ ", prettyRuleId(r.rule_id)),
      el("span", { class: "muted small" }, r.detail),
    )),
    el("div", { class: "row-between", style: { marginTop: "12px", paddingTop: "12px", borderTop: "1px solid var(--line)" } },
      el("span", { class: "small muted" }, "Rules passed"),
      el("span", { class: "mono" }, `${row.rules_passed_count} / ${row.total_rules}`),
    ),
  );
}

function tradePlan(sig, rr) {
  const risk = Math.max(0, (sig.entry_price || 0) - (sig.stop_loss || 0));
  const reward = Math.max(0, (sig.target || 0) - (sig.entry_price || 0));
  return el("div", { class: "stack", style: { gap: "14px" } },
    kv([
      ["Entry", inr(sig.entry_price)],
      ["Stop loss", inr(sig.stop_loss)],
      ["Target", inr(sig.target)],
      ["Risk / unit", inr(risk)],
      ["Reward / unit", inr(reward)],
      ["R : R", rr ? `${rr.toFixed(2)} : 1` : EM_DASH],
      ["Timeframe", "15 minutes"],
      ["Status", sig.outcome || "OPEN"],
    ]),
    el("div", { class: "small dim" }, "Position size is calculated by the backend using available capital and the stop distance. The UI does not compute or suggest a quantity."),
  );
}
