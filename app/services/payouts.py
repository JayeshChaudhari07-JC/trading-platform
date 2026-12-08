"""Withdrawal payout state machine: failure, retry and confirmed settlement.

States
------
``pending → approved → processing → paid`` on the happy path, with
``processing → failed`` on a provider failure. A failed payout can be retried
(``failed → processing``) while attempts and backoff allow it, or explicitly
released by an administrator (``failed → cancelled``, hold reversed).

The user's funds are held from the moment a request is created: no failure path
releases that hold implicitly. ``paid`` is only reachable through an explicit
provider reference, after a second administrator confirms settlement, and only
when a payout provider is configured. Without a provider the API answers 503 and
the request stays approved.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth import AuthUser
from app.models.modules import BankAccount, PayoutAttempt, WithdrawalRequest
from app.services import ledger
from app.services.audit import get_config, record

MAX_ATTEMPT_BACKOFF_SECONDS = 24 * 60 * 60


class PayoutError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def provider_configured() -> bool:
    return bool(settings.PAYOUT_PROVIDER and settings.PAYOUT_API_KEY and settings.PAYOUT_API_URL)


def public_attempt(a: PayoutAttempt) -> dict:
    return {
        "id": a.id,
        "attempt_no": a.attempt_no,
        "status": a.status,
        "provider_ref": a.provider_ref,
        "error": a.error,
        "requested_by": a.requested_by,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "completed_at": a.completed_at.isoformat() if a.completed_at else None,
    }


async def list_attempts(db: AsyncSession, withdrawal_id: int) -> list[PayoutAttempt]:
    return list(
        (
            await db.execute(
                select(PayoutAttempt)
                .where(PayoutAttempt.withdrawal_id == withdrawal_id)
                .order_by(PayoutAttempt.attempt_no)
            )
        ).scalars().all()
    )


def attempt_idempotency_key(withdrawal_id: int, attempt_no: int) -> str:
    return f"withdrawal-payout:{withdrawal_id}:{attempt_no}"


async def _send_payout(
    withdrawal: WithdrawalRequest, bank: BankAccount, attempt: PayoutAttempt
) -> str:
    """Call the configured payout provider.

    A generic HTTPS adapter: POST the payout order with a bearer key and require
    a provider reference in the response. A deployment with a provider-specific
    API substitutes this coroutine. Nothing is ever synthesized locally.
    """
    if not provider_configured():
        raise PayoutError(
            "Payouts are not configured. Set PAYOUT_PROVIDER, PAYOUT_API_KEY and "
            "PAYOUT_API_URL; no money has moved.",
            503,
        )
    payload = {
        "reference": attempt.idempotency_key,
        "amount_paise": withdrawal.amount_paise,
        "currency": "INR",
        "beneficiary": {
            "name": bank.holder_name,
            "account_last4": bank.account_last4,
            "ifsc": bank.ifsc,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                settings.PAYOUT_API_URL,
                json=payload,
                headers={
                    "Authorization": f"Bearer {settings.PAYOUT_API_KEY}",
                    "Idempotency-Key": attempt.idempotency_key,
                },
            )
    except Exception as exc:  # noqa: BLE001 - error type only, never the key
        raise PayoutError(f"Payout provider unreachable ({type(exc).__name__}).", 502) from None
    if response.status_code >= 400:
        raise PayoutError("The payout provider rejected the request.", 502)
    body = response.json() if response.content else {}
    reference = str(
        body.get("reference") or body.get("payout_id") or body.get("id") or ""
    ).strip()
    if not reference:
        raise PayoutError("The payout provider returned no reference; not marked as sent.", 502)
    return reference[:120]


def _backoff(attempt_no: int) -> timedelta:
    base = max(1, settings.PAYOUT_RETRY_BACKOFF_SECONDS)
    return timedelta(seconds=min(base * (2 ** max(0, attempt_no - 1)), MAX_ATTEMPT_BACKOFF_SECONDS))


def _retry_state(request: WithdrawalRequest, now: datetime) -> None:
    request.failed_at = now
    request.next_retry_at = now + _backoff(request.attempt_count or 1)
    request.payout_status = "failed"
    request.status = "failed"


async def initiate(
    db: AsyncSession,
    admin: AuthUser,
    request_id: int,
    idempotency_key: str | None = None,
) -> tuple[WithdrawalRequest, PayoutAttempt, bool]:
    """Start a provider payout for an approved or failed request.

    Returns ``(request, attempt, created)``. A repeated idempotency key returns
    the original attempt without contacting the provider again.
    """
    request = await db.get(WithdrawalRequest, request_id)
    if request is None:
        raise PayoutError("Withdrawal request not found", 404)

    # Idempotent replay: a repeated key returns the original attempt without
    # re-running provider or state checks.
    provided_key = (idempotency_key or "").strip()
    if provided_key:
        existing = (
            await db.execute(
                select(PayoutAttempt).where(PayoutAttempt.idempotency_key == provided_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return request, existing, False

    config = await get_config(db, "withdrawals")
    if not config.get("payouts_enabled") or not provider_configured():
        raise PayoutError(
            "Payouts are not configured. Set PAYOUT_PROVIDER, PAYOUT_API_KEY and "
            "PAYOUT_API_URL and enable withdrawals.payouts_enabled; nothing has moved.",
            503,
        )
    if request.status not in ("approved", "failed"):
        raise PayoutError("Only approved or failed requests can be sent to the provider.", 409)

    now = datetime.utcnow()
    max_retries = max(1, settings.PAYOUT_MAX_RETRIES)
    if request.status == "failed":
        if (request.attempt_count or 0) >= max_retries:
            raise PayoutError("The retry limit for this payout has been reached.", 409)
        if request.next_retry_at and request.next_retry_at > now:
            raise PayoutError("The retry backoff has not elapsed yet.", 409)

    next_no = (request.attempt_count or 0) + 1
    key = (idempotency_key or "").strip() or attempt_idempotency_key(request.id, next_no)
    if len(key) > 160:
        raise PayoutError("Idempotency key is too long.", 400)

    existing = (
        await db.execute(select(PayoutAttempt).where(PayoutAttempt.idempotency_key == key))
    ).scalar_one_or_none()
    if existing is not None:
        return request, existing, False

    bank = await db.get(BankAccount, request.bank_account_id)
    if bank is None:
        raise PayoutError("The beneficiary bank account no longer exists.", 409)

    attempt = PayoutAttempt(
        withdrawal_id=request.id,
        attempt_no=next_no,
        idempotency_key=key,
        status="pending",
        requested_by=admin.id,
    )
    db.add(attempt)
    request.attempt_count = next_no
    request.payout_status = "sending"
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        existing = (
            await db.execute(select(PayoutAttempt).where(PayoutAttempt.idempotency_key == key))
        ).scalar_one_or_none()
        if existing is not None:
            fresh = await db.get(WithdrawalRequest, request_id)
            return fresh, existing, False
        raise
    await db.refresh(attempt)
    await db.refresh(request)

    try:
        reference = await _send_payout(request, bank, attempt)
    except PayoutError as exc:
        attempt.status = "failed"
        attempt.error = exc.message[:300]
        attempt.completed_at = datetime.utcnow()
        request.last_error = exc.message[:300]
        _retry_state(request, datetime.utcnow())
        record(db, admin, "withdrawal.payout_failed", "withdrawal", request.id,
               {"attempt": attempt.attempt_no, "error": exc.message[:160]})
        await db.commit()
        await db.refresh(request)
        await db.refresh(attempt)
        raise

    attempt.status = "sent"
    attempt.provider_ref = reference
    request.status = "processing"
    request.payout_status = "processing"
    request.last_error = None
    request.next_retry_at = None
    record(db, admin, "withdrawal.payout_sent", "withdrawal", request.id,
           {"attempt": attempt.attempt_no, "provider_ref": reference})
    await db.commit()
    await db.refresh(request)
    await db.refresh(attempt)
    return request, attempt, True


async def mark_failed(
    db: AsyncSession, admin: AuthUser, request_id: int, reason: str, provider_ref: str | None = None
) -> WithdrawalRequest:
    """Record a provider-confirmed failure. The hold is *not* touched."""
    request = await db.get(WithdrawalRequest, request_id)
    if request is None:
        raise PayoutError("Withdrawal request not found", 404)
    if request.status not in ("processing", "approved"):
        raise PayoutError("Only a payout in progress can be marked failed.", 409)
    reason = (reason or "").strip()
    if not reason:
        raise PayoutError("A failure reason is required.", 400)
    attempts = await list_attempts(db, request.id)
    latest = attempts[-1] if attempts else None
    if latest is not None and latest.status in ("sent", "pending"):
        latest.status = "failed"
        latest.error = reason[:300]
        latest.completed_at = datetime.utcnow()
    request.last_error = reason[:300]
    if provider_ref:
        request.provider_ref = provider_ref.strip()[:120]
    _retry_state(request, datetime.utcnow())
    record(db, admin, "withdrawal.payout_failed", "withdrawal", request.id,
           {"error": reason[:160], "attempt": request.attempt_count})
    await db.commit()
    await db.refresh(request)
    return request


async def release_failed(
    db: AsyncSession, admin: AuthUser, request_id: int, note: str
) -> WithdrawalRequest:
    """Release a failed payout's hold back to the wallet, once, with a reason."""
    request = await db.get(WithdrawalRequest, request_id)
    if request is None:
        raise PayoutError("Withdrawal request not found", 404)
    if request.status != "failed":
        raise PayoutError("Only failed payouts can be released.", 409)
    from app.services.withdrawals import _release_hold

    await _release_hold(db, request, admin, f"Payout released: {(note or '')[:160]}")
    request.status = "cancelled"
    request.payout_status = "released"
    request.decision_note = (note or "Released by administrator")[:300]
    record(db, admin, "withdrawal.failed_released", "withdrawal", request.id,
           {"note": (note or "")[:160], "amount_paise": request.amount_paise})
    await db.commit()
    await db.refresh(request)
    return request


async def settle(
    db: AsyncSession, admin: AuthUser, request_id: int, provider_ref: str
) -> WithdrawalRequest:
    """Confirm settlement. Delegates to the maker-checker ``mark_paid`` path."""
    from app.services.withdrawals import mark_paid

    request = await mark_paid(db, admin, request_id, provider_ref)
    attempts = await list_attempts(db, request.id)
    if attempts:
        latest = attempts[-1]
        latest.status = "confirmed"
        latest.provider_ref = request.provider_ref
        latest.completed_at = datetime.utcnow()
        await db.commit()
    return request


async def payout_summary(db: AsyncSession) -> dict:
    rows = list(
        (
            await db.execute(
                select(PayoutAttempt.status, PayoutAttempt.id)
            )
        ).all()
    )
    by_status: dict[str, int] = {}
    for status, _ in rows:
        by_status[status] = by_status.get(status, 0) + 1
    return {"provider_configured": provider_configured(), "attempts_by_status": by_status}
