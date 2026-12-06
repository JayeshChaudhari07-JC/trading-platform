import { defineRoutes, onChange, start, currentRoute } from "./lib/router.js";
import { routes } from "./routes.js";
import {
  renderPublicShell, renderAppShell, renderAuthShell,
  setActiveNav, setTopbarTitle, setConnection, closeMobileNav, closeDrawer,
} from "./shell.js";
import { NotFoundPage } from "./pages/app/modules.js";
import { beginNavigation } from "./lib/data.js";

const root = document.getElementById("app");
let shellKind = null;

/* Each request carries the navigation generation it started in. Aggregate the
   current page's pending requests and settled results so the topbar chip never
   claims a live backend while any displayed section is demo data, and never
   shows Live while a current-page request is still pending. A response from a
   previous page carries an older generation and is ignored. */
let seenSources = new Set();
let pendingRequests = 0;
let navigationGeneration = 0;
let idleTimer = null;

function resetConnectionState() {
  seenSources = new Set();
  pendingRequests = 0;
  clearTimeout(idleTimer);
  // Never carry the previous page's label onto a page whose loads are pending.
  setConnection("checking");
  // A page with no data loads must not sit on "Checking…" forever.
  idleTimer = setTimeout(() => {
    if (pendingRequests === 0 && seenSources.size === 0) setConnection("idle");
  }, 0);
}

const SOURCE_STATES = new Set(["live", "demo", "auth", "error"]);

function resultSource(source) {
  return SOURCE_STATES.has(source) ? source : "error";
}

function updateConnectionChip() {
  if (pendingRequests > 0) { setConnection("checking"); return; }
  if (!seenSources.size) { setConnection("idle"); return; }
  // Two or more distinct states on one page: never let live data hide a demo,
  // sign-in or failed section — the page banner names which sections those are.
  if (seenSources.size > 1) { setConnection("mixed"); return; }
  setConnection([...seenSources][0]);
}

defineRoutes(routes, {
  fallback: { shell: "public", title: "Page not found", view: ({ path }) => NotFoundPage({ path }) },
});

function buildShell(kind, route) {
  if (kind === "app") renderAppShell(root, { title: route.title });
  else if (kind === "auth") renderAuthShell(root);
  else renderPublicShell(root, { active: route.path });
  shellKind = kind;
}

onChange((route) => {
  // A menu opened for the previous page must not carry over to the next one.
  closeMobileNav();
  navigationGeneration = beginNavigation();
  resetConnectionState();
  closeDrawer();
  const kind = route.route.shell || "public";
  if (kind !== shellKind) buildShell(kind, route.route);
  if (kind === "app") {
    setActiveNav(route.path.startsWith("/app/signals/") ? "/app/signals" : route.path);
    setTopbarTitle(route.route.title);
  } else {
    setActiveNav(route.path);
  }
});

document.addEventListener("datasource", (event) => {
  const detail = event.detail || {};
  // Ignore responses that started before the current navigation.
  if (detail.generation !== navigationGeneration) return;
  if (detail.state === "pending") {
    pendingRequests += 1;
    updateConnectionChip();
    return;
  }
  if (detail.state === "result") {
    pendingRequests = Math.max(0, pendingRequests - 1);
    // Keep the real state: live data, demo fixtures, sign-in required, or a
    // failed request. The last two must never be relabelled as demo.
    seenSources.add(resultSource(detail.source));
    clearTimeout(idleTimer);
    updateConnectionChip();
  }
});

/* Rebuild shell when crossing between public and workspace sections. */
window.addEventListener("datasource:auth", () => {
  shellKind = null;
  buildShell((currentRoute()?.route?.shell) || "public", currentRoute()?.route || {});
});

start().finally(() => {
  document.body.classList.add("is-ready");
  const boot = root.querySelector(".boot");
  if (boot) boot.remove();
});
