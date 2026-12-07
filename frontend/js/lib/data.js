/* Loads from the verified API, falling back to clearly-labelled demo fixtures. */
import { api } from "./api.js";

export const SESSION = { checked: false, authenticated: false, user: null };

/* Every request belongs to the page render that started it. A page binds that
   generation once (pageLoader) so a follow-up request that only starts after an
   await — even after the user has navigated away — still carries the page it
   was rendered for and can never touch a newer page's connection chip. */
let navigationGeneration = 0;

export function beginNavigation() {
  navigationGeneration += 1;
  return navigationGeneration;
}

/** Bind one page's requests to the generation current when the page is created. */
export function pageLoader() {
  const generation = navigationGeneration;
  return (fetcher, demoFactory = null) => load(fetcher, demoFactory, generation);
}

function emit(detail) {
  document.dispatchEvent(new CustomEvent("datasource", { detail }));
}

/* The catch block of load() must never throw: a request that emitted "pending"
   has to answer with exactly one "result", whatever the fetcher threw and
   whatever the demo factory does. */
function errorKind(err) {
  try { return err && typeof err === "object" ? err.kind : undefined; } catch { return undefined; }
}

function errorMessage(err) {
  try {
    if (err && typeof err === "object" && typeof err.message === "string" && err.message) return err.message;
  } catch { /* the thrown value's message is not readable */ }
  return null;
}

/* A fixture that returns nothing or throws leaves no data to label: callers
   then keep the true auth/error state instead of mislabelling a sign-in or
   failure screen as demo. */
function runDemo(demoFactory) {
  if (typeof demoFactory !== "function") return { ok: false, value: null };
  try {
    const value = demoFactory();
    // Callers pass `() => null` to mean "this section has no demo data", so a
    // null/undefined result is not a fixture that rendered anything.
    if (value === null || value === undefined) return { ok: false, value: null };
    return { ok: true, value };
  } catch (err) {
    console.error("[data] demo fixture threw", err);
    return { ok: false, value: null };
  }
}

export async function load(fetcher, demoFactory = null, generation = navigationGeneration) {
  emit({ state: "pending", generation });
  let settled = false;
  const settle = (source) => {
    if (settled) return;
    settled = true;
    try { emit({ state: "result", source, generation }); }
    catch (err) { console.error("[data] could not announce result", err); }
  };
  try {
    const data = await fetcher();
    SESSION.checked = true;
    SESSION.authenticated = true;
    settle("live");
    return { data, source: "live", error: null, reason: null };
  } catch (err) {
    const kind = errorKind(err);
    const demo = runDemo(demoFactory);
    if (kind === "auth") {
      SESSION.checked = true;
      SESSION.authenticated = false;
      // Demo only when a fixture actually rendered; otherwise say "auth".
      const source = demo.ok ? "demo" : "auth";
      settle(source);
      return { data: demo.value, source, error: "Sign-in required", reason: "auth" };
    }
    const source = demo.ok ? "demo" : "error";
    // A non-sign-in failure is never swallowed: log it even when a demo fixture
    // covers the section, so a real backend fault stays visible.
    console.error("[data] request failed", err);
    settle(source);
    return { data: demo.value, source, error: errorMessage(err) || "Request failed", reason: "error" };
  }
}

/** Confirm a session exists using a protected, read-only endpoint. */
export async function checkSession() {
  try { await api.portfolio(); SESSION.authenticated = true; }
  catch { SESSION.authenticated = false; }
  SESSION.checked = true;
  return SESSION.authenticated;
}
