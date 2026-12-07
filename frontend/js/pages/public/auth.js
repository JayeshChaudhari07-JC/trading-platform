import { el, icon } from "../../lib/dom.js";
import { api, ApiError } from "../../lib/api.js";
import { navigate } from "../../lib/router.js";
import { SESSION } from "../../lib/data.js";
import { notice } from "../../ui.js";

function field({ id, label, type = "text", placeholder, autocomplete, hint, value = "", required = true }) {
  return el("div", { class: "field" },
    el("label", { class: "field__label", for: id }, label),
    el("input", {
      class: "input", id, name: id, type, placeholder, autocomplete,
      required, value, minlength: type === "password" ? "12" : null,
    }),
    hint ? el("span", { class: "field__hint" }, hint) : null,
  );
}

function errorBox(message) {
  return el("div", { class: "form-error", role: "alert" }, icon("alert"), el("span", {}, message));
}

function authCard(content) {
  return el("div", { class: "auth-card" }, content);
}

function backLink(href, text = "← Back to site") {
  return el("a", { class: "small dim", href }, text);
}

function errorMessage(err, fallback) {
  if (err instanceof ApiError) {
    if (err.status === 429) return "Too many attempts. Wait a few minutes before trying again.";
    if (err.status === 400 || err.status === 401 || err.status === 409) return err.message;
    if (err.kind === "auth") return "Your session is not valid. Sign in again.";
    if (err.status === 503) return "Authentication is unavailable on this deployment.";
    return err.message;
  }
  return fallback;
}

function submitButton(label) {
  return el("button", { class: "btn btn--primary btn--block btn--lg", type: "submit" }, label, icon("arrowRight"));
}

/* ---------------- Login ---------------- */
export function LoginPage() {
  const errorSlot = el("div");
  const submit = submitButton("Sign in");

  const form = el("form", {
    class: "stack",
    onsubmit: async (event) => {
      event.preventDefault();
      errorSlot.replaceChildren();
      const email = form.querySelector("#email").value.trim();
      const password = form.querySelector("#password").value;
      if (!email || !password) { errorSlot.append(errorBox("Enter your email and password.")); return; }
      submit.disabled = true;
      submit.replaceChildren("Signing in…");
      try {
        const result = await api.login(email, password);
        SESSION.authenticated = true;
        SESSION.user = result.user;
        const next = new URLSearchParams(location.search).get("next");
        const safeNext = next && next.startsWith("/") && !next.startsWith("//") ? next : null;
        navigate(safeNext || "/app");
      } catch (err) {
        submit.disabled = false;
        submit.replaceChildren("Sign in", icon("arrowRight"));
        errorSlot.append(errorBox(err instanceof ApiError && err.status === 401
          ? "That email and password combination was not accepted."
          : errorMessage(err, "Unexpected error while signing in.")));
      }
    },
  },
    field({ id: "email", label: "Email", type: "email", placeholder: "you@example.com", autocomplete: "username" }),
    field({ id: "password", label: "Password", type: "password", placeholder: "Enter your password", autocomplete: "current-password", required: true }),
    errorSlot,
    submit,
  );

  return authCard([
    el("div", { class: "row-between" },
      el("div", { class: "row" }, el("span", { class: "avatar" }, icon("lock")),
        el("div", {}, el("div", { class: "small strong", style: { color: "var(--text)" } }, "Protected workspace"), el("div", { class: "xs dim" }, "Per-account session"))),
      backLink("/"),
    ),
    el("div", {}, el("h1", {}, "Sign in to JAYU"), el("p", { class: "small muted", style: { marginTop: "6px" } }, "Each account has its own portfolio, watchlist and alerts. Sessions last eight hours and can be revoked.")),
    form,
    el("div", { class: "divider" }),
    el("div", { class: "row-between" },
      el("a", { class: "small", href: "/forgot-password", style: { color: "var(--text-2)" } }, "Forgot password?"),
      el("a", { class: "small", href: "/register", style: { color: "var(--accent)" } }, "Create an account →"),
    ),
  ]);
}

/* ---------------- Register ---------------- */
export function RegisterPage() {
  const errorSlot = el("div");
  const submit = submitButton("Create account");

  const form = el("form", {
    class: "stack",
    onsubmit: async (event) => {
      event.preventDefault();
      errorSlot.replaceChildren();
      const email = form.querySelector("#email").value.trim();
      const password = form.querySelector("#password").value;
      const confirm = form.querySelector("#confirm").value;
      const referral = form.querySelector("#referral").value.trim();
      if (password !== confirm) { errorSlot.append(errorBox("The two passwords do not match.")); return; }
      submit.disabled = true;
      submit.replaceChildren("Creating account…");
      try {
        const result = await api.register(email, password, referral || null);
        SESSION.authenticated = true;
        SESSION.user = result.user;
        navigate("/app");
      } catch (err) {
        submit.disabled = false;
        submit.replaceChildren("Create account", icon("arrowRight"));
        errorSlot.append(errorBox(errorMessage(err, "Registration failed. Try again.")));
      }
    },
  },
    field({ id: "email", label: "Email", type: "email", placeholder: "you@example.com", autocomplete: "username" }),
    field({ id: "password", label: "Password", type: "password", placeholder: "At least 12 characters", autocomplete: "new-password", hint: "Minimum 12 characters. Stored only as a salted scrypt verifier." }),
    field({ id: "confirm", label: "Confirm password", type: "password", placeholder: "Repeat your password", autocomplete: "new-password" }),
    field({ id: "referral", label: "Referral code (optional)", placeholder: "e.g. AB12CD34", autocomplete: "off", required: false, hint: "Only applied at signup, once per account. Rewards are reviewed before release." }),
    errorSlot,
    submit,
  );

  return authCard([
    backLink("/"),
    el("div", {}, el("h1", {}, "Create your account"), el("p", { class: "small muted", style: { marginTop: "6px" } }, "You get a private paper-trading portfolio with virtual capital. No broker connection and no real money.")),
    form,
    el("div", { class: "divider" }),
    notice(el("span", {}, el("b", {}, "Paper trading only. "), "Positions, watchlists and alerts are isolated per account and cannot be seen by other users."), "info"),
    el("div", { class: "row" }, el("a", { class: "btn btn--primary", href: "/login" }, "Sign in instead")),
  ]);
}

/* ---------------- Forgot password ---------------- */
export function ForgotPasswordPage() {
  const slot = el("div");
  const submit = submitButton("Send reset link");

  const form = el("form", {
    class: "stack",
    onsubmit: async (event) => {
      event.preventDefault();
      slot.replaceChildren();
      const email = form.querySelector("#email").value.trim();
      submit.disabled = true;
      submit.replaceChildren("Sending…");
      try {
        const result = await api.forgotPassword(email);
        slot.append(notice(el("span", {}, el("b", {}, "Check your inbox. "), result.detail), "info"));
      } catch (err) {
        slot.append(errorBox(errorMessage(err, "Could not submit the request.")));
      } finally {
        submit.disabled = false;
        submit.replaceChildren("Send reset link", icon("arrowRight"));
      }
    },
  },
    field({ id: "email", label: "Email", type: "email", placeholder: "you@example.com", autocomplete: "username" }),
    slot,
    submit,
  );

  return authCard([
    backLink("/login", "← Back to sign in"),
    el("div", {}, el("h1", {}, "Password recovery"), el("p", { class: "small muted", style: { marginTop: "6px" } }, "If an account exists for the address you enter, a single-use reset link is sent. The response is always the same, so this page cannot be used to discover registered emails.")),
    form,
    el("p", { class: "xs dim" }, "Reset links expire after 30 minutes and can be used once. Resetting a password signs out every existing session."),
  ]);
}

/* ---------------- Reset password ---------------- */
export function ResetPasswordPage() {
  const token = new URLSearchParams(location.search).get("token") || "";
  const errorSlot = el("div");
  const submit = submitButton("Set new password");

  if (!token) {
    return authCard([
      backLink("/forgot-password", "← Request a new link"),
      el("div", {}, el("h1", {}, "Reset link required"), el("p", { class: "small muted", style: { marginTop: "6px" } }, "This page needs a valid reset token. Request a new link to continue.")),
      el("a", { class: "btn btn--primary", href: "/forgot-password" }, "Request a reset link"),
    ]);
  }

  const form = el("form", {
    class: "stack",
    onsubmit: async (event) => {
      event.preventDefault();
      errorSlot.replaceChildren();
      const password = form.querySelector("#password").value;
      const confirm = form.querySelector("#confirm").value;
      const referral = form.querySelector("#referral").value.trim();
      if (password !== confirm) { errorSlot.append(errorBox("The two passwords do not match.")); return; }
      submit.disabled = true;
      submit.replaceChildren("Updating…");
      try {
        await api.resetPassword(token, password);
        navigate("/login?reset=1");
      } catch (err) {
        submit.disabled = false;
        submit.replaceChildren("Set new password", icon("arrowRight"));
        errorSlot.append(errorBox(errorMessage(err, "The reset link could not be used.")));
      }
    },
  },
    field({ id: "password", label: "New password", type: "password", placeholder: "At least 12 characters", autocomplete: "new-password" }),
    field({ id: "confirm", label: "Confirm new password", type: "password", placeholder: "Repeat the new password", autocomplete: "new-password" }),
    errorSlot,
    submit,
  );

  return authCard([
    backLink("/login", "← Back to sign in"),
    el("div", {}, el("h1", {}, "Choose a new password"), el("p", { class: "small muted", style: { marginTop: "6px" } }, "This link is single-use. Setting a new password signs out every existing session.")),
    form,
  ]);
}
