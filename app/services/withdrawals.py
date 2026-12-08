"""Withdrawal requests: eligibility, funds hold, maker-checker approval.

Safety model
------------
* Real-money movement is **disabled by default** (``withdrawals.enabled`` and
  ``withdrawals.payouts_enabled`` are both false). Enabling them is an operator
  decision that requires the legal and provider prerequisites listed in the
  docs, not a code change.
* A request is only accepted against a **verified** bank account and a wallet
  balance that covers amount + fee, computed from the ledger (never from a
  client-supplied number).
* Creating a request posts a hold: the user's wallet is debited and
  ``withdrawals_payable`` is credited, so the same paise cannot be requested
  twice or spent elsewhere while pending.
* Approval and payout are separate steps performed by two different
  administrators (maker-checker). A payout needs a configured provider; without
  one the request stops at ``approved`` and nothing is recorded as paid.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth import AuthUser
from app.models.modules import BankAccount, WalletTransaction, WithdrawalRequest
from app.models.user import User
from app.services import ledger
from app.services.audit import get_config, record


class WithdrawalError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def payout_provider_configured() -> bool:
    return bool(settings.PAYOUT_PROVIDER and settings.PAYOUT_API_KEY)


def public_bank(b: BankAccount) -> dict:
    return {
        "id": b.id,
        "user_id": b.user_id,
        "holder_name": b.holder_name,
        "account_last4": b.account_last4,
        "ifsc": b.ifsc,
        "status": b.status,
        "verified_at": b.verified_at.isoformat() if b.verified_at else None,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def public_withdrawal(w: WithdrawalRequest) -> dict:
    return {
        "id": w.id,
        "user_id": w.user_id,
        "bank_account_id": w.bank_account_id,
        "amount_paise": w.amount_paise,
        "fee_paise": w.fee_paise,
        "net_paise": w.net_paise,
        "status": w.status,
        "idempotency_key": w.idempotency_key,
        "requested_at": w.requested_at.isoformat() if w.requested_at else None,
        "decided_at": w.decided_at.isoformat() if w.decided_at else None,
        "decision_note": w.decision_note,
        "provider_ref": w.provider_ref,
        "payout_status": w.payout_status,
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


async def add_bank_account(
    db: AsyncSession,
    user: AuthUser,
    holder_name: str,
    account_last4: str,
    ifsc: str,
) -> BankAccount:
    last4 = "".join(ch for ch in (account_last4 or "") if ch.isdigit())[-4:]
    if len(last4) != 4:
        raise WithdrawalError("Enter the last four digits of the account number.")
    ifsc = (ifsc or "").strip().upper()
    if len(ifsc) != 11 or not ifsc[:4].isalpha() or ifsc[4] != "0":
        raise WithdrawalError("Enter a valid 11-character IFSC code.")
    if not (holder_name or "").strip():
        raise WithdrawalError("Account holder name is required.")
    row = BankAccount(
        user_id=user.id,
        holder_name=holder_name.strip()[:120],
        account_last4=last4,
        ifsc=ifsc,
        status="unverified",
    )
    db.add(row)
    record(db, user, "bank.added", "bank_account", None, {"last4": last4, "ifsc": ifsc})
    await db.commit()
    await db.refresh(row)
    return row


async def list_bank_accounts(db: AsyncSession, user_id: int) -> list[BankAccount]:
    return list(
        (
            await db.execute(
                select(BankAccount).where(BankAccount.user_id == user_id).order_by(BankAccount.id)
            )
        ).scalars().all()
    )


async def verify_bank_account(
    db: AsyncSession, admin: AuthUser, bank_id: int, verified: bool, note: str | None = None
) -> BankAccount:
    bank = await db.get(BankAccount, bank_id)
    if bank is None:
        raise WithdrawalError("Bank account not found", 404)
    bank.status = "verified" if verified else "rejected"
    bank.verified_by = admin.id
    bank.verified_at = datetime.utcnow()
    record(
        db,
        admin,
        "bank." + ("verified" if verified else "rejected"),
        "bank_account",
        bank.id,
        {"note": note},
    )
    await db.commit()
    await db.refresh(bank)
    return bank


async def create_request(
    db: AsyncSession,
    user: AuthUser,
    *,
    amount_paise: int,
    bank_account_id: int,
    idempotency_key: str,
) -> tuple[WithdrawalRequest, bool]:
    config = await get_config(db, "withdrawals")
    if not config.get("enabled"):
        raise WithdrawalError(
            "Withdrawals are disabled. They require a licensed entity, completed bank "
            "verification and a configured payout provider before they can be enabled.",
            403,
        )
    if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise <= 0:
        raise WithdrawalError("Amount must be a positive integer in paise.")
    minimum = int(config.get("min_paise") or 0)
    maximum = int(config.get("max_paise") or 0)
    fee = int(config.get("fee_paise") or 0)
    if amount_paise < minimum:
        raise WithdrawalError(f"Minimum withdrawal is {minimum} paise.")
    if maximum and amount_paise > maximum:
        raise WithdrawalError(f"Maximum withdrawal is {maximum} paise.")
    if not idempotency_key or len(idempotency_key) > 120:
        raise WithdrawalError("An idempotency key is required.")

    existing = (
        await db.execute(
            select(WithdrawalRequest).where(
                WithdrawalRequest.idempotency_key == idempotency_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.user_id != user.id:
            raise WithdrawalError("Idempotency key already used.", 409)
        return existing, False

    bank = (
        await db.execute(
            select(BankAccount).where(
                BankAccount.id == bank_account_id, BankAccount.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if bank is None:
        raise WithdrawalError("Bank account not found", 404)
    if bank.status != "verified":
        raise WithdrawalError("This bank account is not verified yet.", 403)

    # Serialise balance checks per user on PostgreSQL. Without this, two
    # concurrent requests could each read the same balance and both hold funds.
    # SQLite serialises writes itself and rejects FOR UPDATE, so it is skipped.
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(select(User.id).where(User.id == user.id).with_for_update())

    available = await ledger.balance(db, user.id)
    total = amount_paise + fee
    if total > available:
        raise WithdrawalError("Withdrawal exceeds your available wallet balance.", 400)

    request = WithdrawalRequest(
        user_id=user.id,
        bank_account_id=bank.id,
        amount_paise=amount_paise,
        fee_paise=fee,
        net_paise=amount_paise,
        status="pending",
        idempotency_key=idempotency_key,
    )
    db.add(request)
    await db.flush()
    lines = [
        ("user_wallet", "debit", total),
        ("withdrawals_payable", "credit", amount_paise),
    ]
    if fee:
        lines.append(("clearing", "credit", fee))
    await ledger.post(
        db,
        user_id=user.id,
        kind="withdrawal_hold",
        idempotency_key=f"withdrawal-hold:{request.id}",
        lines=lines,
        reference_type="withdrawal",
        reference_id=request.id,
        memo="Withdrawal request hold",
        actor=user,
        commit=False,
    )
    record(
        db,
        user,
        "withdrawal.requested",
        "withdrawal",
        request.id,
        {"amount_paise": amount_paise, "fee_paise": fee},
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        # A concurrent duplicate key means another request won the race.
        existing = (
            await db.execute(
                select(WithdrawalRequest).where(
                    WithdrawalRequest.idempotency_key == idempotency_key
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False
        raise
    await db.refresh(request)
    return request, True


async def decide(
    db: AsyncSession, admin: AuthUser, request_id: int, decision: str, note: str | None = None
) -> WithdrawalRequest:
    if decision not in ("approve", "reject"):
        raise WithdrawalError("Decision must be approve or reject.")
    request = await db.get(WithdrawalRequest, request_id)
    if request is None:
        raise WithdrawalError("Withdrawal request not found", 404)
    if request.status != "pending":
        raise WithdrawalError("Only pending requests can be decided.", 409)

    if decision == "approve":
        request.status = "approved"
        request.decided_by = admin.id
        request.decided_at = datetime.utcnow()
        request.decision_note = (note or "")[:300] or None
        record(db, admin, "withdrawal.approved", "withdrawal", request.id,
               {"amount_paise": request.amount_paise})
    else:
        await _release_hold(db, request, admin, "Rejected by administrator")
        request.status = "rejected"
        request.decided_by = admin.id
        request.decided_at = datetime.utcnow()
        request.decision_note = (note or "")[:300] or None
        record(db, admin, "withdrawal.rejected", "withdrawal", request.id,
               {"note": note})
    await db.commit()
    await db.refresh(request)
    return request


async def cancel(db: AsyncSession, user: AuthUser, request_id: int) -> WithdrawalRequest:
    request = (
        await db.execute(
            select(WithdrawalRequest).where(
                WithdrawalRequest.id == request_id, WithdrawalRequest.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if request is None:
        raise WithdrawalError("Withdrawal request not found", 404)
    if request.status != "pending":
        raise WithdrawalError("Only pending requests can be cancelled.", 409)
    await _release_hold(db, request, user, "Cancelled by user")
    request.status = "cancelled"
    request.decided_at = datetime.utcnow()
    record(db, user, "withdrawal.cancelled", "withdrawal", request.id, {})
    await db.commit()
    await db.refresh(request)
    return request


async def _release_hold(
    db: AsyncSession, request: WithdrawalRequest, actor: AuthUser, reason: str
) -> None:
    original = (
        await db.execute(
            select(WalletTransaction).where(
                WalletTransaction.idempotency_key == f"withdrawal-hold:{request.id}"
            )
        )
    ).scalar_one_or_none()
    if original is not None and original.status == "posted":
        await ledger.reverse(
            db,
            user_id=request.user_id,
            original=original,
            reason=reason,
            actor=actor,
            commit=False,
        )


async def mark_paid(
    db: AsyncSession, admin: AuthUser, request_id: int, provider_ref: str
) -> WithdrawalRequest:
    """Settle an approved request. Requires a second admin and a real provider."""
    request = await db.get(WithdrawalRequest, request_id)
    if request is None:
        raise WithdrawalError("Withdrawal request not found", 404)
    if request.status not in ("approved", "processing"):
        raise WithdrawalError("Only approved or in-progress requests can be settled.", 409)
    config = await get_config(db, "withdrawals")
    if not config.get("payouts_enabled") or not payout_provider_configured():
        raise WithdrawalError(
            "Payouts are not configured. Set PAYOUT_PROVIDER and PAYOUT_API_KEY and enable "
            "withdrawals.payouts_enabled; nothing has been marked as paid.",
            503,
        )
    if request.decided_by is not None and request.decided_by == admin.id:
        raise WithdrawalError(
            "Maker-checker: the administrator who approved this request cannot also settle it.",
            403,
        )
    if not (provider_ref or "").strip():
        raise WithdrawalError("A provider payout reference is required.", 400)

    await ledger.post(
        db,
        user_id=request.user_id,
        kind="withdrawal_settle",
        idempotency_key=f"withdrawal-settle:{request.id}",
        lines=[
            ("withdrawals_payable", "debit", request.amount_paise),
            ("clearing", "credit", request.amount_paise),
        ],
        reference_type="withdrawal",
        reference_id=request.id,
        memo=f"Payout {provider_ref}"[:300],
        actor=admin,
        commit=False,
    )
    request.status = "paid"
    request.provider_ref = provider_ref.strip()[:120]
    request.payout_status = "paid"
    record(
        db,
        admin,
        "withdrawal.paid",
        "withdrawal",
        request.id,
        {"provider_ref": request.provider_ref, "amount_paise": request.amount_paise},
    )
    await db.commit()
    await db.refresh(request)
    return request


async def list_requests(
    db: AsyncSession, user_id: int | None = None, status: str | None = None, limit: int = 200
) -> list[WithdrawalRequest]:
    query = select(WithdrawalRequest).order_by(WithdrawalRequest.id.desc())
    if user_id is not None:
        query = query.where(WithdrawalRequest.user_id == user_id)
    if status:
        query = query.where(WithdrawalRequest.status == status)
    return list((await db.execute(query.limit(max(1, min(limit, 500))))).scalars().all())


async def summary(db: AsyncSession, user_id: int | None = None) -> dict:
    query = select(WithdrawalRequest.status, func.count())
    if user_id is not None:
        query = query.where(WithdrawalRequest.user_id == user_id)
    rows = (await db.execute(query.group_by(WithdrawalRequest.status))).all()
    by_status = {status: int(count) for status, count in rows}
    for key in ("pending", "approved", "rejected", "processing", "paid", "failed", "cancelled"):
        by_status.setdefault(key, 0)
    return {
        "by_status": by_status,
        "payouts_configured": payout_provider_configured(),
    }
