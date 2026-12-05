/*
 * Demo fixtures for previewing UI states when the backend is unreachable or the
 * session is not established. Every screen that reads from here renders a visible
 * DEMO DATA tag — nothing in this file is presented as a live market value.
 *
 * Field names mirror the real Pydantic schemas in app/schemas/* exactly.
 */

const now = Date.now();
const iso = (minutesAgo = 0) => new Date(now - minutesAgo * 60000).toISOString();

const baseSignal = {
  asset_type: "STOCK", signal_type: "BUY", market_regime: "BULLISH",
  outcome: "OPEN", tier: "INSTITUTIONAL", rules_passed_count: 6, total_rules: 6,
};

export const demoSignals = [
  {
    ...baseSignal, id: 9021, symbol: "RELIANCE.NS", entry_price: 2894.5, stop_loss: 2878.2, target: 2927.1,
    atr_value: 16.3, rsi_value: 54.8, vwap_value: 2887.4, volume_ratio: 1.82, strength_score: 86,
    sector_proxy: "NIFTYBEES.NS", sector_relative_strength_pct: 1.4, mtf_confirmed: true,
    trend_score: 88, volume_score: 82, momentum_score: 79, vwap_score: 90, market_score: 74,
    rules_passed: ["RULE_VWAP", "RULE_ATR_BREAKOUT", "RULE_VOLUME", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"],
    generated_at: iso(3),
  },
  {
    ...baseSignal, id: 9020, symbol: "ICICIBANK.NS", entry_price: 1284.9, stop_loss: 1276.4, target: 1301.8,
    atr_value: 8.6, rsi_value: 56.1, vwap_value: 1281.2, volume_ratio: 1.64, strength_score: 81,
    sector_proxy: "BANKBEES.NS", sector_relative_strength_pct: 0.9, mtf_confirmed: true,
    trend_score: 82, volume_score: 76, momentum_score: 80, vwap_score: 84, market_score: 74,
    rules_passed: ["RULE_VWAP", "RULE_ATR_BREAKOUT", "RULE_VOLUME", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"],
    generated_at: iso(11),
  },
  {
    ...baseSignal, id: 9018, symbol: "INFY.NS", entry_price: 1812.4, stop_loss: 1800.1, target: 1836.9,
    atr_value: 9.8, rsi_value: 52.4, vwap_value: 1809.6, volume_ratio: 1.48, strength_score: 77,
    sector_proxy: "ITBEES.NS", sector_relative_strength_pct: 0.4, mtf_confirmed: true,
    trend_score: 74, volume_score: 71, momentum_score: 78, vwap_score: 80, market_score: 74,
    rules_passed: ["RULE_VWAP", "RULE_ATR_BREAKOUT", "RULE_VOLUME", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"],
    generated_at: iso(26),
  },
  {
    ...baseSignal, id: 9015, symbol: "TATAMOTORS.NS", entry_price: 968.2, stop_loss: 959.4, target: 985.6,
    atr_value: 7.1, rsi_value: 58.9, vwap_value: 964.8, volume_ratio: 2.06, strength_score: 84,
    sector_proxy: "NIFTYBEES.NS", sector_relative_strength_pct: 2.1, mtf_confirmed: true,
    trend_score: 86, volume_score: 91, momentum_score: 76, vwap_score: 82, market_score: 74,
    rules_passed: ["RULE_VWAP", "RULE_ATR_BREAKOUT", "RULE_VOLUME", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"],
    generated_at: iso(42),
  },
];

export const demoDeveloping = [
  {
    ...baseSignal, id: 0, symbol: "SBIN.NS", tier: "DEVELOPING", rules_passed_count: 5, outcome: "CANDIDATE",
    entry_price: 812.6, stop_loss: 805.9, target: 826.4, atr_value: 5.4, rsi_value: 51.2, vwap_value: 811.1,
    volume_ratio: 1.39, strength_score: 71, sector_proxy: "BANKBEES.NS", sector_relative_strength_pct: 0.2,
    mtf_confirmed: false, trend_score: 72, volume_score: 64, momentum_score: 74, vwap_score: 70, market_score: 74,
    rules_passed: ["RULE_VWAP", "RULE_ATR_BREAKOUT", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"],
    generated_at: iso(5),
  },
  {
    ...baseSignal, id: 0, symbol: "HINDUNILVR.NS", tier: "DEVELOPING", rules_passed_count: 4, outcome: "CANDIDATE",
    entry_price: 2418.0, stop_loss: 2401.8, target: 2452.5, atr_value: 13.2, rsi_value: 49.6, vwap_value: 2415.2,
    volume_ratio: 1.22, strength_score: 61, sector_proxy: "NIFTYBEES.NS", sector_relative_strength_pct: -0.3,
    mtf_confirmed: false, trend_score: 58, volume_score: 55, momentum_score: 66, vwap_score: 62, market_score: 74,
    rules_passed: ["RULE_VWAP", "RULE_MARKET_TREND", "RULE_RSI", "RULE_SECTOR"],
    generated_at: iso(5),
  },
];

export const demoScan = {
  scan_timestamp: iso(4),
  market_regime: "BULLISH",
  total_scanned: 140,
  signals: demoSignals,
  developing_signals: demoDeveloping,
};

export const demoPortfolio = {
  virtual_capital: 500000,
  available_capital: 318420.5,
  total_realized_pnl: 18420.5,
  total_trades: 46,
  winning_trades: 29,
  win_rate_pct: 63.0,
  open_positions: [
    { id: 3311, symbol: "RELIANCE.NS", entry_price: 2884.2, quantity: 34, stop_loss: 2868.0, target: 2916.4, status: "OPEN", exit_price: null, realized_pnl: null, opened_at: iso(52), closed_at: null },
    { id: 3310, symbol: "ICICIBANK.NS", entry_price: 1276.4, quantity: 78, stop_loss: 1268.1, target: 1293.0, status: "OPEN", exit_price: null, realized_pnl: null, opened_at: iso(96), closed_at: null },
    { id: 3308, symbol: "TATAMOTORS.NS", entry_price: 961.8, quantity: 104, stop_loss: 953.1, target: 979.2, status: "OPEN", exit_price: null, realized_pnl: null, opened_at: iso(131), closed_at: null },
  ],
  closed_positions_today: [
    { id: 3307, symbol: "INFY.NS", entry_price: 1806.2, quantity: 55, stop_loss: 1794.0, target: 1830.6, status: "TARGET_HIT", exit_price: 1830.0, realized_pnl: 1309.0, opened_at: iso(210), closed_at: iso(64) },
    { id: 3305, symbol: "SBIN.NS", entry_price: 809.4, quantity: 123, stop_loss: 802.6, target: 823.0, status: "STOP_HIT", exit_price: 802.6, realized_pnl: -836.4, opened_at: iso(268), closed_at: iso(142) },
    { id: 3302, symbol: "BHARTIARTL.NS", entry_price: 1584.1, quantity: 63, stop_loss: 1570.2, target: 1611.9, status: "EOD_SQUARE_OFF", exit_price: 1596.4, realized_pnl: 774.9, opened_at: iso(330), closed_at: iso(186) },
  ],
};

export const demoTradeHistory = [
  { id: 3307, symbol: "INFY.NS", entry_price: 1806.2, quantity: 55, stop_loss: 1794.0, target: 1830.6, status: "TARGET_HIT", exit_price: 1830.0, realized_pnl: 1309.0, opened_at: iso(210), closed_at: iso(64) },
  { id: 3306, symbol: "HDFCBANK.NS", entry_price: 1724.8, quantity: 57, stop_loss: 1712.4, target: 1749.6, exit_price: 1741.2, status: "MANUALLY_CLOSED", realized_pnl: 934.8, opened_at: iso(240), closed_at: iso(101) },
  { id: 3305, symbol: "SBIN.NS", entry_price: 809.4, quantity: 123, stop_loss: 802.6, target: 823.0, exit_price: 802.6, status: "STOP_HIT", realized_pnl: -836.4, opened_at: iso(268), closed_at: iso(142) },
  { id: 3304, symbol: "LT.NS", entry_price: 3684.0, quantity: 27, stop_loss: 3661.2, target: 3729.6, exit_price: 3728.0, status: "TARGET_HIT", realized_pnl: 1188.0, opened_at: iso(300), closed_at: iso(158) },
  { id: 3303, symbol: "AXISBANK.NS", entry_price: 1188.6, quantity: 84, stop_loss: 1180.2, target: 1205.4, exit_price: 1180.2, status: "STOP_HIT", realized_pnl: -705.6, opened_at: iso(310), closed_at: iso(172) },
  { id: 3302, symbol: "BHARTIARTL.NS", entry_price: 1584.1, quantity: 63, stop_loss: 1570.2, target: 1611.9, exit_price: 1596.4, status: "EOD_SQUARE_OFF", realized_pnl: 774.9, opened_at: iso(330), closed_at: iso(186) },
  { id: 3301, symbol: "SUNPHARMA.NS", entry_price: 1726.4, quantity: 57, stop_loss: 1714.0, target: 1751.2, exit_price: 1750.2, status: "TARGET_HIT", realized_pnl: 1356.6, opened_at: iso(360), closed_at: iso(205) },
  { id: 3300, symbol: "NIFTYBEES.NS", entry_price: 268.4, quantity: 372, stop_loss: 266.8, target: 271.8, exit_price: 269.9, status: "MANUALLY_CLOSED", realized_pnl: 558.0, opened_at: iso(390), closed_at: iso(240) },
];

const ruleLabels = {
  RULE_VWAP: "Institutional VWAP cross & hold",
  RULE_ATR_BREAKOUT: "Multi-period ATR breakout",
  RULE_VOLUME: "Relative volume spike",
  RULE_MARKET_TREND: "Nifty trend gatekeeper",
  RULE_RSI: "RSI momentum reversal",
  RULE_SECTOR: "Sector / ETF correlation",
};

function diag(symbol, assetType, passedCount, detailLine, extra = {}) {
  const ids = Object.keys(ruleLabels);
  return {
    symbol, asset_type: assetType, data_available: true,
    tier: passedCount === 6 ? "INSTITUTIONAL" : passedCount >= 4 ? "DEVELOPING" : "WEAK",
    rules_passed_count: passedCount, total_rules: 6, in_time_window: true,
    time_window_detail: "09:15–15:15 IST window is open",
    rules: ids.map((id, i) => ({
      rule_id: id, label: ruleLabels[id], passed: i < passedCount,
      detail: i < passedCount ? "Condition satisfied on the latest closed candle." : detailLine,
    })),
    ...extra,
  };
}

export const demoDiagnostics = {
  scan_timestamp: iso(4),
  market_regime: "BULLISH",
  market_regime_detail: {
    index: "NIFTY 50",
    index_last: 24318.4,
    index_ema20_15m: 24274.9,
    status: "Above 20-EMA",
    note: "Nifty 50 is trading above its 15-minute 20-EMA, so the gatekeeper rule permits long setups.",
  },
  diagnostics: [
    diag("RELIANCE.NS", "STOCK", 6, "Passed all conditions."),
    diag("ICICIBANK.NS", "STOCK", 6, "Passed all conditions."),
    diag("SBIN.NS", "STOCK", 5, "Volume ratio 1.39x is below the 1.5x relative-volume bar."),
    diag("HINDUNILVR.NS", "STOCK", 4, "Close did not clear the prior 20-period high by 0.25x ATR."),
    diag("WIPRO.NS", "STOCK", 3, "RSI14 did not reclaim 50 after dipping below 45."),
    diag("TATASTEEL.NS", "STOCK", 2, "Sector ETF is below its own 20-EMA."),
    diag("NIFTYBEES.NS", "ETF", 0, "Not enough closed 15-minute candles for a full evaluation."),
  ],
};

export const demoShadowLedger = {
  open_count: 2,
  closed_count: 24,
  entries: [
    { id: 5011, signal_id: 9021, symbol: "RELIANCE.NS", asset_type: "STOCK", tier: "INSTITUTIONAL", confidence_score: 86, rules_passed: demoSignals[0].rules_passed, market_regime: "BULLISH", entry_time: iso(52), entry_price: 2894.5, stop_loss: 2878.2, target_1: 2927.1, exit_time: null, exit_price: null, exit_reason: null, pnl: null, pnl_pct: null, holding_time_minutes: null, status: "OPEN", created_at: iso(52) },
    { id: 5010, signal_id: 9020, symbol: "ICICIBANK.NS", asset_type: "STOCK", tier: "INSTITUTIONAL", confidence_score: 81, rules_passed: demoSignals[1].rules_passed, market_regime: "BULLISH", entry_time: iso(96), entry_price: 1284.9, stop_loss: 1276.4, target_1: 1301.8, exit_time: null, exit_price: null, exit_reason: null, pnl: null, pnl_pct: null, holding_time_minutes: null, status: "OPEN", created_at: iso(96) },
    { id: 5009, signal_id: 9018, symbol: "INFY.NS", asset_type: "STOCK", tier: "INSTITUTIONAL", confidence_score: 77, rules_passed: demoSignals[2].rules_passed, market_regime: "BULLISH", entry_time: iso(210), entry_price: 1806.2, stop_loss: 1794.0, target_1: 1830.6, exit_time: iso(64), exit_price: 1830.0, exit_reason: "TARGET_HIT", pnl: 1309.0, pnl_pct: 1.32, holding_time_minutes: 146, status: "CLOSED", created_at: iso(210) },
    { id: 5008, signal_id: 9015, symbol: "TATAMOTORS.NS", asset_type: "STOCK", tier: "INSTITUTIONAL", confidence_score: 84, rules_passed: demoSignals[3].rules_passed, market_regime: "BULLISH", entry_time: iso(268), entry_price: 968.2, stop_loss: 959.4, target_1: 985.6, exit_time: iso(142), exit_price: 959.4, exit_reason: "STOP_HIT", pnl: -915.1, pnl_pct: -0.91, holding_time_minutes: 126, status: "CLOSED", created_at: iso(268) },
  ],
};

export const demoPrices = [
  { symbol: "RELIANCE.NS", asset_type: "STOCK", last_price: 2896.2, change_pct: 0.92, volume: 4128300, timestamp: iso(1) },
  { symbol: "ICICIBANK.NS", asset_type: "STOCK", last_price: 1286.4, change_pct: 0.58, volume: 2874000, timestamp: iso(1) },
  { symbol: "INFY.NS", asset_type: "STOCK", last_price: 1814.8, change_pct: 0.31, volume: 1652000, timestamp: iso(1) },
  { symbol: "TATAMOTORS.NS", asset_type: "STOCK", last_price: 969.8, change_pct: 1.44, volume: 5231000, timestamp: iso(1) },
  { symbol: "SBIN.NS", asset_type: "STOCK", last_price: 810.2, change_pct: -0.26, volume: 3110000, timestamp: iso(1) },
  { symbol: "HDFCBANK.NS", asset_type: "STOCK", last_price: 1728.6, change_pct: 0.41, volume: 2245000, timestamp: iso(1) },
  { symbol: "LT.NS", asset_type: "STOCK", last_price: 3689.4, change_pct: -0.12, volume: 684000, timestamp: iso(1) },
  { symbol: "SUNPHARMA.NS", asset_type: "STOCK", last_price: 1731.2, change_pct: 0.74, volume: 972000, timestamp: iso(1) },
  { symbol: "NIFTYBEES.NS", asset_type: "ETF", last_price: 269.1, change_pct: 0.36, volume: 1840000, timestamp: iso(1) },
  { symbol: "BANKBEES.NS", asset_type: "ETF", last_price: 512.4, change_pct: 0.52, volume: 910000, timestamp: iso(1) },
  { symbol: "ITBEES.NS", asset_type: "ETF", last_price: 41.28, change_pct: 0.18, volume: 640000, timestamp: iso(1) },
  { symbol: "GOLDBEES.NS", asset_type: "ETF", last_price: 68.94, change_pct: -0.34, volume: 1280000, timestamp: iso(1) },
];

export const demoBacktestRuns = [
  { id: 41, label: "6-rule baseline · 30d", symbols: ["RELIANCE.NS", "ICICIBANK.NS", "INFY.NS"], interval: "15m", start_date: iso(60 * 24 * 30), end_date: iso(0), total_trades: 118, institutional_trades: 74, developing_trades: 44, winning_trades: 71, win_rate_pct: 60.2, profit_factor: 1.64, max_drawdown_pct: 4.8, total_pnl: 21870.4, status: "COMPLETED", error_detail: null, created_at: iso(60 * 24 * 2), completed_at: iso(60 * 24 * 2 - 6) },
  { id: 40, label: "Banking cluster", symbols: ["ICICIBANK.NS", "SBIN.NS", "AXISBANK.NS", "HDFCBANK.NS"], interval: "15m", start_date: iso(60 * 24 * 20), end_date: iso(60 * 24 * 2), total_trades: 86, institutional_trades: 52, developing_trades: 34, winning_trades: 47, win_rate_pct: 54.7, profit_factor: 1.31, max_drawdown_pct: 6.2, total_pnl: 11240.8, status: "COMPLETED", error_detail: null, created_at: iso(60 * 24 * 3), completed_at: iso(60 * 24 * 3 - 4) },
  { id: 39, label: "IT basket stress", symbols: ["INFY.NS", "TCS.NS", "WIPRO.NS"], interval: "15m", start_date: iso(60 * 24 * 14), end_date: iso(60 * 24 * 4), total_trades: 0, institutional_trades: 0, developing_trades: 0, winning_trades: 0, win_rate_pct: null, profit_factor: null, max_drawdown_pct: null, total_pnl: null, status: "COMPLETED", error_detail: "Price cache did not cover the requested range", created_at: iso(60 * 24 * 4), completed_at: iso(60 * 24 * 4 - 1) },
];

/* Synthetic intraday candles for the chart preview — explicitly demo-only. */
export function demoCandles(count = 96, start = 2880) {
  let price = start;
  const rows = [];
  let seed = 7;
  const rand = () => { seed = (seed * 9301 + 49297) % 233280; return seed / 233280; };
  for (let i = 0; i < count; i++) {
    const drift = Math.sin(i / 9) * 1.6 + (rand() - 0.48) * 6;
    const open = price;
    const close = open + drift;
    const high = Math.max(open, close) + rand() * 3.4;
    const low = Math.min(open, close) - rand() * 3.4;
    rows.push({ open, close, high, low, volume: Math.round(60000 + rand() * 180000) });
    price = close;
  }
  return rows;
}

export function demoEquityCurve(points = 60) {
  let v = 500000;
  const out = [v];
  let seed = 13;
  const rand = () => { seed = (seed * 9301 + 49297) % 233280; return seed / 233280; };
  for (let i = 1; i < points; i++) {
    v += (rand() - 0.42) * 1900;
    out.push(Math.round(v));
  }
  return out;
}
