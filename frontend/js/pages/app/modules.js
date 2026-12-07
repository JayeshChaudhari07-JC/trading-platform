/* Account pages shared by every workspace: profile, settings and 404. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, kv, pageHead, authState, errorState } from "../../ui.js";
import { pageLoader } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { dateTime, EM_DASH } from "../../lib/format.js";

/* ==================== PROFILE ==================== */
export function ProfilePage() {
  const loadPage = pageLoader();
  const body = el("div");

  (async () => {
    const res = await loadPage(() => api.me(), () => null);
    if (res.source === "auth") { body.replaceChildren(authState()); return; }
    if (res.source === "error") { body.replaceChildren(errorState(res.error, { retry: () => location.reload() })); return; }
    const u = res.data?.user || {};
    const email = u.email || "—";
    const initials = email.slice(0, 2).toUpperCase();
    body.replaceChildren(
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Account",
            body: el("div", { class: "stack", style: { gap: "16px" } },
              el("div", { class: "row", style: { gap: "14px", alignItems: "center" } },
                el("span", { class: "avatar", style: { width: "46px", height: "46px", fontSize: "15px" } }, initials),
                el("div", {},
                  el("div", { class: "strong" }, email),
                  el("div", { class: "small dim" }, `${u.role || "user"} account · ${u.is_active ? "active" : "disabled"}`),
                ),
              ),
              el("div", { class: "divider" }),
              kv([
                ["User ID", u.id != null ? String(u.id) : EM_DASH],
                ["Email", email],
                ["Role", u.role || "user"],
                ["Status", u.is_active ? "Active" : "Disabled"],
                ["Created", u.created_at ? dateTime(u.created_at) : EM_DASH],
                ["Session TTL", "8 hours"],
                ["Session storage", "Signed HttpOnly cookie"],
              ]),
            ),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Security posture",
            body: kv([
              ["Password storage", "scrypt verifier in DB"],
              ["Origin checks", "On all write requests"],
              ["Rate limiting", "Per-IP on sign-in"],
              ["Cookie flags", "HttpOnly · Secure (prod) · SameSite=Strict"],
              ["CSRF", "Double-submit token"],
            ]),
          }),
          card({
            title: "Quick links",
            body: el("div", { class: "stack", style: { gap: "8px" } },
              el("a", { class: "btn btn--sm", href: "/app/settings" }, "Account settings"),
              el("a", { class: "btn btn--sm", href: "/app/portfolio" }, "Portfolio"),
              el("a", { class: "btn btn--sm", href: "/app/watchlist" }, "Watchlist"),
            ),
          }),
        ),
      ),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Profile", description: "Your account and session details." }),
    body,
  );
}

/* ==================== SETTINGS ==================== */
export function SettingsPage() {
  const loadPage = pageLoader();
  const status = el("div");
  const body = el("div");

  const showStatus = (message, variant = "info") => {
    status.replaceChildren(notice(el("span", {}, message), variant));
  };

  const savePreference = async (key, value, input) => {
    if (input) input.disabled = true;
    try {
      await api.updatePreferences({ [key]: value });
      showStatus("Preference saved.", "info");
    } catch (err) {
      if (input) input.checked = !value;
      showStatus(err instanceof ApiError ? err.message : "Could not save preference.", "warn");
    } finally {
      if (input) input.disabled = false;
    }
  };

  const toggleRow = (title, text, control) => el("div", { class: "row-between", style: { padding: "12px 0", borderBottom: "1px solid var(--line-soft)" } },
    el("div", {}, el("div", { class: "small strong" }, title), el("div", { class: "xs muted", style: { maxWidth: "50ch" } }, text)),
    control,
  );

  (async () => {
    const res = await loadPage(() => api.preferences(), () => ({ preferences: {} }));
    if (res.source === "auth") { body.replaceChildren(authState()); return; }
    if (res.source === "error") { body.replaceChildren(errorState(res.error, { retry: () => location.reload() })); return; }
    const prefs = res.data?.preferences || {};

    const prefCheckbox = (key, label) => {
      const input = el("input", { type: "checkbox" });
      input.checked = !!prefs[key];
      input.addEventListener("change", () => savePreference(key, input.checked, input));
      return input;
    };

    /* ---- password change form ---- */
    const currentInput = el("input", { class: "input", type: "password", placeholder: "Current password", autocomplete: "current-password" });
    const newInput = el("input", { class: "input", type: "password", placeholder: "New password (min 12 chars)", autocomplete: "new-password" });
    const confirmInput = el("input", { class: "input", type: "password", placeholder: "Confirm new password", autocomplete: "new-password" });
    const pwButton = el("button", { class: "btn btn--sm btn--primary", type: "button" }, "Change password");
    const pwStatus = el("div");
    pwButton.addEventListener("click", async () => {
      if (pwButton.disabled) return;
      const current = currentInput.value;
      const next = newInput.value;
      const confirm = confirmInput.value;
      if (!current || !next) { pwStatus.replaceChildren(notice(el("span", {}, "Current and new passwords are required."), "warn")); return; }
      if (next !== confirm) { pwStatus.replaceChildren(notice(el("span", {}, "New passwords do not match."), "warn")); return; }
      if (next.length < 12) { pwStatus.replaceChildren(notice(el("span", {}, "New password must be at least 12 characters."), "warn")); return; }
      pwButton.disabled = true;
      pwButton.textContent = "Changing…";
      try {
        await api.changePassword(current, next);
        currentInput.value = ""; newInput.value = ""; confirmInput.value = "";
        pwStatus.replaceChildren(notice(el("span", {}, "Password updated. Other sessions were signed out."), "info"));
      } catch (err) {
        pwStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Password change failed."), "warn"));
      } finally {
        pwButton.disabled = false;
        pwButton.textContent = "Change password";
      }
    });

    /* ---- export ---- */
    const exportButton = el("button", { class: "btn btn--sm", type: "button" }, "Export portfolio data");
    const exportStatus = el("div");
    exportButton.addEventListener("click", async () => {
      if (exportButton.disabled) return;
      exportButton.disabled = true;
      exportButton.textContent = "Exporting…";
      try {
        const data = await api.portfolioExport();
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `portfolio-export-${new Date().toISOString().slice(0, 10)}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        exportStatus.replaceChildren(notice(el("span", {}, "Portfolio data exported."), "info"));
      } catch (err) {
        exportStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Export failed."), "warn"));
      } finally {
        exportButton.disabled = false;
        exportButton.textContent = "Export portfolio data";
      }
    });

    /* ---- reset ---- */
    const phraseInput = el("input", { class: "input", placeholder: "Type RESET MY PORTFOLIO", style: { maxWidth: "260px" } });
    const resetButton = el("button", { class: "btn btn--sm btn--danger", type: "button", disabled: true }, "Reset portfolio");
    const resetStatus = el("div");
    phraseInput.addEventListener("input", () => { resetButton.disabled = phraseInput.value !== "RESET MY PORTFOLIO"; });
    resetButton.addEventListener("click", async () => {
      if (resetButton.disabled) return;
      if (!confirm("This permanently deletes all paper positions and history. Continue?")) return;
      resetButton.disabled = true;
      resetButton.textContent = "Resetting…";
      try {
        await api.portfolioReset(phraseInput.value);
        phraseInput.value = "";
        resetButton.disabled = true;
        resetStatus.replaceChildren(notice(el("span", {}, "Portfolio reset to initial virtual capital."), "info"));
      } catch (err) {
        resetStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Reset failed."), "warn"));
        resetButton.disabled = phraseInput.value !== "RESET MY PORTFOLIO";
      } finally {
        resetButton.textContent = "Reset portfolio";
      }
    });

    body.replaceChildren(
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Interface",
            body: el("div", {},
              toggleRow("Theme", "JAYU ships a single dark trading theme; a light theme is not designed.", el("span", { class: "badge" }, "Dark")),
              toggleRow("Reduced motion", "Respects the operating system's reduced-motion preference automatically.", el("span", { class: "badge badge--success" }, "Auto")),
              toggleRow("Compact tables", "Stored as a preference.", prefCheckbox("compact_tables", "Compact tables")),
              toggleRow("Currency", "All monetary values are INR.", el("span", { class: "badge" }, "INR")),
            ),
          }),
          card({
            title: "Notifications",
            subtitle: "Stored as preferences. Delivery requires an email/push provider (see Notifications page).",
            body: el("div", {},
              toggleRow("Signal alerts", "In-app alert evaluation only; email/push delivery not configured.", prefCheckbox("signal_alerts", "Signal alerts")),
              toggleRow("Exit alerts", "In-app alert evaluation only; email/push delivery not configured.", prefCheckbox("exit_alerts", "Exit alerts")),
              toggleRow("Daily summary", "Scheduled job runs 15:30 IST Mon–Fri; email only if SMTP configured.", prefCheckbox("daily_summary", "Daily summary")),
            ),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Security",
            body: el("div", { class: "stack", style: { gap: "12px" } },
              el("p", { class: "small muted" }, "Change your password. Other active sessions are signed out on success."),
              currentInput,
              newInput,
              confirmInput,
              pwButton,
              pwStatus,
              el("div", { class: "xs dim" }, "Forgot password flow is also available."),
              el("a", { class: "btn btn--sm", href: "/forgot-password" }, "Forgot password", icon("arrowRight")),
            ),
          }),
          card({
            title: "Data",
            body: el("div", { class: "stack", style: { gap: "12px" } },
              el("p", { class: "small muted" }, "Download your portfolio summary, positions and trade history as JSON."),
              exportButton,
              exportStatus,
            ),
          }),
          card({
            title: "Danger zone",
            body: el("div", { class: "stack", style: { gap: "12px" } },
              el("p", { class: "small muted" }, "Resetting the paper portfolio deletes all positions and history and restores initial virtual capital. This is irreversible."),
              phraseInput,
              resetButton,
              resetStatus,
              el("div", { class: "xs dim" }, "Type the exact phrase RESET MY PORTFOLIO to enable."),
            ),
          }),
        ),
      ),
    );
  })();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Account settings", description: "Preferences, security and data management for your account." }),
    status,
    body,
  );
}

/* ==================== 404 ==================== */
export function NotFoundPage({ path }) {
  return el("div", { class: "card", style: { margin: "48px auto", maxWidth: "560px" } },
    el("h1", { class: "sr-only" }, "Page not found"),
    emptyState({
      title: "Page not found",
      text: `No route is registered for ${path || location.pathname}. Check the address or return to the terminal.`,
      iconName: "search",
      action: el("div", { class: "row" },
        el("a", { class: "btn btn--sm btn--primary", href: "/app" }, "Open terminal"),
        el("a", { class: "btn btn--sm", href: "/" }, "Home"),
      ),
    }),
  );
}
