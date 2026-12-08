"""Completion features: exports support, webhook sync, payout retry, disputes,
notification preferences and audit retention.

Additive only. Existing rows keep working because every new column has a
server default or is nullable, and no historical table is rebuilt or dropped.

Revision ID: 0016_completion_features
Revises: 0015_platform_modules
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0016_completion_features"
down_revision: Union[str, None] = "0015_platform_modules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- existing tables: additive columns ---------------------------------
    op.add_column(
        "brokers",
        sa.Column("webhook_configured", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("brokers", sa.Column("webhook_secret_enc", sa.Text(), nullable=True))


    op.add_column("broker_accounts", sa.Column("last_sync_at", sa.DateTime(), nullable=True))
    op.add_column("broker_accounts", sa.Column("last_sync_status", sa.String(30), nullable=True))
    op.add_column("broker_accounts", sa.Column("last_sync_error", sa.String(300), nullable=True))
    op.add_column("broker_accounts", sa.Column("last_refresh_at", sa.DateTime(), nullable=True))
    op.add_column("broker_accounts", sa.Column("refresh_locked_at", sa.DateTime(), nullable=True))
    op.add_column(
        "broker_accounts",
        sa.Column("refresh_attempts", sa.Integer(), nullable=False, server_default="0"),
    )

    op.add_column(
        "withdrawal_requests",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("withdrawal_requests", sa.Column("next_retry_at", sa.DateTime(), nullable=True))
    op.add_column("withdrawal_requests", sa.Column("last_error", sa.String(300), nullable=True))
    op.add_column("withdrawal_requests", sa.Column("failed_at", sa.DateTime(), nullable=True))

    op.add_column(
        "notifications",
        sa.Column("email_status", sa.String(20), nullable=False, server_default="pending"),
    )
    op.add_column(
        "notifications",
        sa.Column("push_status", sa.String(20), nullable=False, server_default="pending"),
    )
    op.add_column("notifications", sa.Column("email_error", sa.String(200), nullable=True))
    op.add_column("notifications", sa.Column("push_error", sa.String(200), nullable=True))
    op.add_column(
        "notifications",
        sa.Column("dispatch_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("notifications", sa.Column("delivered_at", sa.DateTime(), nullable=True))

    # --- new tables --------------------------------------------------------
    op.create_table(
        "broker_webhook_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("broker_id", sa.Integer(), sa.ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.String(120), nullable=False),
        sa.Column("account_ref", sa.String(120), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="processed"),
        sa.Column("accepted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("broker_id", "event_id", name="uq_broker_webhook_event"),
    )
    op.create_index("ix_broker_webhook_events_broker_id", "broker_webhook_events", ["broker_id"])
    op.create_index("ix_broker_webhook_events_received_at", "broker_webhook_events", ["received_at"])

    op.create_table(
        "payout_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "withdrawal_id",
            sa.Integer(),
            sa.ForeignKey("withdrawal_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("provider_ref", sa.String(120), nullable=True),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("requested_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("withdrawal_id", "attempt_no", name="uq_payout_attempt_no"),
        sa.UniqueConstraint("idempotency_key", name="uq_payout_attempt_key"),
    )
    op.create_index("ix_payout_attempts_withdrawal_id", "payout_attempts", ["withdrawal_id"])

    op.create_table(
        "disputes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("subject_type", sa.String(40), nullable=False),
        sa.Column("subject_id", sa.String(80), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("evidence_ref", sa.String(300), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("resolution_note", sa.String(1000), nullable=True),
        sa.Column("resolved_by", sa.Integer(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("kind IN ('referral','commission','withdrawal')", name="ck_dispute_kind"),
        sa.CheckConstraint(
            "status IN ('open','under_review','resolved','rejected')", name="ck_dispute_status"
        ),
        sa.UniqueConstraint("user_id", "subject_type", "subject_id", name="uq_dispute_subject"),
    )
    op.create_index("ix_disputes_user_id", "disputes", ["user_id"])
    op.create_index("ix_disputes_status", "disputes", ["status"])
    op.create_index("ix_disputes_created_at", "disputes", ["created_at"])

    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("in_app", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("email", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("push", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("alert_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cashback_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("referral_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("withdrawal_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("dispute_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_notification_preferences_user_id", "notification_preferences", ["user_id"], unique=True)

    op.create_table(
        "audit_archives",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("period_start", sa.DateTime(), nullable=True),
        sa.Column("period_end", sa.DateTime(), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_ref", sa.String(300), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="archived"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_archives_created_at", "audit_archives", ["created_at"])


def downgrade() -> None:
    op.drop_table("audit_archives")
    op.drop_table("notification_preferences")
    op.drop_table("disputes")
    op.drop_table("payout_attempts")
    op.drop_table("broker_webhook_events")

    with op.batch_alter_table("notifications") as batch:
        batch.drop_column("delivered_at")
        batch.drop_column("dispatch_attempts")
        batch.drop_column("push_error")
        batch.drop_column("email_error")
        batch.drop_column("push_status")
        batch.drop_column("email_status")

    with op.batch_alter_table("withdrawal_requests") as batch:
        batch.drop_column("failed_at")
        batch.drop_column("last_error")
        batch.drop_column("next_retry_at")
        batch.drop_column("attempt_count")

    with op.batch_alter_table("broker_accounts") as batch:
        batch.drop_column("refresh_attempts")
        batch.drop_column("refresh_locked_at")
        batch.drop_column("last_refresh_at")
        batch.drop_column("last_sync_error")
        batch.drop_column("last_sync_status")
        batch.drop_column("last_sync_at")

    with op.batch_alter_table("brokers") as batch:
        batch.drop_column("webhook_secret_enc")
        batch.drop_column("webhook_configured")
