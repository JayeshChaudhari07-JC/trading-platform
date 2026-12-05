import { defineRoutes, onChange, start, currentRoute } from "./lib/router.js";
import { routes } from "./routes.js";
import {
  renderPublicShell, renderAppShell, renderAuthShell,
  setActiveNav, setTopbarTitle, setConnection, closeMobileNav, closeDrawer,
} from "./shell.js";
import { NotFoundPage } from "./pages/app/modules.js";

const root = document.getElementById("app");
let shellKind = null;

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
  setConnection(event.detail?.source === "live" ? "live" : "demo");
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
