import { el, icon } from "../../lib/dom.js";
import { api, ApiError } from "../../lib/api.js";
import { navigate } from "../../lib/router.js";
import { SESSION } from "../../lib/data.js";
import { badge, notice } from "../../ui.js";

function field({ id, label, type = "text", placeholder, autocomplete, hint, trailing = null }) {
  return el("div", { class: "field" },
    el("label", { class: "field__label", for: id }, label),
    el("div", { style: { position: "relative" } },
      el("input", { class: "input", id, name: id, type, placeholder, autocomplete, required: true, style: trailing ? { paddingRight: "44px" } : {} }),
      trailing,
    ),
    hint ? el("span", { class: "field__hint" }, hint) : null,
  );
}

function errorBox(message) {
  return el("div", { class: "form-error", role: "alert" }, icon("alert"), el("span", {}, message));
}

/* ---------------- Login ---------------- */
export function LoginPage() {
  const errorSlot = el("div");
  const submit = el("button", { class: "btn btn--primary btn--block btn--lg", type: "submit" }, "Sign in", icon("arrowRight"));

  const form = el("form", {
    class: "stack",
    onsubmit: async (event) => {
      event.preventDefault();
      errorSlot.replaceChildren();
      const input = form.querySelector("#password");
      const value = input.value;
      if (!value) { errorSlot.append(errorBox("Enter your dashboard password.")); return; }
      submit.disabled = true;
      submit.replaceChildren("Signing in…");
      try {
        await api.login(value);
        SESSION.authenticated = true;
        const next = new URLSearchParams(location.search).get("next");
        const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : null;
        navigate(safeNext || "/app");
      } catch (err) {
        submit.disabled = false;
        submit.replaceChildren("Sign in", icon("arrowRight"));
        if (err instanceof ApiError) {
          if (err.status === 401) errorSlot.append(errorBox("That password was rejected. Check it and try again."));
          else if (err.status === 429) errorSlot.append(errorBox("Too many attempts. Wait a few minutes before trying again."));
          else if (err.status === 501 || err.status === 503) errorSlot.append(errorBox("Live sign-in is unavailable on this preview server — the FastAPI authentication API is not serving this page yet."));
          else errorSlot.append(errorBox(err.message));
        } else {
          errorSlot.append(errorBox("Unexpected error while signing in."));
        }
      }
    },
  },
    /* Password managers expect a username field; this build has no usernames. */
    el("input", { class: "sr-only", type: "text", name: "username", autocomplete: "username", tabindex: "-1", "aria-hidden": "true", value: "jayu-trader" }),
    field({ id: "password", label: "Dashboard password", type: "password", placeholder: "Enter your password", autocomplete: "current-password" }),
    errorSlot,
    submit,
  );

  return el("div", { class: "auth-card" },
    el("div", { class: "row-between" },
      el("div", { class: "row" }, el("span", { class: "avatar" }, icon("lock")),
        el("div", {}, el("div", { class: "small strong", style: { color: "var(--text)" } }, "Protected workspace"), el("div", { class: "xs dim" }, "Single-password session"))),
      el("a", { class: "small dim", href: "/" }, "← Back to site"),
    ),
    el("div", {}, el("h1", {}, "Sign in to JAYU"), el("p", { class: "small muted", style: { marginTop: "6px" } }, "This dashboard is protected by one shared password. Sessions last eight hours.")),
    form,
    el("div", { class: "divider" }),
    el("div", { class: "stack", style: { gap: "10px" } },
      notice(el("span", {}, el("b", {}, "Accounts do not exist yet. "), "There is no registration, password reset or per-user portfolio in the backend. This is a single-user research tool."), "warn"),
      el("div", { class: "row-between" },
        el("a", { class: "small", href: "/forgot-password", style: { color: "var(--text-2)" } }, "Forgot password?"),
        el("a", { class: "small", href: "/app", style: { color: "var(--accent)" } }, "Preview as demo →"),
      ),
    ),
  );
}

/* ---------------- Register ---------------- */
export function RegisterPage() {
  return el("div", { class: "auth-card" },
    el("a", { class: "small dim", href: "/" }, "← Back to site"),
    el("div", {}, el("h1", {}, "Registration unavailable"), el("p", { class: "small muted", style: { marginTop: "6px" } },
      "Accounts are not implemented in this build, so no registration form is shown — filling one in would not create anything.")),
    notice(el("span", {}, el("b", {}, "What exists today: "), "one shared password, one paper portfolio (a single database row), no user table, no email delivery. Multi-user accounts are a planned module that requires a schema migration, identity storage and per-user data scoping."), "warn"),
    el("div", { class: "card card--quiet" },
      el("div", { class: "card__title" }, "What launching accounts would require"),
      el("ol", { class: "small muted", style: { marginTop: "10px", paddingLeft: "18px", listStyle: "decimal", display: "grid", gap: "7px" } },
        el("li", {}, "A users table with email verification and password hashing."),
        el("li", {}, "A per-user foreign key on portfolio, positions and signal history."),
        el("li", {}, "Email delivery for verification and password reset."),
        el("li", {}, "Session scoping so one user cannot read another's portfolio."),
        el("li", {}, "A privacy policy and data-deletion path that covers identified users."),
      ),
    ),
    el("div", { class: "row" },
      el("a", { class: "btn btn--primary", href: "/login" }, "Sign in instead"),
      el("a", { class: "btn", href: "/app" }, "Preview the dashboard"),
    ),
    el("p", { class: "xs dim" }, "Beta access is currently limited to the single deployment password."),
  );
}

/* ---------------- Forgot password ---------------- */
export function ForgotPasswordPage() {
  return el("div", { class: "auth-card" },
    el("a", { class: "small dim", href: "/login" }, "← Back to sign in"),
    el("div", {}, el("h1", {}, "Password recovery"), el("p", { class: "small muted", style: { marginTop: "6px" } },
      "There is no self-service reset, because the platform stores no email address and sends no mail.")),
    notice(el("span", {}, el("b", {}, "How to recover access: "), "the dashboard password is an scrypt verifier held in the deployment's AUTH_PASSWORD_HASH secret. The operator regenerates it locally with scripts/generate_auth_hash.py and updates that secret — no database change is needed."), "warn"),
    el("div", { class: "card card--quiet" },
      el("div", { class: "card__title" }, "Operator steps"),
      el("ol", { class: "small muted", style: { marginTop: "10px", paddingLeft: "18px", listStyle: "decimal", display: "grid", gap: "7px" } },
        el("li", {}, "Run the hash generator locally; it prompts without echoing."),
        el("li", {}, "Replace AUTH_PASSWORD_HASH in the deployment secrets."),
        el("li", {}, "Redeploy so the new verifier is loaded."),
        el("li", {}, "Sign in with the new password; existing sessions expire on their own."),
      ),
    ),
    el("div", { class: "row" },
      el("a", { class: "btn btn--primary", href: "/login" }, "Back to sign in"),
      el("a", { class: "btn", href: "/app" }, "Preview as demo"),
    ),
  );
}
