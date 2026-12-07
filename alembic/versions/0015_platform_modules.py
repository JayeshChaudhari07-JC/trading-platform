"""Broker linking, cashback, wallet ledger, referrals, partners, withdrawals,
notifications, audit log and reconciliation.

Revision ID: 0015_platform_modules
Revises: 0014_user_preferences
Create Date: 2026-12-07

All money columns are integer paise. Ledgers are append-only by convention and
enforced by service code (no UPDATE/DELETE paths). No existing table is
modified, so this migration is additive and safe to run on a populated TEST
database.
"""
from alembic import op
import sqlalchemy as sa

revision = "0015_platform_modules"
down_revision = "0014_user_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brokers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category", sa.String(40), nullable=False, server_default="discount"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("website", sa.String(300), nullable=True),
        sa.Column("auth_type", sa.String(20), nullable=False, server_default="oauth"),
        sa.Column("oauth_authorize_url", sa.String(500), nullable=True),
        sa.Column("oauth_token_url", sa.String(500), nullable=True),
        sa.Column("api_base_url", sa.String(500), nullable=True),
        sa.Column("markets", sa.JSON(), nullable=True),
        sa.Column("capabilities", sa.JSON(), nullable=True),
        sa.Column("oauth_configured", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("api_key_configured", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("maintenance", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_brokers_code"),
    )
    op.create_index("ix_brokers_code", "brokers", ["code"])

    op.create_table(
        "broker_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("broker_id", sa.Integer(), sa.ForeignKey("brokers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("external_account_ref", sa.String(120), nullable=True),
        sa.Column("access_token_enc", sa.Text(), nullable=True),
        sa.Column("refresh_token_enc", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(), nullable=True),
        sa.Column("scopes", sa.String(500), nullable=True),
        sa.Column("consent_version", sa.String(20), nullable=True),
        sa.Column("consent_at", sa.DateTime(), nullable=True),
        sa.Column("last_health_at", sa.DateTime(), nullable=True),
        sa.Column("last_health_status", sa.String(30), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "broker_id", name="uq_broker_account_user_broker"),
    )
    op.create_index("ix_broker_accounts_user_id", "broker_accounts", ["user_id"])
    op.create_index("ix_broker_accounts_broker_id", "broker_accounts", ["broker_id"])

    op.create_table(
        "broker_link_states",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("state", sa.String(128), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("broker_id", sa.Integer(), sa.ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_verifier", sa.String(200), nullable=True),
        sa.Column("redirect_uri", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("state", name="uq_broker_link_states_state"),
    )
    op.create_index("ix_broker_link_states_state", "broker_link_states", ["state"])
    op.create_index("ix_broker_link_states_user_id", "broker_link_states", ["user_id"])
    op.create_index("ix_broker_link_states_broker_id", "broker_link_states", ["broker_id"])

    op.create_table(
        "broker_trades",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("broker_account_id", sa.Integer(), sa.ForeignKey("broker_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_trade_id", sa.String(120), nullable=False),
        sa.Column("symbol", sa.String(40), nullable=False),
        sa.Column("side", sa.String(10), nullable=False, server_default="BUY"),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price", sa.Float(), nullable=False, server_default="0"),
        sa.Column("brokerage_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("executed_at", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(40), nullable=False, server_default="broker_api"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("broker_account_id", "external_trade_id", name="uq_broker_trade_external"),
        sa.CheckConstraint("brokerage_paise >= 0", name="ck_broker_trade_brokerage_non_negative"),
    )
    op.create_index("ix_broker_trades_broker_account_id", "broker_trades", ["broker_account_id"])
    op.create_index("ix_broker_trades_user_id", "broker_trades", ["user_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_email", sa.String(254), nullable=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("entity_type", sa.String(60), nullable=False),
        sa.Column("entity_id", sa.String(80), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_entity_type", "audit_logs", ["entity_type"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])

    op.create_table(
        "module_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("key", name="uq_module_configs_key"),
    )
    op.create_index("ix_module_configs_key", "module_configs", ["key"])

    op.create_table(
        "wallet_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="posted"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("reference_type", sa.String(40), nullable=True),
        sa.Column("reference_id", sa.String(80), nullable=True),
        sa.Column("memo", sa.String(300), nullable=True),
        sa.Column("reversal_of_id", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_wallet_transactions_idempotency_key"),
    )
    op.create_index("ix_wallet_transactions_user_id", "wallet_transactions", ["user_id"])
    op.create_index("ix_wallet_transactions_kind", "wallet_transactions", ["kind"])
    op.create_index("ix_wallet_transactions_idempotency_key", "wallet_transactions", ["idempotency_key"])
    op.create_index("ix_wallet_transactions_created_at", "wallet_transactions", ["created_at"])

    op.create_table(
        "wallet_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("transaction_id", sa.Integer(), sa.ForeignKey("wallet_transactions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account", sa.String(40), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="ck_wallet_entry_positive"),
    )
    op.create_index("ix_wallet_entries_transaction_id", "wallet_entries", ["transaction_id"])
    op.create_index("ix_wallet_entries_user_id", "wallet_entries", ["user_id"])
    op.create_index("ix_wallet_entries_account", "wallet_entries", ["account"])

    op.create_table(
        "cashback_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("broker_account_id", sa.Integer(), sa.ForeignKey("broker_accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("broker_trade_id", sa.Integer(), sa.ForeignKey("broker_trades.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_ref", sa.String(160), nullable=False),
        sa.Column("symbol", sa.String(40), nullable=True),
        sa.Column("gross_brokerage_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rate_bps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("amount_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("wallet_transaction_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_ref", name="uq_cashback_entries_source_ref"),
        sa.CheckConstraint("amount_paise >= 0", name="ck_cashback_amount_non_negative"),
        sa.CheckConstraint("rate_bps >= 0", name="ck_cashback_rate_non_negative"),
    )
    op.create_index("ix_cashback_entries_user_id", "cashback_entries", ["user_id"])
    op.create_index("ix_cashback_entries_broker_account_id", "cashback_entries", ["broker_account_id"])
    op.create_index("ix_cashback_entries_source_ref", "cashback_entries", ["source_ref"])
    op.create_index("ix_cashback_entries_status", "cashback_entries", ["status"])

    op.create_table(
        "referral_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_referral_codes_user_id"),
        sa.UniqueConstraint("code", name="uq_referral_codes_code"),
    )
    op.create_index("ix_referral_codes_user_id", "referral_codes", ["user_id"])
    op.create_index("ix_referral_codes_code", "referral_codes", ["code"])

    op.create_table(
        "referrals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("referrer_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("referred_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reward_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("qualified_at", sa.DateTime(), nullable=True),
        sa.Column("rewarded_at", sa.DateTime(), nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("referred_user_id", name="uq_referrals_referred_user_id"),
    )
    op.create_index("ix_referrals_referrer_user_id", "referrals", ["referrer_user_id"])
    op.create_index("ix_referrals_referred_user_id", "referrals", ["referred_user_id"])
    op.create_index("ix_referrals_status", "referrals", ["status"])

    op.create_table(
        "partners",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("commission_rate_bps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_partners_user_id"),
    )
    op.create_index("ix_partners_user_id", "partners", ["user_id"])
    op.create_index("ix_partners_status", "partners", ["status"])

    op.create_table(
        "partner_commissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("partner_id", sa.Integer(), sa.ForeignKey("partners.id", ondelete="CASCADE"), nullable=False),
        sa.Column("referral_id", sa.Integer(), sa.ForeignKey("referrals.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_ref", sa.String(160), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_ref", name="uq_partner_commissions_source_ref"),
    )
    op.create_index("ix_partner_commissions_partner_id", "partner_commissions", ["partner_id"])
    op.create_index("ix_partner_commissions_source_ref", "partner_commissions", ["source_ref"])
    op.create_index("ix_partner_commissions_status", "partner_commissions", ["status"])

    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("holder_name", sa.String(120), nullable=False),
        sa.Column("account_last4", sa.String(4), nullable=False),
        sa.Column("ifsc", sa.String(11), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="unverified"),
        sa.Column("verified_by", sa.Integer(), nullable=True),
        sa.Column("verified_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_bank_accounts_user_id", "bank_accounts", ["user_id"])

    op.create_table(
        "withdrawal_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bank_account_id", sa.Integer(), sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("fee_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_paise", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("requested_at", sa.DateTime(), nullable=False),
        sa.Column("decided_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decision_note", sa.String(300), nullable=True),
        sa.Column("provider_ref", sa.String(120), nullable=True),
        sa.Column("payout_status", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_withdrawal_requests_idempotency_key"),
        sa.CheckConstraint("amount_paise > 0", name="ck_withdrawal_amount_positive"),
        sa.CheckConstraint("fee_paise >= 0", name="ck_withdrawal_fee_non_negative"),
    )
    op.create_index("ix_withdrawal_requests_user_id", "withdrawal_requests", ["user_id"])
    op.create_index("ix_withdrawal_requests_status", "withdrawal_requests", ["status"])
    op.create_index("ix_withdrawal_requests_idempotency_key", "withdrawal_requests", ["idempotency_key"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False, server_default="alert"),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("body", sa.String(500), nullable=True),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.Column("dedupe_key", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "dedupe_key", name="uq_notification_dedupe"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])

    op.create_table(
        "reconciliation_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("statement_ref", sa.String(120), nullable=True),
        sa.Column("period_start", sa.DateTime(), nullable=False),
        sa.Column("period_end", sa.DateTime(), nullable=False),
        sa.Column("opening_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("closing_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
    )

    op.create_table(
        "reconciliation_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("reconciliation_batches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_ref", sa.String(120), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("internal_ref", sa.String(120), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_reconciliation_items_batch_id", "reconciliation_items", ["batch_id"])


def downgrade() -> None:
    op.drop_table("reconciliation_items")
    op.drop_table("reconciliation_batches")
    op.drop_table("notifications")
    op.drop_table("withdrawal_requests")
    op.drop_table("bank_accounts")
    op.drop_table("partner_commissions")
    op.drop_table("partners")
    op.drop_table("referrals")
    op.drop_table("referral_codes")
    op.drop_table("cashback_entries")
    op.drop_table("wallet_entries")
    op.drop_table("wallet_transactions")
    op.drop_table("module_configs")
    op.drop_table("audit_logs")
    op.drop_table("broker_trades")
    op.drop_table("broker_link_states")
    op.drop_table("broker_accounts")
    op.drop_table("brokers")
