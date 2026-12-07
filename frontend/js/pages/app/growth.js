/* Referral management and the partner dashboard. */
import { el, icon } from "../../lib/dom.js";
import { card, badge, notice, table, emptyState, pageHead, authState, errorState, stat } from "../../ui.js";
import { pageLoader } from "../../lib/data.js";
import { api, ApiError } from "../../lib/api.js";
import { inrPaise, dateTime, EM_DASH } from "../../lib/format.js";

const REFERRAL_STATUS = {
  pending: ["Awaiting first trade", "warn"],
  qualified: ["Qualified", "info"],
  rewarded: ["Rewarded", "success"],
  rejected: ["Rejected", "danger"],
  reversed: ["Reversed", "danger"],
};

const PARTNER_STATUS = {
  pending: ["Pending review", "warn"],
  active: ["Active", "success"],
  suspended: ["Suspended", "danger"],
  rejected: ["Rejected", "danger"],
};

function statusBadge(map, status) {
  const [label, variant] = map[status] || [status || "Unknown", ""];
  return badge(label, variant, { dot: status === "active" || status === "qualified" });
}

/* ==================== REFERRALS ==================== */
export function ReferralsPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });
  const status = el("div");

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.referrals(), () => null);
    if (res.source === "auth") { body.replaceChildren(authState()); return; }
    if (res.source === "error") { body.replaceChildren(errorState(res.error, { retry: load })); return; }

    const data = res.data || {};
    const referrals = data.referrals || [];
    const summary = data.summary || {};
    const by = summary.by_status || {};
    const config = data.config || {};
    const link = data.code ? `${location.origin}/register?ref=${encodeURIComponent(data.code)}` : "";

    const copyButton = el("button", { class: "btn btn--sm", type: "button" }, icon("file"), "Copy link");
    copyButton.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(link);
        status.replaceChildren(notice(el("span", {}, "Referral link copied."), "info"));
      } catch {
        status.replaceChildren(notice(el("span", {}, `Copy failed. The link is ${link}`), "warn"));
      }
    });

    statsRow.replaceChildren(
      stat({ label: "Total referrals", value: String(summary.total || 0), meta: "attributed accounts", source: res.source, accent: true }),
      stat({ label: "Qualified", value: String((by.qualified || 0) + (by.rewarded || 0)), meta: "verified first trade", source: res.source }),
      stat({ label: "Rewarded", value: String(by.rewarded || 0), meta: "wallet credited", source: res.source }),
      stat({ label: "Reward", value: inrPaise(config.reward_paise || 0), meta: config.enabled ? "per qualified referral" : "programme disabled" }),
    );

    body.replaceChildren(
      status,
      !config.enabled
        ? notice(el("span", {}, el("b", {}, "Referral rewards are disabled. "), "Codes still attribute accounts but no reward can be released."), "warn")
        : notice(el("span", {}, el("b", {}, "How rewards work. "), "A referral qualifies after the referred account closes its first paper trade. An administrator reviews and releases the reward to your wallet ledger — never as a bank payout."), "info"),
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Your referral code",
            subtitle: "One code per account. Attribution happens only at registration.",
            body: el("div", { class: "stack", style: { gap: "10px" } },
              el("div", { class: "mono", style: { fontSize: "26px", letterSpacing: "0.12em" } }, data.code || EM_DASH),
              el("input", { class: "input", readonly: true, value: link, "aria-label": "Referral link" }),
              el("div", { class: "row", style: { gap: "8px" } },
                copyButton,
                el("a", { class: "btn btn--sm", href: "/register", target: "_blank", rel: "noopener" }, "Open registration", icon("external")),
              ),
              el("div", { class: "xs dim" }, data.attribution_note || ""),
            ),
          }),
          card({
            title: "Abuse controls",
            body: el("ul", { class: "stack", style: { gap: "8px" } },
              ...[
                "A code cannot be applied to the account that owns it (no self-referral).",
                "Each referred account can be attributed exactly once; the database enforces it.",
                "Codes expire for new attributions 24 hours after signup.",
                "Rewards need a verified first trade, not just a registration.",
                "Rewards are released by an administrator and are reversible.",
              ].map((text) => el("li", { class: "row", style: { gap: "8px", alignItems: "flex-start" } },
                icon("check", 14), el("span", { class: "small muted" }, text))),
            ),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Referral history",
            subtitle: "Only accounts you referred are visible here.",
            source: res.source,
            flush: true,
            body: referrals.length
              ? table({
                  columns: [
                    { label: "Joined", render: (r) => el("span", { class: "small muted" }, dateTime(r.created_at)) },
                    { label: "Referred account", render: (r) => el("span", { class: "small" }, r.referred_email || `#${r.referred_user_id}`) },
                    { label: "Status", render: (r) => statusBadge(REFERRAL_STATUS, r.status) },
                    { label: "Reward", align: "right", render: (r) => el("span", { class: "mono" }, inrPaise(r.reward_paise)) },
                  ],
                  rows: referrals,
                })
              : emptyState({ title: "No referrals yet", text: "Share your link. New accounts that register with it appear here.", iconName: "users" }),
          }),
        ),
      ),
    );
  }

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Referrals",
      description: "Attribution, qualification and rewards with duplicate and self-referral protection.",
      actions: [badge("Attribution once per account", "success")],
    }),
    statsRow,
    body,
  );
}

/* ==================== PARTNER ==================== */
export function PartnerPage() {
  const loadPage = pageLoader();
  const body = el("div");
  const statsRow = el("div", { class: "stat-grid" });
  const status = el("div");
  const nameInput = el("input", { class: "input", placeholder: "Partner display name (optional)", maxlength: "120" });
  const applyButton = el("button", { class: "btn btn--sm btn--primary", type: "button" }, "Apply to the partner programme");

  async function load() {
    body.replaceChildren(el("div", { class: "card" }, el("div", { class: "skeleton skeleton--block" })));
    const res = await loadPage(() => api.partner(), () => null);
    if (res.source === "auth") { body.replaceChildren(authState()); return; }
    if (res.source === "error") { body.replaceChildren(errorState(res.error, { retry: load })); return; }

    const data = res.data || {};
    const partner = data.partner;
    const programme = data.programme || {};

    if (!partner) {
      statsRow.replaceChildren(
        stat({ label: "Programme", value: programme.enabled ? "Open" : "Disabled", meta: "operator configuration" }),
        stat({ label: "Commission", value: EM_DASH, meta: "set on approval" }),
        stat({ label: "Referrals", value: "0", meta: "not a partner yet" }),
        stat({ label: "Payouts", value: "Wallet ledger", meta: "no bank transfer" }),
      );
      body.replaceChildren(
        status,
        card({
          title: "Become a partner",
          subtitle: "Partners refer accounts and earn a share of referral rewards that are actually released.",
          body: el("div", { class: "stack", style: { gap: "10px" } },
            el("p", { class: "small muted" }, "Applying creates a pending profile. An administrator sets the commission rate in basis points when approving. You will only ever see your own referrals and commissions."),
            nameInput, applyButton,
          ),
        }),
        notice(el("span", {}, programme.enabled ? "Commission is calculated only on rewarded referrals, never on signups or estimates." : "The partner programme is disabled in module configuration; applications can be filed but not approved.", ), programme.enabled ? "info" : "warn"),
      );
      return;
    }

    const commissions = data.commissions || {};
    statsRow.replaceChildren(
      stat({ label: "Partner status", value: partner.status, meta: partner.display_name || partner.email || "", source: res.source, accent: true }),
      stat({ label: "Referrals", value: String(data.referrals?.total || 0), meta: `${data.referrals?.qualified || 0} qualified`, source: res.source }),
      stat({ label: "Pending commission", value: inrPaise(commissions.pending?.amount_paise || 0), meta: `${commissions.pending?.count || 0} entries`, source: res.source }),
      stat({ label: "Commission rate", value: `${(partner.commission_rate_bps / 100).toFixed(2)}%`, meta: "of released rewards" }),
    );

    body.replaceChildren(
      status,
      statusBadge(PARTNER_STATUS, partner.status),
      el("div", { class: "dash-grid" },
        el("div", { class: "dash-col" },
          card({
            title: "Commission ledger",
            subtitle: "Only your commission rows are returned by the API.",
            source: res.source,
            flush: true,
            body: (data.commissions_list || []).length
              ? table({
                  columns: [
                    { label: "Created", render: (c) => el("span", { class: "small muted" }, dateTime(c.created_at)) },
                    { label: "Source", render: (c) => el("span", { class: "mono xs" }, c.source_ref) },
                    { label: "Amount", align: "right", render: (c) => el("span", { class: "mono" }, inrPaise(c.amount_paise)) },
                    { label: "Status", render: (c) => badge(c.status, c.status === "approved" ? "success" : c.status === "pending" ? "warn" : c.status === "rejected" ? "danger" : "") },
                  ],
                  rows: data.commissions_list,
                })
              : emptyState({ title: "No commissions yet", text: "Commission accrues when one of your referrals is rewarded.", iconName: "briefcase" }),
          }),
        ),
        el("div", { class: "dash-col" },
          card({
            title: "Programme rules",
            body: el("div", { class: "stack", style: { gap: "8px" } },
              el("p", { class: "small muted" }, "Commission is a percentage of each referral reward that an administrator releases."),
              el("p", { class: "small muted" }, "Approved commission is credited to your platform wallet ledger; bank payouts belong to the withdrawals module, which is separate."),
              el("p", { class: "small muted" }, "Disputes: contact the operator. Every adjustment is written to the audit trail and is reversible."),
            ),
          }),
        ),
      ),
    );
  }

  applyButton.addEventListener("click", async () => {
    applyButton.disabled = true;
    try {
      await api.applyPartner(nameInput.value.trim());
      status.replaceChildren(notice(el("span", {}, "Application submitted. An administrator must approve it."), "info"));
      await load();
    } catch (err) {
      status.replaceChildren(notice(el("span", {}, err instanceof ApiError ? err.message : "Application failed."), "warn"));
    } finally {
      applyButton.disabled = false;
    }
  });

  void load();

  return el("div", { class: "stack", style: { gap: "var(--sp-4)" } },
    pageHead({
      title: "Partner dashboard",
      description: "Your referrals, commission ledger and programme status.",
      actions: [badge("Partner-scoped data", "success")],
    }),
    statsRow,
    body,
  );
}
