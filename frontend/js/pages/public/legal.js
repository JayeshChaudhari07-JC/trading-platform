import { el, icon } from "../../lib/dom.js";
import { notice, pageHead } from "../../ui.js";

function legalPage({ title, updated, intro, sections, tone = "warn" }) {
  return el("div", {},
    el("div", { class: "container" },
      el("header", { class: "page-head" },
        el("nav", { class: "breadcrumb" }, el("a", { href: "/" }, "Home"), icon("chevronRight"), el("span", {}, title)),
        el("h1", {}, title),
        el("p", {}, intro),
        el("div", { class: "row", style: { marginTop: "12px" } },
          el("span", { class: "pill" }, "Last updated: ", updated),
          el("span", { class: "pill" }, "Status: draft"),
        ),
      ),
      el("div", { class: "dash-grid" },
        el("div", { class: "prose", style: { paddingBottom: "40px" } },
          ...sections.flatMap(([heading, ...paragraphs]) => [
            el("h2", {}, heading),
            ...paragraphs.map((p) => (Array.isArray(p) || p.type ? p : el("p", {}, p))),
          ]),
        ),
        el("aside", { class: "stack", style: { position: "sticky", top: "84px", alignSelf: "start" } },
          notice(el("span", {}, el("b", {}, "Draft document. "), "This text is a working draft prepared for a product that is not yet commercially launched. It must be reviewed by qualified Indian counsel before it is relied on or published as final."), tone),
          el("div", { class: "card" },
            el("div", { class: "card__title" }, "Related documents"),
            el("div", { class: "stack", style: { marginTop: "12px", gap: "8px" } },
              el("a", { class: "small", href: "/terms", style: { color: "var(--text-2)" } }, "Terms & Conditions"),
              el("a", { class: "small", href: "/privacy", style: { color: "var(--text-2)" } }, "Privacy Policy"),
              el("a", { class: "small", href: "/risk-disclosure", style: { color: "var(--text-2)" } }, "Risk Disclosure"),
            ),
          ),
        ),
      ),
    ),
  );
}

export function TermsPage() {
  return legalPage({
    title: "Terms & Conditions",
    updated: "4 December 2026",
    intro: "The terms on which JAYU's research and paper-trading software is made available.",
    sections: [
      ["1. What this service is", "JAYU provides software for rules-based technical research and simulated (paper) trading of Indian equities. It computes signals from publicly available candle data and records simulated outcomes. It is not a stockbroker, an exchange member, a depository participant, or an investment adviser."],
      ["2. No execution, no custody", "The platform has no ability to place, modify or cancel an order on any exchange, and does not hold, receive or transmit client funds or securities. Any broker names displayed are informational references only."],
      ["3. No advice, no recommendation", "Nothing produced by the platform is a recommendation to buy or sell any security. Signals are the output of a fixed technical rule set and are provided for research and educational purposes. You are solely responsible for any decision you take."],
      ["4. No guarantee of accuracy or availability", "Market data is obtained from an unofficial public endpoint and may be delayed, incomplete, or inaccurate. The service is provided on an “as is” and “as available” basis without warranties of any kind, to the extent permitted by law."],
      ["5. Simulated results", "Paper-trading and backtest results are simulations. They do not include brokerage, statutory charges, taxes or slippage unless explicitly stated, and therefore do not represent results achievable in live trading."],
      ["6. Acceptable use", "You agree not to attempt to gain unauthorised access, to interfere with the service, to scrape or redistribute market data in breach of the underlying provider's terms, or to use the platform for any unlawful purpose."],
      ["7. Intellectual property", "The software, rule specifications, interface and documentation remain the property of their respective owners. Market data belongs to its providers and exchanges."],
      ["8. Limitation of liability", "To the maximum extent permitted by law, the operator is not liable for any indirect, incidental or consequential loss, or for any trading loss, arising from use of the platform."],
      ["9. Changes and termination", "Features may change or be withdrawn. Access may be suspended for misuse or where required by law. Material changes to these terms will be reflected in the document date."],
      ["10. Governing law", "These terms are intended to be governed by the laws of India, with jurisdiction in the courts of the operator's registered location. This clause must be confirmed by counsel."],
      ["11. Contact", "Contact details for the operator have not yet been configured. Until a support address and registered entity are published, this document is not complete."],
    ],
  });
}

export function PrivacyPage() {
  return legalPage({
    title: "Privacy Policy",
    updated: "7 December 2026",
    intro: "What the platform stores, why, and what it does not collect.",
    sections: [
      ["1. Summary", "The backend is a multi-user research tool. Accounts are identified by email address and each account owns its own portfolio, watchlist, alerts and preferences. It stores trading state (portfolio, positions, signals, ledger entries), account records and a session cookie. It does not send marketing email and does not include third-party analytics or advertising scripts."],
      ["2. What is stored", el("ul", {},
        el("li", {}, "Paper-trading state: virtual capital, open and closed positions, realised P&L."),
        el("li", {}, "Signal history: symbol, prices, rules passed, tier, timestamp and outcome fields."),
        el("li", {}, "Replay shadow ledger: what the scanner recorded and how each simulated trade resolved."),
        el("li", {}, "Backtest runs: parameters, simulated trades and aggregate results."),
        el("li", {}, "Account data: email address, a scrypt password verifier (never the password itself), role, active status and notification preferences."),
      )],
      ["3. What is not stored", "There is no phone number, no KYC document, no bank or broker credential, and no payment instrument. The platform never asks for a broker password."],
      ["4. Cookies", "One HttpOnly session cookie is set after a successful sign-in. It is a signed token with an expiry, marked Secure outside local development and SameSite=Strict. It carries no personal data beyond a session validity marker."],
      ["5. Logs", "The hosting platform may retain standard request logs, including IP address and user agent, for operational and security purposes. Application-level error messages are written to the service log and do not contain credentials."],
      ["6. Third-party data", "Market data is requested from a public market-data endpoint. Those requests originate from the server, not from your browser, and include only the symbols being scanned."],
      ["7. Retention", "Trading, signal and account records are retained for as long as the account exists or the research dataset is useful. Account deletion is not self-service in this build; it is handled by the operator on request."],
      ["8. Your rights", "Under applicable Indian data-protection law, individuals may have rights of access, correction and erasure. Because accounts are identified by email, these can be exercised by contacting the operator. A published support address and registered entity are still required before commercial launch."],
      ["9. Changes", "This policy will be revised when accounts, payments, broker linking or analytics are introduced."],
    ],
  });
}

export function RiskDisclosurePage() {
  return legalPage({
    title: "Risk Disclosure",
    updated: "4 December 2026",
    intro: "Trading in equity markets involves risk of loss. This page states the specific risks of relying on this platform.",
    tone: "warn",
    sections: [
      ["1. You can lose money", "Intraday trading in Indian equities can result in losses that exceed expectations, particularly with leverage. Nothing in this platform removes or reduces that risk."],
      ["2. Simulated results are not real results", el("ul", {},
        el("li", {}, "Backtests and paper trades do not include brokerage, STT, exchange charges, GST, stamp duty or slippage unless stated."),
        el("li", {}, "Simulated fills assume a price is available at the candle level; in live markets, liquidity and gaps change the fill."),
        el("li", {}, "Historical performance, simulated or otherwise, does not indicate future results."),
      )],
      ["3. Model and rule risk", "The six-rule engine is a technical filter, not a prediction engine. Rules can be over-fitted to past data, can fail in unusual regimes, and can produce clusters of losses. The composite score is a heuristic and is not a calibrated probability."],
      ["4. Data risk", "Market data comes from an unofficial public endpoint that may be delayed, incomplete, revised or unavailable. Signals computed on bad or missing candles may be wrong. There is no exchange-grade guarantee of accuracy."],
      ["5. Execution gap", "The platform does not place orders. Any trade you place yourself may fill at a materially different price than the signal's entry, invalidating the stated risk-reward."],
      ["6. Concentration and liquidity", "The universe includes stocks that can gap, hit circuits, or trade thinly. A stop-loss order does not guarantee the stop price is achieved."],
      ["7. Technology risk", "The service may be unavailable, may restart, may miss a scan, or may fail to square off a position at end of day. Do not rely on it as the sole control for a real position."],
      ["8. Regulatory risk", "The regulatory treatment of signal distribution, advisory activity and data redistribution in India is evolving. Operating a public product without the correct registration or licence may be unlawful. This is an unresolved owner decision."],
      ["9. Not advice", "No content on this platform is investment, legal, tax or accounting advice. Consult a SEBI-registered investment adviser and a qualified professional before acting."],
    ],
  });
}
