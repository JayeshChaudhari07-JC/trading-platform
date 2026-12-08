"""Platform module models (migration 0015).

Design rules that the rest of the code depends on:

* **Money is integer paise.** Every amount column ends in ``_paise`` and is an
  ``Integer``. Floats are never used for financial values.
* **Ledgers are append-only.** Wallet entries have no update path; corrections
  are new, opposite transactions that reference the original.
* **Virtual paper capital is separate.** Nothing in this module reads or writes
  ``portfolio`` / ``positions``. A wallet balance can never leave these tables.
* **Secrets are encrypted at rest.** Broker credentials hold Fernet ciphertext
  (see ``app.services.crypto``), never plaintext.
* **External facts are referenced, not invented.** ``broker_trades`` rows carry
  an ``external_trade_id`` unique per broker account; ``reconciliation_items``
  carry the provider's statement reference.
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


# --------------------------------------------------------------------------- #
# Broker catalogue, links, consent and external trade attribution
# --------------------------------------------------------------------------- #
class Broker(Base):
    """A broker in the integration registry.

    Catalogue metadata only. Credentials for the *platform's* OAuth/API client
    live in the deployment environment (never in this table); per-user tokens
    live encrypted in ``broker_accounts``.
    """

    __tablename__ = "brokers"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="discount", nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(String(300), nullable=True)
    auth_type: Mapped[str] = mapped_column(String(20), default="oauth", nullable=False)  # oauth | api_key
    oauth_authorize_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    oauth_token_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    api_base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    markets: Mapped[list | None] = mapped_column(JSON, nullable=True)
    capabilities: Mapped[list | None] = mapped_column(JSON, nullable=True)
    oauth_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    api_key_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    webhook_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # HMAC secret for signed trade webhooks (Fernet ciphertext, platform-wide
    # per broker). Never serialized.
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    maintenance: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class BrokerAccount(Base):
    """A user's link to a broker, with an immutable consent record.

    ``access_token_enc`` / ``refresh_token_enc`` are Fernet ciphertext. They are
    never serialized by the API layer and never sent to the browser.
    """

    __tablename__ = "broker_accounts"
    __table_args__ = (UniqueConstraint("user_id", "broker_id", name="uq_broker_account_user_broker"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    broker_id: Mapped[int] = mapped_column(
        ForeignKey("brokers.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    # pending | connected | error | revoked
    external_account_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    scopes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    consent_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_health_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_health_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_sync_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Token refresh bookkeeping. ``token_expires_at`` is the credential expiry.
    last_refresh_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refresh_locked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refresh_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class BrokerLinkState(Base):
    """One-time OAuth/PKCE state. Short lived, single use, CSRF-bearing."""

    __tablename__ = "broker_link_states"

    id: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    broker_id: Mapped[int] = mapped_column(
        ForeignKey("brokers.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code_verifier: Mapped[str | None] = mapped_column(String(200), nullable=True)
    redirect_uri: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BrokerTrade(Base):
    """An external trade fact used for cashback attribution.

    Only a broker sync (or a verified statement import) may write here. There is
    deliberately no endpoint that lets a browser invent a trade.
    """

    __tablename__ = "broker_trades"
    __table_args__ = (
        UniqueConstraint("broker_account_id", "external_trade_id", name="uq_broker_trade_external"),
        CheckConstraint("brokerage_paise >= 0", name="ck_broker_trade_brokerage_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    broker_account_id: Mapped[int] = mapped_column(
        ForeignKey("broker_accounts.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_trade_id: Mapped[str] = mapped_column(String(120), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    side: Mapped[str] = mapped_column(String(10), default="BUY", nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    price: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    brokerage_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    source: Mapped[str] = mapped_column(String(40), default="broker_api", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# Immutable audit + module configuration
# --------------------------------------------------------------------------- #
class AuditLog(Base):
    """Append-only administrative/financial action log.

    ``actor_user_id`` is intentionally not a foreign key: audit history must
    survive account deletion, so the id and email are stored as snapshots.
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    action: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True, nullable=False)


class ModuleConfig(Base):
    """Operator-configured rules (rates, limits, enable flags), as JSON."""

    __tablename__ = "module_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True, index=True, nullable=False)
    value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


# --------------------------------------------------------------------------- #
# Wallet: double-entry, integer paise
# --------------------------------------------------------------------------- #
class WalletTransaction(Base):
    """One balanced, idempotent journal entry."""

    __tablename__ = "wallet_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    # cashback_credit | referral_reward | partner_commission |
    # withdrawal_hold | withdrawal_settle | withdrawal_reversal | adjustment
    status: Mapped[str] = mapped_column(String(20), default="posted", nullable=False)  # posted | reversed
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reference_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    memo: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reversal_of_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True, nullable=False)


class WalletEntry(Base):
    """A debit or credit line. Entries are never updated or deleted by the app."""

    __tablename__ = "wallet_entries"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_wallet_entry_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("wallet_transactions.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    account: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    # user_wallet | cashback_expense | referral_expense | partner_expense |
    # withdrawals_payable | clearing
    direction: Mapped[str] = mapped_column(String(10), nullable=False)  # debit | credit
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# Cashback
# --------------------------------------------------------------------------- #
class CashbackEntry(Base):
    __tablename__ = "cashback_entries"
    __table_args__ = (
        CheckConstraint("amount_paise >= 0", name="ck_cashback_amount_non_negative"),
        CheckConstraint("rate_bps >= 0", name="ck_cashback_rate_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    broker_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("broker_accounts.id", ondelete="SET NULL"), index=True, nullable=True
    )
    broker_trade_id: Mapped[int | None] = mapped_column(
        ForeignKey("broker_trades.id", ondelete="SET NULL"), nullable=True
    )
    source_ref: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    gross_brokerage_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rate_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True, nullable=False)
    # pending | approved | rejected | paid | reversed
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    wallet_transaction_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


# --------------------------------------------------------------------------- #
# Referrals and partners
# --------------------------------------------------------------------------- #
class ReferralCode(Base):
    __tablename__ = "referral_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Referral(Base):
    """Attribution is unique per referred account and never reassigned."""

    __tablename__ = "referrals"

    id: Mapped[int] = mapped_column(primary_key=True)
    referrer_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    referred_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True, nullable=False)
    # pending | qualified | rewarded | rejected | reversed
    reward_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    qualified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rewarded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class Partner(Base):
    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True, nullable=False)
    # pending | active | suspended
    commission_rate_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class PartnerCommission(Base):
    __tablename__ = "partner_commissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("partners.id", ondelete="CASCADE"), index=True, nullable=False
    )
    referral_id: Mapped[int | None] = mapped_column(
        ForeignKey("referrals.id", ondelete="SET NULL"), nullable=True
    )
    source_ref: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True, nullable=False)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


# --------------------------------------------------------------------------- #
# Bank accounts and withdrawals
# --------------------------------------------------------------------------- #
class BankAccount(Base):
    """A beneficiary account. Full account numbers are never stored here."""

    __tablename__ = "bank_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    holder_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_last4: Mapped[str] = mapped_column(String(4), nullable=False)
    ifsc: Mapped[str] = mapped_column(String(11), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="unverified", nullable=False)
    # unverified | verified | rejected
    verified_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class WithdrawalRequest(Base):
    __tablename__ = "withdrawal_requests"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_withdrawal_amount_positive"),
        CheckConstraint("fee_paise >= 0", name="ck_withdrawal_fee_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    bank_account_id: Mapped[int] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    fee_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    net_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True, nullable=False)
    # pending | approved | rejected | processing | paid | failed | cancelled
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    decided_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    provider_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    payout_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


# --------------------------------------------------------------------------- #
# In-app notifications
# --------------------------------------------------------------------------- #
class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="uq_notification_dedupe"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(30), default="alert", nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str | None] = mapped_column(String(500), nullable=True)
    alert_id: Mapped[int | None] = mapped_column(
        ForeignKey("alerts.id", ondelete="SET NULL"), nullable=True
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    # pending | delivered | failed | disabled (disabled = channel off/unconfigured)
    email_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    push_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    email_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    push_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dispatch_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True, nullable=False)


# --------------------------------------------------------------------------- #
# Reconciliation
# --------------------------------------------------------------------------- #
class ReconciliationBatch(Base):
    __tablename__ = "reconciliation_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # broker | payment
    statement_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    period_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    opening_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    closing_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    # draft | matched | exceptions | closed
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)


class ReconciliationItem(Base):
    __tablename__ = "reconciliation_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_batches.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    internal_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # matched | unmatched | duplicate | exception
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# Broker trade webhooks (verified ingestion)
# --------------------------------------------------------------------------- #
class BrokerWebhookEvent(Base):
    """One signed provider event, stored for replay protection and traceability."""

    __tablename__ = "broker_webhook_events"
    __table_args__ = (
        UniqueConstraint("broker_id", "event_id", name="uq_broker_webhook_event"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    broker_id: Mapped[int] = mapped_column(
        ForeignKey("brokers.id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    account_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="processed", nullable=False)
    accepted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True, nullable=False)


# --------------------------------------------------------------------------- #
# Payout attempts (withdrawal failure / retry state machine)
# --------------------------------------------------------------------------- #
class PayoutAttempt(Base):
    __tablename__ = "payout_attempts"
    __table_args__ = (
        UniqueConstraint("withdrawal_id", "attempt_no", name="uq_payout_attempt_no"),
        UniqueConstraint("idempotency_key", name="uq_payout_attempt_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    withdrawal_id: Mapped[int] = mapped_column(
        ForeignKey("withdrawal_requests.id", ondelete="CASCADE"), index=True, nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    # pending | sent | failed | confirmed
    provider_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    requested_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# --------------------------------------------------------------------------- #
# Disputes (referrals, commissions, withdrawals)
# --------------------------------------------------------------------------- #
class Dispute(Base):
    __tablename__ = "disputes"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "subject_type", "subject_id", name="uq_dispute_subject"
        ),
        CheckConstraint(
            "kind IN ('referral','commission','withdrawal')", name="ck_dispute_kind"
        ),
        CheckConstraint(
            "status IN ('open','under_review','resolved','rejected')", name="ck_dispute_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(40), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    evidence_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True, nullable=False)
    resolution_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    resolved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


# --------------------------------------------------------------------------- #
# Notification preferences
# --------------------------------------------------------------------------- #
class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    in_app: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    push: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    alert_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    cashback_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    referral_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    withdrawal_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    dispute_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


# --------------------------------------------------------------------------- #
# Audit archives (retention)
# --------------------------------------------------------------------------- #
class AuditArchive(Base):
    __tablename__ = "audit_archives"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    period_end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="archived", nullable=False)
    # archived | verified | deleted
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True, nullable=False)
