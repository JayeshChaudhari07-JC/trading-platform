/* Minimal history-API router: nested paths, params, links, scroll restoration. */

const routes = [];
let notFound = null;
let afterEach = null;
let current = null;
let changeListeners = [];

export function defineRoutes(list, { fallback } = {}) {
  routes.length = 0;
  list.forEach((r) => routes.push(normalize(r)));
  notFound = fallback || null;
}

function normalize(route) {
  const parts = route.path.split("/").filter(Boolean);
  return { ...route, parts, path: "/" + parts.join("/") };
}

export function match(pathname) {
  const clean = pathname.replace(/\/+$/, "") || "/";
  const segs = clean.split("/").filter(Boolean);
  for (const route of routes) {
    if (route.parts.length !== segs.length) continue;
    const params = {};
    let ok = true;
    for (let i = 0; i < route.parts.length; i++) {
      const p = route.parts[i];
      if (p.startsWith(":")) params[p.slice(1)] = decodeURIComponent(segs[i]);
      else if (p !== segs[i]) { ok = false; break; }
    }
    if (ok) return { route, params, path: clean };
  }
  return null;
}

export function navigate(to, { replace = false, silent = false } = {}) {
  const url = new URL(to, location.origin);
  if (url.pathname === location.pathname && url.search === location.search) {
    render({ silent });
    return;
  }
  history[replace ? "replaceState" : "pushState"]({}, "", url.pathname + url.search + url.hash);
  render({ silent });
}

export function currentRoute() { return current; }

export function onChange(fn) { changeListeners.push(fn); }

export async function render({ silent = false } = {}) {
  const found = match(location.pathname);
  const target = found || (notFound ? { route: { ...notFound, params: {} }, params: {}, path: location.pathname } : null);
  if (!target) return;

  current = { ...target, params: target.params };
  // Listeners build the shell (and therefore the outlet) before we look it up.
  changeListeners.forEach((fn) => { try { fn(current); } catch (e) { console.error(e); } });

  const outlet = document.getElementById("route-outlet");
  if (!outlet) return;

  if (!silent) window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });
  document.title = (target.route.title ? `${target.route.title} · JAYU` : "JAYU");

  try {
    const content = await target.route.view(target.params, { path: target.path });
    outlet.replaceChildren();
    if (content) outlet.append(content);
  } catch (err) {
    console.error("[route]", err);
    outlet.replaceChildren();
    const box = document.createElement("div");
    box.className = "card";
    box.innerHTML = `<div class="empty"><div class="empty__icon">!</div>
      <p class="empty__title">This page could not be rendered</p>
      <p class="empty__text">${escapeHtml(err && err.message ? err.message : "Unknown error")}</p></div>`;
    outlet.append(box);
  }

  if (afterEach) afterEach(current);
  if (!silent) document.dispatchEvent(new CustomEvent("route:rendered", { detail: current }));
}

export function setAfterEach(fn) { afterEach = fn; }

export function start() {
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-link], a[href^='/']");
    if (!link) return;
    if (link.target === "_blank" || link.hasAttribute("download")) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
    const href = link.getAttribute("href");
    if (!href || href.startsWith("//") || link.dataset.external !== undefined) return;
    if (link.getAttribute("href").startsWith("#")) return;
    event.preventDefault();
    navigate(href);
  });
  window.addEventListener("popstate", () => render());
  return render();
}

export function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
