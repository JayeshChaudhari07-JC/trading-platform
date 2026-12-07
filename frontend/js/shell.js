/* Public site chrome and authenticated workspace shell. */
import { el, icon } from "./lib/dom.js";
import { initials } from "./lib/format.js";
import { api } from "./lib/api.js";
import { SESSION } from "./lib/data.js";
import { navigate } from "./lib/router.js";

export const PUBLIC_NAV = [
  { href: "/features", label: "Features" },
  { href: "/trading-indicators", label: "Indicators" },
  { href: "/ai-signals", label: "Signals" },
  { href: "/strategies", label: "Strategies" },
  { href: "/market-scanner", label: "Scanner" },
  { href: "/brokers", label: "Brokers" },
  { href: "/pricing", label: "Pricing" },
];

export const APP_NAV = [
  { group: "Market", items: [
    { href: "/app", label: "Overview", icon: "grid" },
    { href: "/app/signals", label: "Live Signals", icon: "activity" },
    { href: "/app/scanner", label: "Market Scanner", icon: "radar" },
    { href: "/app/charts", label: "Advanced Charts", icon: "candle" },
  ]},
  { group: "Research", items: [
    { href: "/app/strategies", label: "Strategy Explorer", icon: "layers" },
    { href: "/app/indicators", label: "Indicator Library", icon: "bars" },
    { href: "/app/backtesting", label: "Backtesting", icon: "flask" },
    { href: "/app/diagnostics", label: "Diagnostics", icon: "gauge" },
  ]},
  { group: "Portfolio", items: [
    { href: "/app/positions", label: "Open Positions", icon: "briefcase" },
    { href: "/app/history", label: "Trade History", icon: "clock" },
    { href: "/app/portfolio", label: "Portfolio", icon: "pieChart" },
    { href: "/app/watchlist", label: "Watchlist", icon: "target" },
    { href: "/app/analytics", label: "Performance", icon: "chart" },
  ]},
  { group: "Modules", items: [
    { href: "/app/broker-linking", label: "Broker Linking", icon: "key" },
    { href: "/app/cashback", label: "Cashback", icon: "repeat" },
    { href: "/app/wallet", label: "Wallet", icon: "wallet" },
    { href: "/app/withdrawals", label: "Withdrawals", icon: "download" },
    { href: "/app/partner", label: "Partner", icon: "briefcase" },
    { href: "/app/referrals", label: "Referrals", icon: "users" },
    { href: "/app/notifications", label: "Notifications", icon: "bell" },
  ]},
  { group: "Administration", items: [
    { href: "/app/admin", label: "Admin Overview", icon: "shield" },
    { href: "/app/admin/users", label: "User Management", icon: "user" },
    { href: "/app/admin/brokers", label: "Broker Management", icon: "building" },
    { href: "/app/admin/audit", label: "Audit & Reconciliation", icon: "scale" },
  ]},
];

function brand(href = "/") {
  return el("a", { class: "brand", href, "aria-label": "JAYU home" },
    el("span", { class: "brand__mark" }, icon("activity", 15)),
    el("span", { class: "brand__name" }, "JAYU", el("span", {}, "·"), "Terminal"),
    el("span", { class: "brand__tag" }, "NSE"),
  );
}

/* ---------------- public ---------------- */
let mobileNavRef = null;
let navToggleRef = null;

/** Close the marketing mobile menu (called on every route change). */
export function closeMobileNav() {
  if (!mobileNavRef) return;
  mobileNavRef.classList.remove("is-open");
  if (navToggleRef) navToggleRef.setAttribute("aria-expanded", "false");
  document.body.classList.remove("is-locked");
}

export function renderPublicShell(root, { active }) {
  const nav = el("nav", { class: "site-nav", "aria-label": "Primary" },
    ...PUBLIC_NAV.map((item) => el("a", {
      href: item.href, "aria-current": active === item.href ? "page" : null,
    }, item.label)));

  const mobileNav = mobileNavRef = el("div", { class: "mobile-nav", id: "mobileNav" },
    ...PUBLIC_NAV.map((i) => el("a", { href: i.href }, i.label)),
    el("a", { href: "/about" }, "About"),
    el("a", { href: "/faq" }, "FAQ"),
    el("a", { class: "btn btn--primary", href: "/login" }, "Open terminal"),
  );

  const toggle = navToggleRef = el("button", {
    class: "nav-toggle", type: "button", "aria-label": "Open menu", "aria-expanded": "false", "aria-controls": "mobileNav",
    onclick: () => {
      const open = mobileNav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", String(open));
      document.body.classList.toggle("is-locked", open);
    },
  }, icon("menu"));

  const header = el("header", { class: "site-header" },
    el("div", { class: "container site-header__inner" },
      brand("/"),
      nav,
      el("div", { class: "site-header__actions" },
        el("a", { class: "btn btn--ghost btn--sm", href: "/login" }, "Sign in"),
        el("a", { class: "btn btn--primary btn--sm", href: SESSION.authenticated ? "/app" : "/login" }, SESSION.authenticated ? "Open terminal" : "Open terminal", icon("arrowRight")),
        toggle,
      ),
    ),
    mobileNav,
  );

  root.replaceChildren(
    el("div", { class: "site" },
      header,
      el("main", { class: "site-main", id: "main" }, el("div", { id: "route-outlet" })),
      publicFooter(),
    ),
  );
}

function publicFooter() {
  return el("footer", { class: "site-footer" },
    el("div", { class: "container" },
      el("div", { class: "site-footer__grid" },
        el("div", { class: "stack", style: { gap: "12px" } },
          brand("/"),
          el("p", { class: "small muted", style: { maxWidth: "34ch" } }, "A rules-based NSE intraday research terminal with a paper-trading ledger, per-rule diagnostics and walk-forward backtesting."),
          el("div", { class: "disclaimer-strip" }, "JAYU is research and paper-trading software. It does not execute orders, hold client funds, or guarantee outcomes. Nothing here is investment advice."),
        ),
        el("div", {},
          el("h4", {}, "Platform"),
          el("ul", {},
            el("li", {}, el("a", { href: "/features" }, "Features")),
            el("li", {}, el("a", { href: "/ai-signals" }, "Signals")),
            el("li", {}, el("a", { href: "/trading-indicators" }, "Indicators")),
            el("li", {}, el("a", { href: "/strategies" }, "Strategies")),
            el("li", {}, el("a", { href: "/market-scanner" }, "Market Scanner")),
          ),
        ),
        el("div", {},
          el("h4", {}, "Company"),
          el("ul", {},
            el("li", {}, el("a", { href: "/about" }, "About")),
            el("li", {}, el("a", { href: "/brokers" }, "Broker Directory")),
            el("li", {}, el("a", { href: "/pricing" }, "Pricing")),
            el("li", {}, el("a", { href: "/contact" }, "Contact")),
            el("li", {}, el("a", { href: "/faq" }, "FAQ")),
          ),
        ),
        el("div", {},
          el("h4", {}, "Legal"),
          el("ul", {},
            el("li", {}, el("a", { href: "/terms" }, "Terms & Conditions")),
            el("li", {}, el("a", { href: "/privacy" }, "Privacy Policy")),
            el("li", {}, el("a", { href: "/risk-disclosure" }, "Risk Disclosure")),
            el("li", {}, el("a", { href: "/login" }, "Sign in")),
            el("li", {}, el("a", { href: "/register" }, "Registration")),
          ),
        ),
      ),
      el("div", { class: "site-footer__bottom" },
        el("span", {}, "© ", new Date().getFullYear(), " JAYU Terminal. All rights reserved."),
        el("span", {}, "Market data shown in previews is illustrative. Not investment advice. Not a SEBI-registered investment adviser."),
      ),
    ),
  );
}

/* ---------------- auth ---------------- */
export function renderAuthShell(root, { aside = true } = {}) {
  root.replaceChildren(
    el("div", { class: "auth-wrap" },
      aside ? el("aside", { class: "auth-aside" },
        brand("/"),
        el("div", { class: "stack", style: { gap: "16px", marginTop: "24px" } },
          el("span", { class: "badge badge--success badge--dot" }, "Rules-based engine"),
          el("h2", { style: { fontSize: "26px", maxWidth: "22ch", letterSpacing: "-0.03em" } }, "Six rules. One gate. Every decision explained."),
          el("p", { class: "small muted", style: { maxWidth: "40ch" } }, "VWAP cross-and-hold, ATR breakout, relative volume, index regime, RSI reclaim and sector confirmation — with the full pass/fail record for every symbol, every scan."),
          el("div", { class: "rule-chips", style: { marginTop: "6px" } },
            ...["VWAP", "ATR", "Volume", "Nifty", "RSI", "Sector"].map((r) => el("span", { class: "chip chip--pass" }, "✓ " + r)),
          ),
        ),
        el("div", { class: "auth-aside__quote" },
          el("p", {}, "“A signal you cannot audit is a signal you cannot trust.”"),
          el("span", {}, "JAYU product principle"),
        ),
      ) : el("div"),
      el("div", { class: "auth-panel", id: "main" }, el("div", { id: "route-outlet" })),
    ),
  );
}

/* ---------------- app ---------------- */
function navList(items, active) {
  return el("div", { class: "sidebar__group" },
    ...items.map((item) => el("a", {
      class: "nav-item", href: item.href,
      "aria-current": active === item.href ? "page" : null,
    }, icon(item.icon), el("span", { class: "grow truncate" }, item.label))),
  );
}

function sidebar() {
  return el("aside", { class: "sidebar" },
    el("div", { class: "sidebar__brand" }, brand("/app")),
    el("nav", { "aria-label": "Workspace" },
      ...APP_NAV.map((group) => el("div", { class: "sidebar__group" },
        el("div", { class: "sidebar__label" }, group.group),
        ...group.items.map((item) => el("a", {
          class: "nav-item", href: item.href, "data-nav": item.href,
          ...(group.group === "Administration" ? { "data-admin-nav": "", hidden: true } : {}),
        }, icon(item.icon), el("span", { class: "grow truncate" }, item.label))),
      )),
    ),
    el("div", { class: "sidebar__foot" },
      el("div", { class: "sidebar__user" },
        el("span", { class: "avatar", "data-user-initials": "" }, initials(SESSION.user?.email || "JAYU")),
        el("div", { class: "grow truncate" },
          el("div", { class: "small strong", style: { color: "var(--text)" }, "data-user-email": "" }, SESSION.user?.email || "Trading desk"),
          el("small", { "data-user-role": "" }, SESSION.user ? `${SESSION.user.role} account` : "Paper account"),
        ),
      ),
      el("button", {
        class: "nav-item", type: "button", style: { width: "100%" },
        onclick: async () => {
          try { await api.logout(); } catch { /* session may already be gone */ }
          SESSION.authenticated = false;
          navigate("/login");
        },
      }, icon("logout"), el("span", {}, "Sign out")),
    ),
  );
}

function drawer() {
  const panel = el("div", { class: "mobile-drawer__panel" },
    brand("/app"),
    ...APP_NAV.map((group) => el("div", { class: "sidebar__group" },
      el("div", { class: "sidebar__label" }, group.group),
      ...group.items.map((item) => el("a", {
        class: "nav-item", href: item.href, "data-nav": item.href,
        ...(group.group === "Administration" ? { "data-admin-nav": "", hidden: true } : {}),
      }, icon(item.icon), item.label)),
    )),
    // Account links are reachable from the topbar icons on desktop, but the
    // collapsed workspace needs them inside the drawer as well.
    el("div", { class: "mobile-drawer__foot" },
      el("a", { class: "nav-item", href: "/app/settings" }, icon("settings"), el("span", { class: "grow truncate" }, "Account settings")),
      el("a", { class: "nav-item", href: "/app/profile" }, icon("user"), el("span", { class: "grow truncate" }, "Profile")),
      el("button", {
        class: "nav-item", type: "button", style: { width: "100%" },
        onclick: async () => {
          try { await api.logout(); } catch { /* session may already be gone */ }
          SESSION.authenticated = false;
          navigate("/login");
        },
      }, icon("logout"), el("span", {}, "Sign out")),
    ),
  );
  const wrap = el("div", { class: "mobile-drawer", id: "appDrawer" },
    el("div", { class: "mobile-drawer__scrim", onclick: () => closeDrawer() }),
    panel,
  );
  return wrap;
}

let drawerRef = null;
/** Close the workspace navigation drawer (called on every route change). */
export function closeDrawer() {
  if (drawerRef) drawerRef.classList.remove("is-open");
  document.body.classList.remove("is-locked");
}

let identityPromise = null;

function paintIdentity() {
  const user = SESSION.user;
  document.querySelectorAll("[data-user-email]").forEach((node) => {
    node.textContent = user?.email || "Trading desk";
  });
  document.querySelectorAll("[data-user-role]").forEach((node) => {
    node.textContent = user ? `${user.role} account · paper` : "Paper account";
  });
  document.querySelectorAll("[data-user-initials]").forEach((node) => {
    node.textContent = initials(user?.email || "JAYU");
  });
  document.querySelectorAll("[data-admin-nav]").forEach((node) => {
    node.hidden = user?.role !== "admin";
  });
}

/* The session cookie is HttpOnly, so the SPA asks the server who it is once
   per page load. Admin navigation stays hidden until that answer arrives. */
async function hydrateIdentity() {
  if (SESSION.user) { paintIdentity(); return; }
  if (!identityPromise) {
    identityPromise = api.me()
      .then((data) => {
        SESSION.authenticated = true;
        SESSION.user = data.user;
      })
      .catch(() => { /* signed out: middleware already redirects /app */ })
      .finally(() => { identityPromise = null; });
  }
  await identityPromise;
  paintIdentity();
}

export function renderAppShell(root, { title, subtitle, actions }) {
  root.replaceChildren(
    el("div", { class: "shell" },
      sidebar(),
      el("div", { style: { minWidth: 0 } },
        el("div", { class: "topbar" },
          // One bar on every width: it turns into the mobile bar (menu instead
          // of the crumb/title) instead of stacking a second header above it.
          el("button", {
            class: "icon-btn topbar__menu", type: "button", "aria-label": "Open navigation",
            onclick: () => { drawerRef.classList.add("is-open"); document.body.classList.add("is-locked"); },
          }, icon("menu")),
          el("div", { class: "topbar__titles" },
            el("div", { class: "topbar__crumb" }, "Workspace"),
            el("div", { class: "topbar__title", id: "topbarTitle" }, title || "Overview"),
          ),
          el("div", { class: "topbar__right" },
            el("span", { class: "topbar__pulse", id: "connState" }, el("i", { class: "pulse pulse--off" }), "Checking…"),
            el("a", { class: "icon-btn", href: "/app/notifications", "aria-label": "Notifications" }, icon("bell")),
            el("a", { class: "icon-btn", href: "/app/settings", "aria-label": "Account settings" }, icon("settings")),
            el("a", { class: "avatar", href: "/app/profile", "aria-label": "Profile", "data-user-initials": "" }, initials(SESSION.user?.email || "JAYU")),
          ),
        ),
        el("main", { class: "content", id: "main" }, el("div", { id: "route-outlet" })),
      ),
      drawer(),
    ),
  );
  drawerRef = root.querySelector("#appDrawer");
  paintIdentity();
  void hydrateIdentity();
}

export function setActiveNav(active) {
  document.querySelectorAll("[data-nav]").forEach((a) => {
    if (a.getAttribute("data-nav") === active) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  const currentPublic = document.querySelectorAll(".site-nav a");
  currentPublic.forEach((a) => {
    if (a.getAttribute("href") === active) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
}

export function setTopbarTitle(title) {
  const node = document.getElementById("topbarTitle");
  if (node && title) node.textContent = title;
}

export function setConnection(state) {
  const node = document.getElementById("connState");
  if (!node) return;
  const dot = node.querySelector(".pulse");
  const map = {
    live: ["Live backend", "pulse"],
    demo: ["Demo preview", "pulse pulse--off"],
    mixed: ["Mixed data", "pulse pulse--off"],
    auth: ["Not signed in", "pulse pulse--off"],
    error: ["Connection error", "pulse pulse--off"],
    idle: ["No live data loaded", "pulse pulse--off"],
    checking: ["Checking…", "pulse pulse--off"],
  };
  const [label, cls] = map[state] || map.demo;
  dot.className = cls;
  node.lastChild.textContent = label;
}
