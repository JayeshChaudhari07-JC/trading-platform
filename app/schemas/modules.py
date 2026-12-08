"""Request models for the platform modules.

Amounts are integer paise. Nothing here accepts a balance, a role, a cashback
status or a payout confirmation from the browser.
"""
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class BrokerLinkStartRequest(BaseModel):
    broker_id: int


class BrokerApiKeyRequest(BaseModel):
    broker_id: int
    api_key: str = Field(min_length=4, max_length=200)
    api_secret: str = Field(min_length=4, max_length=300)


class BrokerAdminUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    enabled: Optional[bool] = None
    maintenance: Optional[bool] = None
    oauth_configured: Optional[bool] = None
    api_key_configured: Optional[bool] = None


class CashbackReviewRequest(BaseModel):
    decision: Literal["approve", "reject", "reverse"]
    note: Optional[str] = Field(default=None, max_length=300)


class WithdrawalCreateRequest(BaseModel):
    amount_paise: int = Field(gt=0)
    bank_account_id: int
    idempotency_key: str = Field(min_length=1, max_length=120)


class WithdrawalDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    note: Optional[str] = Field(default=None, max_length=300)


class WithdrawalPaidRequest(BaseModel):
    provider_ref: str = Field(min_length=1, max_length=120)


class BankAccountRequest(BaseModel):
    holder_name: str = Field(min_length=2, max_length=120)
    account_last4: str = Field(min_length=4, max_length=4)
    ifsc: str = Field(min_length=11, max_length=11)


class BankVerifyRequest(BaseModel):
    verified: bool = True
    note: Optional[str] = Field(default=None, max_length=300)


class ReferralDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "reverse"]
    note: Optional[str] = Field(default=None, max_length=300)


class PartnerApplyRequest(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=120)


class PartnerReviewRequest(BaseModel):
    decision: Literal["approve", "suspend", "reject"]
    commission_rate_bps: Optional[int] = Field(default=None, ge=0, le=10_000)


class CommissionDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "reverse"]
    note: Optional[str] = Field(default=None, max_length=300)


class ConfigUpdateRequest(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    value: dict[str, Any]


class ReconciliationRow(BaseModel):
    ref: str = Field(min_length=1, max_length=120)
    amount_paise: int
    note: Optional[str] = Field(default=None, max_length=300)


class ReconciliationRequest(BaseModel):
    source: Literal["broker", "payment"]
    statement_ref: Optional[str] = Field(default=None, max_length=120)
    period_start: datetime
    period_end: datetime
    opening_paise: int = 0
    closing_paise: int = 0
    rows: list[ReconciliationRow] = Field(min_length=1, max_length=2000)


class WebhookSecretRequest(BaseModel):
    secret: Optional[str] = Field(default=None, max_length=200)


class PayoutInitiateRequest(BaseModel):
    idempotency_key: Optional[str] = Field(default=None, max_length=160)


class PayoutFailRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    provider_ref: Optional[str] = Field(default=None, max_length=120)


class PayoutReleaseRequest(BaseModel):
    note: str = Field(min_length=3, max_length=300)


class DisputeCreateRequest(BaseModel):
    kind: Literal["referral", "commission", "withdrawal"]
    subject_id: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=1000)
    evidence_ref: Optional[str] = Field(default=None, max_length=300)


class DisputeReviewRequest(BaseModel):
    status: Literal["under_review", "resolved", "rejected"]
    note: Optional[str] = Field(default=None, max_length=1000)


class NotificationPreferencesUpdate(BaseModel):
    in_app: Optional[bool] = None
    email: Optional[bool] = None
    push: Optional[bool] = None
    alert_enabled: Optional[bool] = None
    cashback_enabled: Optional[bool] = None
    referral_enabled: Optional[bool] = None
    withdrawal_enabled: Optional[bool] = None
    dispute_enabled: Optional[bool] = None


class RetentionArchiveRequest(BaseModel):
    dry_run: bool = True
