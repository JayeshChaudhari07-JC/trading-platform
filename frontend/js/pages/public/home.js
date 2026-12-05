import { el, icon } from "../../lib/dom.js";
import { inr, timeOnly, riskReward } from "../../lib/format.js";
import { lineChart, sparkline } from "../../lib/charts.js";
import { demoScan, demoEquityCurve, demoSignals } from "../../lib/demo.js";
import { sectionHead, badge, dataTag, table } from "../../ui.js";

const FEATURES = [
  { icon: "layers", title: "Six-rule signal engine", text: "VWAP cross-and-hold, ATR breakout, relative volume, index regime, RSI reclaim and sector confirmation — all six must agree before a signal is institutional grade." },
  { icon: "gauge", title: "Per-symbol diagnostics", text: "Every scan records each rule's pass/fail with the exact numbers behind it, including the symbols that did not qualify." },
  { icon: "flask", title: "Walk-forward backtesting", text: "The backtester calls the same evaluate_symbol() function as live scanning — no parallel strategy implementation to drift out of sync." },
  { icon: "briefcase", title: "Paper-trading ledger", text: "Capital reservation, position sizing, stop-first exit logic and an immutable shadow ledger record every simulated decision." },
  { icon: "clock", title: "Automatic exits", text: "Target, stop and end-of-day square-off are applied by the platform, not left to a manual click." },
  { icon: "shield", title: "Honest by construction", text: "No fabricated prices, no invented win rates, no scores presented as probabilities. Missing data is labelled, not filled in." },
];

const INDICATORS = [
  ["VWAP", "Session anchored", true],
  ["EMA / SMA", "Trend", true],
  ["RSI (14)", "Momentum", true],
  ["MACD", "Momentum", true],
  ["ATR (14)", "Volatility", true],
  ["Volume ratio", "Participation", true],
  ["Support & resistance", "Structure", true],
  ["Relative strength", "Cross-sectional", false],
  ["Volume profile", "Auction", false],
  ["Footprint", "Order flow", false],
  ["Delta", "Order flow", false],
  ["CVD", "Order flow", false],
];

export function HomePage() {
  const signals = demoScan.signals.slice(0, 4);

  const hero = el("section", { class: "hero" },
    el("div", { class: "container hero__inner" },
      el("div", { class: "hero__copy" },
        el("span", { class: "eyebrow" },
          badge("Live engine", "success", { dot: true }),
          "NSE intraday · 15-minute candles · paper execution",
        ),
        el("h1", {}, "Institutional discipline for ", el("em", {}, "intraday NSE"), " research."),
        el("p", { class: "hero__lede" },
          "JAYU runs a rules-based six-filter engine across 140 NSE instruments, records why every signal passed, and tracks the outcome in a paper ledger. No black box, no borrowed conviction."),
        el("div", { class: "hero__cta" },
          el("a", { class: "btn btn--primary btn--lg", href: "/login" }, "Open the terminal", icon("arrowRight")),
          el("a", { class: "btn btn--lg", href: "/ai-signals" }, "How signals work"),
        ),
        el("div", { class: "hero__facts" },
          fact("Six rules, all mandatory"),
          fact("140 symbols scanned"),
          fact("Paper capital only"),
          fact("Every decision auditable"),
        ),
      ),
      terminalPreview(signals),
    ),
  );

  const strip = el("div", { class: "container", style: { marginTop: "-28px", position: "relative", zIndex: 2 } },
    el("dl", { class: "stat-strip" },
      stripCell("Rules per signal", "6 / 6"),
      stripCell("Instruments in universe", "140"),
      stripCell("Signal timeframe", "15 min"),
      stripCell("Real orders executed", "0"),
    ),
  );

  const features = el("section", { class: "section" },
    el("div", { class: "container" },
      sectionHead({
        kicker: "Platform", title: "Built like a desk tool, not a landing page",
        description: "Everything in the terminal exists to answer one question: why did this setup qualify, and what happened next?",
      }),
      el("div", { class: "grid grid--3" }, ...FEATURES.map((f) => el("article", { class: "feature" },
        el("div", { class: "feature__icon" }, icon(f.icon)),
        el("h3", {}, f.title),
        el("p", {}, f.text),
      ))),
    ),
  );

  const audit = el("section", { class: "section section--alt" },
    el("div", { class: "container" },
      el("div", { class: "dash-grid" },
        el("div", { class: "stack" },
          sectionHead({
            kicker: "Transparency",
            title: "The scanner explains itself",
            description: "For every symbol in the universe the engine stores which rules passed and the values that decided it — so a near-miss is as visible as a qualified setup.",
          }),
          el("div", { class: "card card--flush" },
            el("div", { class: "table-wrap" },
              el("table", { class: "table table--compact" },
                el("thead", {}, el("tr", {}, ...["Symbol", "Tier", "Rules", "Blocking condition", ""].map((h) => el("th", {}, h)))),
                el("tbody", {},
                  ...[
                    ["RELIANCE.NS", "Institutional", "6 / 6", "All conditions satisfied", "success"],
                    ["SBIN.NS", "Developing", "5 / 6", "Volume 1.39× below the 1.5× bar", "warn"],
                    ["HINDUNILVR.NS", "Developing", "4 / 6", "Close did not clear prior 20-period high", "warn"],
                    ["WIPRO.NS", "Weak", "3 / 6", "RSI did not reclaim 50", ""],
                  ].map(([sym, tier, rules, reason, v]) => el("tr", {},
                    el("td", {}, el("span", { class: "sym" }, sym.replace(".NS", ""), el("small", {}, ".NS"))),
                    el("td", {}, badge(tier, v)),
                    el("td", { class: "tnum" }, rules),
                    el("td", { class: "muted" }, reason),
                    el("td", {}, el("span", { class: "ds ds--demo" }, "Sample")),
                  ))),
                ),
              ),
            el("div", { class: "card__foot small muted" }, "Illustrative rows. The live table carries the same columns, populated from ",
              el("code", { class: "mono", style: { color: "var(--text-2)" } }, "GET /api/signals/diagnostics"), "."),
          ),
        ),
        el("div", { class: "stack" },
          el("div", { class: "card" },
            el("div", { class: "card__head" },
              el("div", {}, el("div", { class: "card__title" }, "Equity curve · paper account"),
                el("div", { class: "card__sub" }, "Illustrative preview, not performance")),
              dataTag("demo"),
            ),
            el("div", { class: "chart-box chart-box--sm" },
              lineChart([{ key: "equity", label: "Equity", values: demoEquityCurve(56), color: "#34e5a4", lastDot: true }], {
                width: 420, height: 168, pad: { t: 8, r: 8, b: 18, l: 40 }, formatY: (v) => `${(v / 1000).toFixed(0)}k`,
              }),
            ),
            el("div", { class: "row-between", style: { marginTop: "12px" } },
              el("span", { class: "small muted" }, "Starting capital ₹5,00,000"),
              el("span", { class: "small dim" }, "Chart uses demo fixtures"),
            ),
          ),
          el("div", { class: "card" },
            el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "Engine coverage"))),
            ["Trend", "Momentum", "Participation", "Regime", "Sector"].map((label, i) => el("div", { class: "watch-row" },
              el("span", { class: "small" }, label),
              el("span", { class: "small dim" }, ["EMA", "RSI / MACD", "Rel. volume", "Nifty 20-EMA", "Sector ETF"][i]),
              el("span", { class: "badge badge--success" }, "Active"),
            )),
          ),
        ),
      ),
    ),
  );

  const indicatorSection = el("section", { class: "section" },
    el("div", { class: "container" },
      el("div", { class: "section__head section__head--wide" },
        el("div", {},
          el("div", { class: "kicker" }, "Indicators"),
          el("h2", {}, "A library that tells you what it can actually compute"),
          el("p", {}, "Order-flow indicators need tick or depth data that the current data source does not provide. They are shown as unavailable rather than approximated from candles."),
        ),
        el("a", { class: "btn", href: "/trading-indicators" }, "Full indicator library", icon("arrowRight")),
      ),
      el("div", { class: "grid grid--4" },
        ...INDICATORS.map(([name, group, available]) => el("div", { class: "feature" },
          el("div", { class: "row-between" },
            el("h3", { style: { fontSize: "var(--fs-13)" } }, name),
            badge(available ? "Live" : "Needs data", available ? "success" : "warn"),
          ),
          el("p", { style: { fontSize: "var(--fs-12)" } }, group),
        )),
      ),
    ),
  );

  const steps = el("section", { class: "section section--alt" },
    el("div", { class: "container" },
      sectionHead({ kicker: "Workflow", title: "From universe to audited outcome" }),
      el("div", { class: "steps" },
        step("Scan", "140 NSE stocks and ETFs are fetched concurrently and evaluated on closed 15-minute candles inside the 09:15–15:15 IST window."),
        step("Filter", "A signal becomes institutional only when all six rules pass. Four or five rules produce a clearly-labelled developing setup."),
        step("Record", "Every symbol's per-rule result is stored, so the reason a setup failed is as available as the reason it passed."),
        step("Track", "Paper positions are opened with ATR-based sizing, then closed by target, stop, end-of-day square-off or manual exit — and written to the shadow ledger."),
      ),
    ),
  );

  const honesty = el("section", { class: "section" },
    el("div", { class: "container" },
      el("div", { class: "dash-grid dash-grid--even" },
        el("div", { class: "card" },
          el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "What JAYU is"))),
          el("ul", { class: "stack", style: { gap: "10px", fontSize: "var(--fs-13)", color: "var(--text-2)" } },
            ...["A rules-based research and paper-trading terminal for NSE intraday setups.",
              "A transparent engine: every rule, threshold and pass/fail is inspectable.",
              "A ledger of simulated decisions, including the ones that lost.",
            ].map((t) => el("li", { class: "row", style: { alignItems: "flex-start" } }, icon("checkCircle", 15), el("span", {}, t)))),
        ),
        el("div", { class: "card" },
          el("div", { class: "card__head" }, el("div", {}, el("div", { class: "card__title" }, "What JAYU is not"))),
          el("ul", { class: "stack", style: { gap: "10px", fontSize: "var(--fs-13)", color: "var(--text-2)" } },
            ...["Not a broker. It cannot place, modify or route a real order.",
              "Not an advisory service, and not a promise of returns.",
              "Not a tick-data terminal: order-flow panels stay empty until a licensed feed is connected.",
            ].map((t) => el("li", { class: "row", style: { alignItems: "flex-start" } }, icon("xCircle", 15), el("span", {}, t)))),
        ),
      ),
    ),
  );

  const cta = el("section", { class: "section section--tight" },
    el("div", { class: "container" },
      el("div", { class: "cta-band" },
        el("div", {},
          el("h2", {}, "Open the terminal and read the engine for yourself."),
          el("p", {}, "Sign in with your dashboard password to see the current scan, the diagnostics behind it and the paper ledger."),
        ),
        el("div", { class: "row" },
          el("a", { class: "btn btn--primary btn--lg", href: "/login" }, "Sign in", icon("arrowRight")),
          el("a", { class: "btn btn--lg", href: "/features" }, "Explore features"),
        ),
      ),
    ),
  );

  return el("div", {}, hero, strip, features, audit, indicatorSection, steps, honesty, cta);
}

function fact(text) {
  return el("span", {}, icon("checkCircle", 13), text);
}

function stripCell(label, value) {
  return el("div", {}, el("dt", {}, label), el("dd", {}, value));
}

function step(title, text) {
  return el("div", { class: "step" }, el("h4", {}, title), el("p", {}, text));
}

function terminalPreview(signals) {
  const rows = signals.map((s) => {
    const rr = riskReward(s.entry_price, s.stop_loss, s.target);
    return el("div", { class: "term-row" },
      el("span", { class: "sym" }, s.symbol.replace(".NS", "")),
      el("span", { class: "badge badge--success", style: { height: "18px", fontSize: "9px" } }, "6/6"),
      el("span", { class: "mono small" }, inr(s.entry_price), el("span", { class: "dim" }, " · " + (rr ? rr.toFixed(1) + "R" : "—"))),
    );
  });

  return el("div", { class: "hero-terminal" },
    el("div", { class: "term-bar" },
      el("div", { class: "term-bar__dots" }, el("i"), el("i"), el("i")),
      el("span", { class: "term-bar__title" }, "jayu — scan / NSE 15m"),
      el("div", { class: "term-bar__right" },
        el("span", { class: "ds ds--demo" }, "Demo preview"),
        el("span", { class: "badge badge--success badge--dot" }, "Bullish"),
      ),
    ),
    el("div", { class: "hero-terminal__body" },
      el("div", { class: "term-pane" },
        el("div", { class: "term-pane__head" },
          el("span", { class: "term-pane__label" }, "Latest scan"),
          el("span", { class: "xs dim" }, timeOnly(demoScan.scan_timestamp), " IST"),
        ),
        el("div", { class: "term-list" }, ...rows),
        el("div", { class: "xs dim", style: { marginTop: "10px" } }, "Illustrative signals. Sign in for the live scan."),
      ),
      el("div", { class: "term-pane" },
        el("div", { class: "term-pane__head" },
          el("span", { class: "term-pane__label" }, "Equity · paper"),
          el("span", { class: "xs pos mono" }, "+3.68%"),
        ),
        el("div", { class: "chart-box" },
          lineChart([{ key: "e", label: "Equity", values: demoEquityCurve(40), color: "#34e5a4", lastDot: true }], {
            width: 300, height: 128, pad: { t: 6, r: 6, b: 16, l: 34 }, yTicks: 3, formatY: (v) => `${(v / 1000).toFixed(0)}k`,
          }),
        ),
        el("div", { class: "row-between", style: { marginTop: "10px" } },
          el("span", { class: "xs dim" }, "Demo fixture"),
          el("span", { class: "xs dim" }, "140 scanned · 4 qualified"),
        ),
      ),
    ),
  );
}
