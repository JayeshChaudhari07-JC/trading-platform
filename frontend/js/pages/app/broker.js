/* Broker linking: catalogue, consent-based linking, health and revocation. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, table, emptyState, pageHead, authState, errorState, stat } from "../../ui.js";
import { pageLoader } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { dateTime, EM_DASH } from "../../lib/format.js";

const STATUS = {
  connected: ["Connected", "success"],
  pending: ["Pending", "warn"],
  pending_verification: ["Unverified", "warn"],
  error: ["Error", "danger"],
  revoked: ["Disconnected", ""],
  ok: ["Healthy", "success"],
  expired: ["Token expired", "warn"],
  unverified: ["Unverified", "warn"],
};

function statusBadge(status) {
  const [label, variant] = STATUS[status] || [status || "Unknown", ""];
  return badge(label, variant, { dot: status === "connected" });
}

function linkRow(link, reload, statusSlot) {
  const healthButton = el("button", { class: "btn btn--sm btn--ghost", type: "button" }, icon("activity"), "Check");
  healthButton.addEventListener("click", async () => {
    healthButton.disabled = true;
    try {
      const result = await api.brokerHealth(link.id);
      statusSlot.replaceChildren(notice(el("span", {}, `${link.broker_name}: ${result.detail}`), "info"));
      await reload();
    } catch (err) {
      statusSlot.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Health check failed."), "warn"));
    } finally {
      healthButton.disabled = false;
    }
  });

  const unlinkButton = el("button", { class: "btn btn--sm btn--danger", type: "button" }, "Disconnect");
  unlinkButton.addEventListener("click", async () => {
    if (!confirm(`Disconnect ${link.broker_name}? Stored credentials are deleted immediately.`)) return;
    unlinkButton.disabled = true;
    try {
      await api.brokerUnlink(link.id);
      statusSlot.replaceChildren(notice(el("span", {}, `${link.broker_name} disconnected and credentials cleared.`), "info"));
      await reload();
    } catch (err) {
      statusSlot.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Disconnect failed."), "warn"));
    } finally {
      unlinkButton.disabled = false;
    }
  });

  return el("div", { class: "card", style: { padding: "16px", border: "1px solid var(--line-soft)" } },
    el("div", { class: "row-between" },
      el("div", {},
        el("div", { class: "row", style: { gap: "8px" } },
          el("span", { class: "strong" }, link.broker_name || `Broker #${link.broker_id}`),
          statusBadge(link.status),
        ),
        el("div", { class: "xs muted", style: { marginTop: "4px" } },
          "Account ", el("span", { class: "mono" }, link.account_ref || EM_DASH),
          " · consent ", link.consent_at ? dateTime(link.consent_at) : EM_DASH,
        ),
      ),
      el("div", { class: "row", style: { gap: "6px" } }, healthButton, unlinkButton),
    ),
    link.last_health_status ? el("div", { class: "xs muted", style: { marginTop: "8px" } },
      "Last health check: ", link.last_health_at ? dateTime(link.last_health_at) : EM_DASH,
      " — ", link.last_health_status,
    ) : null,
    link.last_error ? el("div", { class: "xs neg", style: { marginTop: "6px" } }, link.last_error) : null,
  );
}

function brokerCard(broker, reload, statusSlot) {
  const capabilities = (broker.capabilities || []).map((c) => el("span", { class: "chip" }, c));
  const actions = el("div", { class: "row", style: { gap: "6px", flexWrap: "wrap" } });

  if (broker.linkable) {
    if (broker.auth_type === "oauth") {
      const btn = el("button", { class: "btn btn--sm btn--primary", type: "button" }, icon("external"), "Connect");
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const result = await api.brokerStartLink(broker.id);
          window.location.assign(result.authorization_url);
        } catch (err) {
          statusSlot.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Could not start linking."), "warn"));
          btn.disabled = false;
        }
      });
      actions.append(btn);
    } else {
      const keyInput = el("input", { class: "input", type: "password", placeholder: "API key", autocomplete: "off" });
      const secretInput = el("input", { class: "input", type: "password", placeholder: "API secret", autocomplete: "off" });
      const btn = el("button", { class: "btn btn--sm btn--primary", type: "button" }, "Store credentials");
      btn.addEventListener("click", async () => {
        if (!keyInput.value.trim() || !secretInput.value.trim()) {
          statusSlot.replaceChildren(notice(el("span", {}, "Both the API key and secret are required."), "warn"));
          return;
        }
        btn.disabled = true;
        try {
          await api.brokerLinkApiKey(broker.id, keyInput.value.trim(), secretInput.value.trim());
          keyInput.value = "";
          secretInput.value = "";
          statusSlot.replaceChildren(notice(el("span", {}, "Credentials stored encrypted. The link is marked unverified until a broker verification client confirms it — it is not shown as connected."), "info"));
          await reload();
        } catch (err) {
          statusSlot.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Storing credentials failed."), "warn"));
        } finally {
          btn.disabled = false;
        }
      });
      actions.append(
        el("div", { class: "stack", style: { gap: "6px", width: "100%", maxWidth: "320px" } },
          el("div", { class: "xs muted" }, "Credentials are encrypted with the server key and never returned to this page."),
          keyInput, secretInput, btn,
        ),
      );
    }
  }

  return card({
    title: broker.name,
    actions: [
      badge(broker.enabled ? "Enabled" : "Disabled", broker.enabled ? "success" : "warn"),
      badge(broker.auth_type === "oauth" ? "OAuth" : "API key", "info"),
    ],
    body: el("div", { class: "stack", style: { gap: "10px" } },
      el("p", { class: "small muted" }, broker.description || ""),
      el("div", { class: "row", style: { gap: "6px", flexWrap: "wrap" } },
        ...(broker.markets || []).map((m) => badge(m, "")),
        ...capabilities,
      ),
      broker.website ? el("a", { class: "small", href: broker.website, target: "_blank", rel: "noopener noreferrer" }, "Broker API documentation", icon("arrowUpRight", 12)) : null,
      broker.linkable
        ? notice(el("span", {}, el("b", {}, "Consent required. "), "Connecting stores an encrypted token tied to your account. You can disconnect at any time; credentials are deleted, not archived."), "info")
        : notice(el("span", {}, el("b", {}, "Linking blocked: "), broker.blocked_reason || "Integration not configured."), "warn"),
      actions,
    ),
  });
}

export function BrokerLinkingPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const status = el("div");
  const statsRow = el("div", { class: "stat-grid" });

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const [catalogRes, linksRes] = await Promise.all([
      loadPage(() => api.brokerCatalog(), () => null),
      loadPage(() => api.brokerLinks(), () => null),
    ]);
    if (catalogRes.source === "auth" || linksRes.source === "auth") { body.replaceChildren(authState()); return; }
    if (catalogRes.source === "error") { body.replaceChildren(errorState(catalogRes.error, { retry: load })); return; }

    const brokers = catalogRes.data?.brokers || [];
    const links = linksRes.data?.links || [];
    const active = links.filter((l) => l.status === "connected").length;
    const pending = links.filter((l) => l.status !== "connected" && l.status !== "revoked").length;
    const linkable = brokers.filter((b) => b.linkable).length;

    statsRow.replaceChildren(
      stat({ label: "Catalogue", value: String(brokers.length), meta: `${linkable} linkable`, source: catalogRes.source, accent: true }),
      stat({ label: "Connected", value: String(active), meta: "real token exchange only", source: linksRes.source }),
      stat({ label: "Pending", value: String(pending), meta: "awaiting verification", source: linksRes.source }),
      stat({ label: "OAuth client", value: catalogRes.data?.providers?.oauth_client_configured ? "Configured" : "Missing", meta: "deployment environment" }),
    );

    const linkedBrokerIds = new Set(links.filter((l) => l.status !== "revoked").map((l) => l.broker_id));

    body.replaceChildren(
      status,
      links.length
        ? card({
            title: "Your linked accounts",
            subtitle: "Tokens stay server-side; this page never receives them.",
            body: el("div", { class: "stack", style: { gap: "10px" } },
              ...links.map((l) => linkRow(l, load, status)),
            ),
          })
        : emptyState({ title: "No broker accounts linked", text: "Linking opens only when a broker integration is configured for this deployment.", iconName: "key" }),
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Broker directory",
            subtitle: "Capabilities are what the broker's API documents; they are not enabled here until linked.",
            body: el("div", { class: "stack", style: { gap: "12px" } },
              ...brokers
                .filter((b) => !linkedBrokerIds.has(b.id))
                .map((b) => brokerCard(b, load, status)),
            ),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "How linking works",
            body: el("div", { class: "stack", style: { gap: "10px" } },
              el("p", { class: "small muted" }, "1. You start a link. The server creates a single-use, user-bound state token and a PKCE verifier."),
              el("p", { class: "small muted" }, "2. The broker redirects back with a code. The state is checked, expired states are rejected, and a used state cannot be replayed."),
              el("p", { class: "small muted" }, "3. The code is exchanged server-side. Tokens are encrypted at rest with a key derived from the deployment secret."),
              el("p", { class: "small muted" }, "4. Consent (version and timestamp) is recorded. Disconnecting wipes the ciphertext and writes an audit event."),
              notice(el("span", {}, el("b", {}, "No order placement. "), "This platform is research and paper trading. Even with a linked broker it does not send orders."), "info"),
            ),
          }),
        ),
      ),
    );
  }

  const query = new URLSearchParams(location.search).get("link");
  if (query) {
    const map = {
      connected: ["Broker linked. Credentials are stored encrypted.", "info"],
      denied: ["The broker reported the authorization was cancelled.", "warn"],
      invalid_state: ["The link request was invalid or already used. Start again.", "warn"],
      expired: ["The link request expired before it completed. Start again.", "warn"],
      failed: ["Linking did not complete. No credentials were stored.", "warn"],
    };
    const [text, variant] = map[query] || ["Link status unknown.", "warn"];
    const reason = new URLSearchParams(location.search).get("reason");
    status.replaceChildren(notice(el("span", {}, text, reason ? ` (${reason})` : ""), variant));
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Broker linking",
      description: "Link a broker account to attribute verified trading activity. No order placement, no custody.",
      actions: [badge("Encrypted credentials", "success")],
    }),
    statsRow,
    body,
  );
}
