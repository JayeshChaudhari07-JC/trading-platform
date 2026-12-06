import { el, icon } from "../../lib/dom.js";
import { api } from "../../lib/api.js";
import { pageLoader } from "../../lib/data.js";
import { demoPortfolio, demoTradeHistory, demoPrices } from "../../lib/demo.js";
import { inr, num, pct, signedInr, tone, dateOnly, dateTime, timeOnly, riskReward, EM_DASH } from "../../lib/format.js";
import { card, stat, dataTag, badge, emptyState, authState, errorState, table, notice, kv, statusBadge, pnlCell, pctCell, pageHead, segmented } from "../../ui.js";
import { barChart, donut, lineChart } from "../../lib/charts.js";

/* ==================== OPEN POSITIONS ==================== */
export function PositionsPage() {
  const loadPage = pageLoader();
  const statsRow = el("div", { class: "stat-grid" });
  const body = el("div");

  (async () => {
    const [portfolio, valuation] = await Promise.all([
      loadPage(() => api.portfolio(), () => demoPortfolio),
      loadPage(() => api.portfolioValuation(), () => null),
    ]);
    const p = portfolio.data;
    if (!p) { body.replaceChildren(portfolio.source === "auth" ? authState() : errorState(portfolio.error)); return; }

    const open = p.open_positions || [];
    const risk = open.reduce((sum, pos) => sum + Math.max(0, (pos.entry_price - pos.stop_loss) * pos.quantity), 0);
    const exposure = open.reduce((sum, pos) => sum + pos.entry_price * pos.quantity, 0);
    const valuationData = valuation.data;
    const valuationById = new Map((valuationData?.open_positions || []).map((v) => [v.id, v]));
    const totalUnrealized = valuationData?.total_unrealized_pnl || 0;
    const missingPrices = (valuationData?.open_positions || []).filter((v) => !v.price_available);

    statsRow.replaceChildren(
      stat({ label: "Open positions", value: String(open.length), meta: "paper", source: portfolio.source, accent: true }),
      stat({ label: "Capital deployed", value: inr(exposure, { decimals: 0 }), meta: `${pct(p.virtual_capital ? (exposure / p.virtual_capital) * 100 : null)} of capital`, source: portfolio.source }),
      stat({ label: "Unrealised P&L", value: signedInr(totalUnrealized), meta: valuation.source === "live" ? "mark-to-market" : "unavailable", source: valuation.source, trend: totalUnrealized }),
      stat({ label: "Available", value: inr(p.available_capital, { decimals: 0 }), meta: "not committed", source: portfolio.source }),
    );

    body.replaceChildren(
      card({
        title: "Open paper positions",
        subtitle: "Unrealised P&L uses the server valuation endpoint and is shown only when a current price is available.",
        source: portfolio.source,
        flush: true,
        body: open.length
          ? table({
              columns: [
                { label: "Symbol", render: (pos) => el("span", { class: "sym" }, pos.symbol.replace(".NS", ""), el("small", {}, "qty " + pos.quantity)) },
                { label: "Entry", align: "right", render: (pos) => el("span", { class: "mono" }, inr(pos.entry_price)) },
                { label: "Current", align: "right", render: (pos) => {
                  const v = valuationById.get(pos.id);
                  return el("span", { class: "mono" }, v?.price_available ? inr(v.current_price) : EM_DASH);
                } },
                { label: "Unrealised P&L", align: "right", render: (pos) => {
                  const v = valuationById.get(pos.id);
                  return v?.price_available ? pnlCell(v.unrealized_pnl) : el("span", { class: "mono muted" }, EM_DASH);
                } },
                { label: "Stop", align: "right", render: (pos) => el("span", { class: "mono neg" }, inr(pos.stop_loss)) },
                { label: "Target", align: "right", render: (pos) => el("span", { class: "mono pos" }, inr(pos.target)) },
                { label: "R:R", align: "right", render: (pos) => {
                  const rr = riskReward(pos.entry_price, pos.stop_loss, pos.target);
                  return el("span", { class: "mono" }, rr ? rr.toFixed(2) : EM_DASH);
                } },
                { label: "Opened", render: (pos) => el("span", { class: "small muted" }, timeOnly(pos.opened_at)) },
                { label: "", align: "right", render: (pos) => el("button", { class: "btn btn--sm", onclick: async (e) => {
                  e.target.disabled = true;
                  e.target.textContent = "Closing…";
                  try {
                    await api.closePosition(pos.id);
                    window.location.reload();
                  } catch (err) {
                    e.target.disabled = false;
                    e.target.textContent = "Close";
                    alert(err.message || "Close failed");
                  }
                } }, "Close") },
              ],
              rows: open,
            })
          : emptyState({ title: "No open positions", text: "Positions opened from a qualified signal or a developing setup will appear here.", iconName: "briefcase" }),
        foot: el("div", { class: "row-between wrap" },
          el("span", { class: "small muted" }, "Close uses the server-resolved market price. Exits are handled server-side: stop first, then target, then 15:15 IST square-off."),
          missingPrices.length ? badge(`${missingPrices.length} missing price${missingPrices.length === 1 ? "" : "s"}`) : badge("Mark-to-market live"),
        ),
      }),
      ...(missingPrices.length ? [notice(el("span", {}, el("b", {}, "Some positions have no current price. "), "Their unrealised P&L is hidden until the market-data provider returns a fresh quote."), "warn")] : []),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Open positions", description: "Every simulated position currently holding capital.", actions: [el("a", { class: "btn btn--sm", href: "/app/history" }, icon("clock"), "Trade history")] }),
    statsRow,
    body,
  );
}

/* ==================== TRADE HISTORY ==================== */
export function HistoryPage() {
  const loadPage = pageLoader();
  const statsRow = el("div", { class: "stat-grid" });
  const body = el("div");
  const tableSlot = el("div");

  (async () => {
    const history = await loadPage(() => api.tradeHistory(100), () => demoTradeHistory);
    const rows = history.data || [];
    if (history.source === "error") { body.replaceChildren(errorState(history.error)); return; }

    const wins = rows.filter((r) => (r.realized_pnl || 0) > 0);
    const losses = rows.filter((r) => (r.realized_pnl || 0) < 0);
    const total = rows.reduce((s, r) => s + (r.realized_pnl || 0), 0);

    statsRow.replaceChildren(
      stat({ label: "Closed trades", value: String(rows.length), meta: "most recent 100", source: history.source }),
      stat({ label: "Realised P&L", value: signedInr(total), meta: "sum of closed trades", source: history.source, accent: true, trend: total }),
      stat({ label: "Winners", value: String(wins.length), meta: rows.length ? `${num((wins.length / rows.length) * 100, 1)}% win rate` : "—", source: history.source }),
      stat({ label: "Losers", value: String(losses.length), meta: "including stop-outs", source: history.source }),
    );

    let activeStatus = "ALL";
    let search = "";

    const renderTable = () => {
      const filtered = rows.filter((r) => (activeStatus === "ALL" || r.status === activeStatus) && (!search || r.symbol.toLowerCase().includes(search.toLowerCase())));
      tableSlot.replaceChildren(
        el("div", { class: "card card--flush" },
          el("div", { class: "card__body" },
            filtered.length
              ? table({
                  columns: [
                    { label: "Symbol", render: (r) => el("span", { class: "sym" }, r.symbol.replace(".NS", ""), el("small", {}, dateOnly(r.closed_at))) },
                    { label: "Entry", align: "right", render: (r) => el("span", { class: "mono" }, inr(r.entry_price)) },
                    { label: "Exit", align: "right", render: (r) => el("span", { class: "mono" }, inr(r.exit_price)) },
                    { label: "Qty", align: "right", render: (r) => el("span", { class: "mono" }, String(r.quantity)) },
                    { label: "P&L", align: "right", render: (r) => pnlCell(r.realized_pnl) },
                    { label: "Return", align: "right", render: (r) => pctCell(r.exit_price && r.entry_price ? ((r.exit_price - r.entry_price) / r.entry_price) * 100 : null) },
                    { label: "Outcome", render: (r) => statusBadge(r.status) },
                    { label: "Opened", render: (r) => el("span", { class: "small dim" }, timeOnly(r.opened_at)) },
                  ],
                  rows: filtered,
                })
              : emptyState({ title: "No trades match this filter", text: "Try a different outcome or clear the symbol search.", iconName: "filter" }),
          ),
        ),
        el("div", { class: "mt-3 small dim", style: { marginTop: "12px" } }, "History is read-only. It reflects the paper position table, not broker fills."),
      );
    };

    const statusOptions = [
      { id: "ALL", label: "All" }, { id: "TARGET_HIT", label: "Target hit" }, { id: "SL_HIT", label: "Stop hit" },
      { id: "EOD_EXIT", label: "EOD square-off" }, { id: "MANUALLY_CLOSED", label: "Manual close" },
    ];

    const seg = segmented(statusOptions, { active: "ALL", onChange: (id) => { activeStatus = id; renderTable(); } });
    const input = el("input", {
      class: "input", placeholder: "Filter by symbol…", style: { maxWidth: "220px" },
      oninput: (e) => { search = e.target.value; renderTable(); },
    });
    body.replaceChildren(
      el("div", { class: "row wrap", style: { marginBottom: "12px", gap: "8px" } }, seg, input, dataTag(history.source)),
      tableSlot,
    );
    renderTable();
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Trade history", description: "Closed paper positions with realised outcomes. Wins and losses are shown with equal weight.", actions: [el("a", { class: "btn btn--sm", href: "/app/analytics" }, icon("chart"), "Analytics")] }),
    statsRow,
    body,
  );
}

/* ==================== PORTFOLIO ==================== */
export function PortfolioPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });

  (async () => {
    const [portfolio, history, valuation] = await Promise.all([
      loadPage(() => api.portfolio(), () => demoPortfolio),
      loadPage(() => api.tradeHistory(100), () => demoTradeHistory),
      loadPage(() => api.portfolioValuation(), () => null),
    ]);
    const p = portfolio.data;
    if (!p) { body.replaceChildren(portfolio.source === "auth" ? authState() : errorState(portfolio.error)); return; }

    const open = p.open_positions || [];
    const deployed = open.reduce((s, pos) => s + pos.entry_price * pos.quantity, 0);
    const utilisation = p.virtual_capital ? (deployed / p.virtual_capital) * 100 : null;

    statsRow.replaceChildren(
      stat({ label: "Virtual capital", value: inr(p.virtual_capital, { decimals: 0 }), meta: "configured pool", source: portfolio.source, accent: true }),
      stat({ label: "Deployed", value: inr(deployed, { decimals: 0 }), meta: pct(utilisation), source: portfolio.source }),
      stat({ label: "Available", value: inr(p.available_capital, { decimals: 0 }), meta: "reserved for new positions", source: portfolio.source }),
      stat({ label: "Realised P&L", value: signedInr(p.total_realized_pnl), meta: `${p.total_trades} closed trades`, source: portfolio.source, trend: p.total_realized_pnl }),
      stat({ label: "Unrealised P&L", value: signedInr(valuation.data?.total_unrealized_pnl || 0), meta: "mark-to-market", source: valuation.source, trend: valuation.data?.total_unrealized_pnl || 0 }),
    );

    const labels = ["Trade 1", "", "", "Trade 9", "", "", "Trade 18", "", "", "Trade 27", "", "", "Trade 36", ""];
    const pnls = (history.data || []).slice(0, 36).reverse().map((r) => ({
      label: "",
      value: r.realized_pnl || 0,
      color: (r.realized_pnl || 0) >= 0 ? "#34e5a4" : "#ff6b7a",
    }));

    body.replaceChildren(
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Capital allocation",
            subtitle: "Deployed capital versus the virtual pool",
            source: portfolio.source,
            body: el("div", { class: "stack", style: { gap: "16px" } },
              el("div", { class: "row", style: { gap: "22px", alignItems: "center", flexWrap: "wrap" } },
                donut([
                  { label: "Deployed", value: deployed, color: "#34e5a4" },
                  { label: "Available", value: Math.max(0, p.available_capital), color: "#28394d" },
                ], { size: 148, thickness: 14, centerValue: pct(utilisation, 0), centerLabel: "deployed" }),
                el("div", { class: "stack", style: { gap: "10px", flex: "1 1 180px" } },
                  capitalRow("#34e5a4", "Deployed in positions", deployed),
                  capitalRow("#28394d", "Available capital", p.available_capital),
                  capitalRow("#5b8dff", "Realised P&L", p.total_realized_pnl),
                ),
              ),
              el("div", {},
                el("div", { class: "row-between small muted", style: { marginBottom: "6px" } },
                  el("span", {}, "Capital utilisation"), el("span", { class: "mono" }, pct(utilisation))),
                el("div", { class: "progress", style: { height: "7px" } }, el("span", { style: { width: `${Math.min(100, utilisation || 0)}%` } })),
              ),
            ),
          }),
          card({
            title: "Realised P&L by trade",
            subtitle: "Last 36 closed positions, oldest to newest",
            source: history.source,
            body: pnls.length
              ? el("div", { class: "chart-box" }, barChart(pnls, { width: 720, height: 180, signed: true, formatY: (v) => `₹${Math.round(v / 1000)}k` }))
              : emptyState({ title: "No closed trades yet", text: "The chart fills as positions are closed.", iconName: "chart" }),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Account state",
            body: kv([
              ["Virtual capital", inr(p.virtual_capital)],
              ["Available capital", inr(p.available_capital)],
              ["Realised P&L", signedInr(p.total_realized_pnl)],
              ["Total trades", String(p.total_trades)],
              ["Winning trades", String(p.winning_trades)],
              ["Win rate", `${num(p.win_rate_pct, 1)}%`],
              ["Open positions", String(open.length)],
              ["Closed today", String((p.closed_positions_today || []).length)],
            ]),
          }),
          notice(el("span", {}, el("b", {}, "No equity curve. "), "The backend stores per-trade outcomes, not a daily mark-to-market series, so an account-value chart cannot be drawn without inventing one. A daily snapshot job is a future backend task."), "warn"),
          card({
            title: "Closed today",
            body: (p.closed_positions_today || []).length
              ? el("div", { class: "activity" }, ...(p.closed_positions_today || []).map((t) => el("div", { class: "activity__item" },
                  el("div", { class: "activity__dot" }, icon("check")),
                  el("div", { class: "activity__body" }, el("b", {}, t.symbol.replace(".NS", "")), el("div", { class: "xs dim" }, statusBadge(t.status).textContent, " · ", timeOnly(t.closed_at))),
                  pnlCell(t.realized_pnl),
                )))
              : emptyState({ title: "Nothing closed today", text: "End-of-day square-off runs at 15:15 IST.", iconName: "clock" }),
          }),
        ),
      ),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Portfolio", description: "Capital, utilisation and realised outcomes for the single paper account.", actions: [el("a", { class: "btn btn--sm", href: "/app/positions" }, icon("briefcase"), "Positions")] }),
    statsRow,
    body,
  );
}

function capitalRow(color, label, value) {
  return el("div", { class: "row-between" },
    el("span", { class: "small muted row", style: { gap: "7px" } },
      el("i", { style: { width: "7px", height: "7px", borderRadius: "2px", background: color, display: "block" } }), label),
    el("span", { class: "mono small" }, inr(value, { decimals: 0 })),
  );
}

/* ==================== WATCHLIST ==================== */
export function WatchlistPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });
  let filter = "ALL";
  let query = "";

  const addInput = el("input", { class: "input", placeholder: "Add symbol (e.g. TCS.NS)", style: { maxWidth: "200px", height: "32px" } });

  const draw = (items) => {
    const filtered = (items || [])
      .filter((it) => filter === "ALL" || (it.quote && (it.quote.change_pct > 0 ? "GAINER" : "LOSER") === filter))
      .filter((it) => !query || it.symbol.toLowerCase().includes(query.toLowerCase()));
    const tableSlot = el("div");
    tableSlot.replaceChildren(
      filtered.length
        ? table({
            columns: [
              { label: "Symbol", render: (it) => el("span", { class: "sym" }, it.symbol.replace(".NS", ""), el("small", {}, it.notes || "")) },
              { label: "Last", align: "right", render: (it) => el("span", { class: "mono" }, it.quote && it.quote.last_price != null ? inr(it.quote.last_price) : EM_DASH) },
              { label: "Change", align: "right", render: (it) => el("span", { class: `mono ${tone(it.quote?.change_pct)}` }, it.quote && it.quote.change_pct != null ? pct(it.quote.change_pct) : EM_DASH) },
              { label: "Volume", align: "right", render: (it) => el("span", { class: "mono" }, it.quote && it.quote.volume != null ? Number(it.quote.volume).toLocaleString("en-IN") : EM_DASH) },
              { label: "Source", render: (it) => dataTag(it.quote?.source || "live") },
              { label: "", align: "right", render: (it) => el("button", { class: "btn btn--sm btn--ghost", onclick: async () => {
                try { await api.watchlistRemove(it.symbol); await reload(); } catch (e) { alert(e.message || "Remove failed"); }
              } }, "Remove") },
            ],
            rows: filtered,
          })
        : emptyState({ title: "No watchlist items", text: "Add a symbol to start tracking quotes.", iconName: "search" }),
    );

    body.replaceChildren(
      card({
        title: "Watchlist",
        subtitle: "Persisted server-side. Quotes are delayed (Yahoo Finance).",
        source: (items && items[0]?.quote?.source) || "live",
        actions: [
          el("input", { class: "input", placeholder: "Search…", style: { maxWidth: "160px", height: "32px" }, oninput: (e) => { query = e.target.value; draw(items); } }),
        ],
        body: tableSlot,
        flush: true,
        foot: el("div", { class: "row-between wrap", style: { gap: "8px" } },
          el("div", { class: "row", style: { gap: "8px" } },
            addInput,
            el("button", { class: "btn btn--sm btn--primary", onclick: async () => {
              try { await api.watchlistAdd(addInput.value.trim()); addInput.value = ""; await reload(); }
              catch (e) { alert(e.message || "Add failed"); }
            } }, icon("plus"), "Add"),
          ),
          el("span", { class: "xs dim" }, "Symbol validation uses the market-data provider."),
        ),
      }),
    );
  };

  const reload = async () => {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    statsRow.replaceChildren(el("div", { class: "skeleton skeleton--block" }));
    const res = await loadPage(() => api.watchlistQuotes(), () => ({ items: [] }));
    const items = res.data?.items || [];
    const gainers = items.filter((it) => (it.quote?.change_pct || 0) > 0).length;
    const losers = items.filter((it) => (it.quote?.change_pct || 0) < 0).length;
    statsRow.replaceChildren(
      stat({ label: "Instruments", value: String(items.length), meta: "watchlist", source: res.source, accent: true }),
      stat({ label: "Advancing", value: String(gainers), meta: "last candle", source: res.source }),
      stat({ label: "Declining", value: String(losers), meta: "last candle", source: res.source }),
      stat({ label: "Unchanged", value: String(items.length - gainers - losers), meta: "flat", source: res.source }),
    );
    if (res.source === "error" || !items.length) {
      body.replaceChildren(res.source === "auth" ? authState() : (items.length ? null : emptyState({ title: "Watchlist empty", text: "Add a symbol to start tracking.", iconName: "search" })));
      if (items.length) draw(items);
      return;
    }
    draw(items);
  };

  setTimeout(reload);

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Watchlist", description: "Your persisted watchlist with live (delayed) quotes." }),
    statsRow,
    body,
  );
}
PY
/* ==================== ANALYTICS ==================== */
export function AnalyticsPage() {
  const loadPage = pageLoader();
  const statsRow = el("div", { class: "stat-grid" });
  const body = el("div");

  (async () => {
    const [history, analytics] = await Promise.all([
      loadPage(() => api.tradeHistory(200), () => demoTradeHistory),
      loadPage(() => api.analyticsPerformance(), () => null),
    ]);
    const rows = (history.data || []).filter((r) => r.realized_pnl != null);
    if (!rows.length) { body.replaceChildren(history.source === "error" ? errorState(history.error) : emptyState({ title: "Not enough closed trades", text: "Analytics need at least one closed position with a realised P&L.", iconName: "chart" })); return; }

    const wins = rows.filter((r) => r.realized_pnl > 0);
    const losses = rows.filter((r) => r.realized_pnl < 0);
    const grossWin = wins.reduce((s, r) => s + r.realized_pnl, 0);
    const grossLoss = Math.abs(losses.reduce((s, r) => s + r.realized_pnl, 0));
    const profitFactor = grossLoss ? grossWin / grossLoss : null;
    const avgWin = wins.length ? grossWin / wins.length : null;
    const avgLoss = losses.length ? grossLoss / losses.length : null;
    const expectancy = (rows.length ? (grossWin - grossLoss) / rows.length : null);
    const best = Math.max(...rows.map((r) => r.realized_pnl));
    const worst = Math.min(...rows.map((r) => r.realized_pnl));

    const bySymbol = {};
    rows.forEach((r) => {
      bySymbol[r.symbol] = bySymbol[r.symbol] || { symbol: r.symbol, trades: 0, pnl: 0, wins: 0 };
      bySymbol[r.symbol].trades += 1;
      bySymbol[r.symbol].pnl += r.realized_pnl;
      if (r.realized_pnl > 0) bySymbol[r.symbol].wins += 1;
    });
    const symbolRows = Object.values(bySymbol).sort((a, b) => b.pnl - a.pnl);

    const metrics = analytics.data;
    statsRow.replaceChildren(
      stat({ label: "Net realised P&L", value: signedInr(metrics?.total_realized_pnl ?? (grossWin - grossLoss)), meta: `${metrics?.total_trades ?? rows.length} closed trades`, source: metrics ? analytics.source : history.source, accent: true, trend: metrics?.total_realized_pnl ?? (grossWin - grossLoss) }),
      stat({ label: "Profit factor", value: metrics?.profit_factor != null ? Number(metrics.profit_factor).toFixed(2) : (profitFactor ? profitFactor.toFixed(2) : EM_DASH), meta: "gross win ÷ gross loss", source: metrics ? analytics.source : history.source }),
      stat({ label: "Average win / loss", value: `${inr(metrics?.average_win)} / ${inr(metrics?.average_loss)}`, meta: "per closed trade", source: metrics ? analytics.source : history.source }),
      stat({ label: "Win rate", value: `${num((metrics?.win_rate_pct ?? ((wins.length / rows.length) * 100)), 1)}%`, meta: `${metrics?.winning_trades ?? wins.length}W / ${metrics?.losing_trades ?? losses.length}L`, source: metrics ? analytics.source : history.source }),
    );

    body.replaceChildren(
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Trade outcomes",
            subtitle: "Realised P&L per closed position",
            source: history.source,
            body: el("div", { class: "chart-box" }, barChart(rows.slice(0, 40).reverse().map((r) => ({
              label: "", value: r.realized_pnl, color: r.realized_pnl >= 0 ? "#34e5a4" : "#ff6b7a",
            })), { width: 720, height: 200, signed: true, formatY: (v) => `₹${Math.round(v / 1000)}k` })),
          }),
          card({
            title: "Performance by symbol",
            subtitle: "Derived from closed trade history",
            source: history.source,
            body: table({
              compact: true,
              columns: [
                { label: "Symbol", render: (r) => el("span", { class: "sym" }, r.symbol.replace(".NS", "")) },
                { label: "Trades", align: "right", render: (r) => el("span", { class: "mono" }, String(r.trades)) },
                { label: "Wins", align: "right", render: (r) => el("span", { class: "mono" }, String(r.wins)) },
                { label: "Win rate", align: "right", render: (r) => el("span", { class: "mono" }, `${num((r.wins / r.trades) * 100, 0)}%`) },
                { label: "Net P&L", align: "right", render: (r) => pnlCell(r.pnl) },
              ],
              rows: symbolRows,
            }),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Distribution",
            body: el("div", { class: "stack", style: { gap: "14px" } },
              el("div", { class: "row", style: { gap: "20px", alignItems: "center", flexWrap: "wrap" } },
                donut([
                  { label: "Wins", value: wins.length, color: "#34e5a4" },
                  { label: "Losses", value: losses.length, color: "#ff6b7a" },
                ], { size: 132, thickness: 13, centerValue: `${num((wins.length / rows.length) * 100, 0)}%`, centerLabel: "win rate" }),
                el("div", { class: "stack", style: { gap: "9px", flex: "1 1 150px" } },
                  capitalRow("#34e5a4", "Winning trades", wins.length),
                  capitalRow("#ff6b7a", "Losing trades", losses.length),
                ),
              ),
              el("div", { class: "divider" }),
              kv([
                ["Average win", inr(avgWin)],
                ["Average loss", inr(avgLoss)],
                ["Best trade", signedInr(best)],
                ["Worst trade", signedInr(worst)],
                ["Gross profit", inr(grossWin)],
                ["Gross loss", inr(grossLoss)],
              ]),
            ),
          }),
          notice(el("span", {}, el("b", {}, "Limits of this analysis. "), "Figures come only from closed paper positions. There is no daily equity series, no benchmark comparison and no risk-adjusted ratio, because the backend does not store the inputs needed to compute them. Backtest results are excluded."), "warn"),
        ),
      ),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Performance analytics", description: "Outcome statistics computed from the paper trade history — nothing estimated.", actions: [el("a", { class: "btn btn--sm", href: "/app/history" }, icon("clock"), "Trade history")] }),
    statsRow,
    body,
  );
}
