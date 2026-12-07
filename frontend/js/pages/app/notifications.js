/* Alerts and in-app notification history.

   In-app delivery is real. Email/push are reported as configured or not — they
   are never presented as active when no provider exists. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, table, emptyState, pageHead, authState, errorState, stat } from "../../ui.js";
import { pageLoader } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { dateTime, num, relativeTime, EM_DASH } from "../../lib/format.js";

export function NotificationsPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });
  const createStatus = el("div");
  const historyStatus = el("div");

  /* ---- alert creation form ---- */
  const symbolInput = el("input", { class: "input", type: "text", placeholder: "Symbol (e.g. RELIANCE.NS)", style: { textTransform: "uppercase" } });
  const typeSelect = el("select", { class: "input" },
    el("option", { value: "price" }, "Price"),
    el("option", { value: "indicator" }, "Indicator"),
    el("option", { value: "strategy" }, "Strategy"),
  );
  const conditionSelect = el("select", { class: "input" },
    el("option", { value: "above" }, "Above"),
    el("option", { value: "below" }, "Below"),
    el("option", { value: "cross" }, "Cross"),
  );
  const thresholdInput = el("input", { class: "input", type: "number", step: "0.01", placeholder: "Threshold" });
  const indicatorInput = el("input", { class: "input", type: "text", placeholder: "Indicator (optional)" });
  const enabledInput = el("input", { type: "checkbox" });
  enabledInput.checked = true;
  const createButton = el("button", { class: "btn btn--sm btn--primary", type: "button" }, "Create alert");
  let submitting = false;

  const validate = () => {
    const symbol = symbolInput.value.trim();
    const thresholdRaw = thresholdInput.value.trim();
    if (!symbol) return "Symbol is required.";
    if (thresholdRaw === "") return "Threshold is required.";
    if (!Number.isFinite(Number(thresholdRaw))) return "Threshold must be a number.";
    return null;
  };

  createButton.addEventListener("click", async () => {
    if (submitting) return;
    const err = validate();
    if (err) { createStatus.replaceChildren(notice(el("span", {}, err), "warn")); return; }
    submitting = true;
    createButton.disabled = true;
    createButton.textContent = "Creating…";
    try {
      await api.alertCreate({
        symbol: symbolInput.value.trim().toUpperCase(),
        alert_type: typeSelect.value,
        condition: conditionSelect.value,
        threshold: Number(thresholdInput.value.trim()),
        indicator: indicatorInput.value.trim() || null,
        enabled: enabledInput.checked,
      });
      symbolInput.value = ""; thresholdInput.value = ""; indicatorInput.value = "";
      enabledInput.checked = true;
      createStatus.replaceChildren(notice(el("span", {}, "Alert created."), "info"));
      await reload();
    } catch (e) {
      createStatus.replaceChildren(notice(el("span", {}, e instanceof ApiError ? e.message : "Alert creation failed."), "warn"));
    } finally {
      submitting = false;
      createButton.disabled = false;
      createButton.textContent = "Create alert";
    }
  });

  async function reload() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const [alertsRes, notificationsRes] = await Promise.all([
      loadPage(() => api.alerts(), () => null),
      loadPage(() => api.notifications(), () => null),
    ]);
    if (alertsRes.source === "auth" || notificationsRes.source === "auth") {
      body.replaceChildren(authState());
      return;
    }
    if (alertsRes.source === "error") {
      body.replaceChildren(errorState(alertsRes.error, { retry: reload }));
      return;
    }

    const alerts = Array.isArray(alertsRes.data) ? alertsRes.data : [];
    const notifications = notificationsRes.data?.notifications || [];
    const unread = notificationsRes.data?.unread || 0;
    const channels = notificationsRes.data?.channels || { in_app: true, email: false, push: false };

    const enabled = alerts.filter((a) => a.enabled !== false).length;
    const triggered = alerts.filter((a) => a.triggered).length;

    statsRow.replaceChildren(
      stat({ label: "Alerts", value: String(alerts.length), meta: `${enabled} enabled`, source: alertsRes.source, accent: true }),
      stat({ label: "Triggered", value: String(triggered), meta: "in-app evaluation", source: alertsRes.source }),
      stat({ label: "Unread", value: String(unread), meta: "notification history", source: notificationsRes.source }),
      stat({ label: "Delivery", value: "In-app", meta: channels.email ? "email configured" : "email/push not configured", source: notificationsRes.source }),
    );

    const markAll = el("button", { class: "btn btn--sm", type: "button" }, "Mark all read");
    markAll.addEventListener("click", async () => {
      markAll.disabled = true;
      try {
        await api.notificationsReadAll();
        historyStatus.replaceChildren(notice(el("span", {}, "All notifications marked read."), "info"));
        await reload();
      } catch (err) {
        historyStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Could not mark notifications read."), "warn"));
      } finally {
        markAll.disabled = false;
      }
    });

    const deleteAlert = async (id) => {
      if (!confirm("Delete alert?")) return;
      try { await api.alertDelete(id); await reload(); }
      catch (e) { alert(e.message || "Delete failed"); }
    };

    const toggleAlert = async (id) => {
      try { await api.alertToggle(id); await reload(); }
      catch (e) { alert(e.message || "Toggle failed"); }
    };

    const createCard = card({
      title: "Create alert",
      subtitle: "Stored server-side and evaluated during market scans. In-app notifications are created once per trigger.",
      body: el("div", { class: "stack", style: { gap: "10px" } },
        el("div", { class: "row", style: { gap: "8px", flexWrap: "wrap" } },
          el("div", { class: "stack", style: { gap: "4px", flex: "1", minWidth: "160px" } }, el("span", { class: "xs muted" }, "Symbol"), symbolInput),
          el("div", { class: "stack", style: { gap: "4px", flex: "1", minWidth: "120px" } }, el("span", { class: "xs muted" }, "Type"), typeSelect),
          el("div", { class: "stack", style: { gap: "4px", flex: "1", minWidth: "120px" } }, el("span", { class: "xs muted" }, "Condition"), conditionSelect),
          el("div", { class: "stack", style: { gap: "4px", flex: "1", minWidth: "120px" } }, el("span", { class: "xs muted" }, "Threshold"), thresholdInput),
          el("div", { class: "stack", style: { gap: "4px", flex: "1", minWidth: "140px" } }, el("span", { class: "xs muted" }, "Indicator"), indicatorInput),
        ),
        el("div", { class: "row", style: { gap: "10px", alignItems: "center" } },
          el("label", { class: "row", style: { gap: "6px" } }, enabledInput, el("span", { class: "small" }, "Enabled on creation")),
          createButton,
        ),
        createStatus,
      ),
    });

    body.replaceChildren(
      createCard,
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Alerts",
            subtitle: "Evaluated in-app; duplicate notifications are suppressed by a per-trigger dedupe key.",
            source: alertsRes.source,
            flush: true,
            body: alerts.length
              ? table({
                  columns: [
                    { label: "Symbol", render: (a) => el("span", { class: "sym" }, (a.symbol || "").replace(".NS", "")) },
                    { label: "Condition", render: (a) => el("span", { class: "small" }, a.condition || a.rule || a.type || EM_DASH) },
                    { label: "Threshold", render: (a) => el("span", { class: "mono xs" }, a.threshold != null ? num(a.threshold, 2) : EM_DASH) },
                    { label: "Enabled", render: (a) => badge(a.enabled === false ? "Disabled" : "Enabled", a.enabled === false ? "warn" : "success") },
                    { label: "Triggered", render: (a) => badge(a.triggered ? "Triggered" : "—", a.triggered ? "warn" : "") },
                    {
                      label: "",
                      align: "right",
                      render: (a) => el("div", { class: "row", style: { gap: "6px" } },
                        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => toggleAlert(a.id) }, a.enabled === false ? "Enable" : "Disable"),
                        el("button", { class: "btn btn--sm btn--ghost", type: "button", onclick: () => deleteAlert(a.id) }, "Delete"),
                      ),
                    },
                  ],
                  rows: alerts,
                })
              : emptyState({ title: "No alerts yet", text: "Create one above. Alerts are evaluated during scans.", iconName: "bell" }),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Notification history",
            subtitle: "In-app only. Email and push require a configured provider.",
            source: notificationsRes.source,
            actions: [markAll],
            flush: true,
            body: notifications.length
              ? el("div", { class: "stack", style: { gap: "0" } },
                  ...notifications.map((n) => el("div", {
                    class: "row-between",
                    style: {
                      gap: "10px", alignItems: "flex-start", padding: "10px 0",
                      borderBottom: "1px solid var(--line-soft)", opacity: n.read_at ? "0.6" : "1",
                    },
                  },
                    el("div", {},
                      el("div", { class: "small", style: { color: "var(--text)" } }, n.title),
                      n.body ? el("div", { class: "xs muted" }, n.body) : null,
                      el("div", { class: "xs dim" }, relativeTime(n.created_at)),
                    ),
                    n.read_at
                      ? badge("Read", "")
                      : el("button", {
                          class: "btn btn--sm btn--ghost", type: "button",
                          onclick: async () => {
                            try { await api.notificationRead(n.id); await reload(); }
                            catch (err) { historyStatus.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Could not mark read."), "warn")); }
                          },
                        }, "Mark read"),
                  )),
                )
              : emptyState({ title: "No notifications", text: "Triggered alerts appear here once a scan evaluates them.", iconName: "bell" }),
          }),
          historyStatus,
          card({
            title: "Delivery channels",
            body: el("div", { class: "stack", style: { gap: "8px" } },
              channelRow("In-app", true, "Delivered inside the dashboard"),
              channelRow("Email", channels.email, channels.email ? "SMTP configured" : "SMTP_HOST not configured"),
              channelRow("Push", channels.push, channels.push ? "Push provider configured" : "PUSH_PROVIDER / PUSH_API_KEY not configured"),
            ),
          }),
        ),
      ),
    );
  }

  function channelRow(label, active, detail) {
    return el("div", { class: "row-between", style: { padding: "6px 0" } },
      el("div", {},
        el("div", { class: "small strong" }, label),
        el("div", { class: "xs muted" }, detail),
      ),
      badge(active ? "Active" : "Not configured", active ? "success" : "warn"),
    );
  }

  setTimeout(reload);

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({ title: "Notifications & alerts", description: "Price alerts, in-app delivery and notification history.", actions: [badge("In-app active", "success")] }),
    statsRow,
    body,
  );
}
