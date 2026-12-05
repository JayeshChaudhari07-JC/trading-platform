/* Loads from the verified API, falling back to clearly-labelled demo fixtures. */
import { api } from "./api.js";

export const SESSION = { checked: false, authenticated: false };

export async function load(fetcher, demoFactory = null) {
  try {
    const data = await fetcher();
    SESSION.checked = true;
    SESSION.authenticated = true;
    document.dispatchEvent(new CustomEvent("datasource", { detail: { source: "live" } }));
    return { data, source: "live", error: null };
  } catch (err) {
    if (err.kind === "auth") {
      SESSION.authenticated = false;
      SESSION.checked = true;
      return { data: demoFactory ? demoFactory() : null, source: demoFactory ? "demo" : "auth", error: "Sign-in required" };
    }
    document.dispatchEvent(new CustomEvent("datasource", { detail: { source: "demo" } }));
    return {
      data: demoFactory ? demoFactory() : null,
      source: demoFactory ? "demo" : "error",
      error: err.message || "Request failed",
    };
  }
}

/** Confirm a session exists using a protected, read-only endpoint. */
export async function checkSession() {
  try { await api.portfolio(); SESSION.authenticated = true; }
  catch { SESSION.authenticated = false; }
  SESSION.checked = true;
  return SESSION.authenticated;
}
