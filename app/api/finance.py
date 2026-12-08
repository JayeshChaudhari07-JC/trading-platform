"""User-facing cashback, wallet, bank account and withdrawal endpoints.

Every query is scoped by the authenticated user id from the server-side
session. Amounts are integer paise. Real-money movement stays disabled unless
an operator enables it; the status payload says so explicitly.
"""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.schemas.modules import BankAccountRequest, WithdrawalCreateRequest
from app.services import cashback as cashback_service
from app.services import exports as export_service
from app.services import ledger
from app.services import payouts as payout_service
from app.services import withdrawals as withdrawal_service
from app.services.audit import get_config

router = APIRouter(prefix="/api", tags=["finance"])


@router.get("/cashback")
async def my_cashback(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    config = await get_config(db, "cashback")
    entries = await cashback_service.list_entries(db, user_id=user.id)
    return {
        "entries": [cashback_service.public_entry(e) for e in entries],
        "summary": await cashback_service.summary(db, user_id=user.id),
        "config": {"enabled": bool(config.get("enabled")), "rate_bps": config.get("rate_bps", 0)},
        "source": "verified broker trades only",
    }


@router.get("/wallet")
async def my_wallet(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    config = await get_config(db, "wallet")
    balance = await ledger.balance(db, user.id)
    txns = await ledger.transactions(db, user.id, limit)
    entries = await ledger.entries(db, user.id, limit)
    return {
        "balance_paise": balance,
        "currency": "INR",
        "transactions": [
            {
                "id": t.id,
                "kind": t.kind,
                "status": t.status,
                "reference_type": t.reference_type,
                "reference_id": t.reference_id,
                "memo": t.memo,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in txns
        ],
        "entries": [
            {
                "id": e.id,
                "transaction_id": e.transaction_id,
                "account": e.account,
                "direction": e.direction,
                "amount_paise": e.amount_paise,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in entries
        ],
        "module": {
            "enabled": bool(config.get("enabled")),
            "deposits_enabled": bool(config.get("deposits_enabled")),
            "transfers_enabled": bool(config.get("transfers_enabled")),
        },
        "paper_capital_note": "Paper-trading capital in the portfolio module is virtual and never part of this wallet.",
    }


@router.get("/withdrawals")
async def my_withdrawals(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    config = await get_config(db, "withdrawals")
    requests = await withdrawal_service.list_requests(db, user_id=user.id)
    return {
        "requests": [withdrawal_service.public_withdrawal(w) for w in requests],
        "summary": await withdrawal_service.summary(db, user_id=user.id),
        "config": {
            "enabled": bool(config.get("enabled")),
            "min_paise": config.get("min_paise", 0),
            "max_paise": config.get("max_paise", 0),
            "fee_paise": config.get("fee_paise", 0),
            "payouts_enabled": bool(config.get("payouts_enabled")),
            "payout_provider_configured": withdrawal_service.payout_provider_configured(),
        },
    }


@router.post("/withdrawals")
async def create_withdrawal(
    payload: WithdrawalCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        request, created = await withdrawal_service.create_request(
            db,
            user,
            amount_paise=payload.amount_paise,
            bank_account_id=payload.bank_account_id,
            idempotency_key=payload.idempotency_key,
        )
    except withdrawal_service.WithdrawalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {
        "request": withdrawal_service.public_withdrawal(request),
        "created": created,
        "payouts_configured": withdrawal_service.payout_provider_configured(),
    }


@router.post("/withdrawals/{request_id}/cancel")
async def cancel_withdrawal(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        request = await withdrawal_service.cancel(db, user, request_id)
    except withdrawal_service.WithdrawalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"request": withdrawal_service.public_withdrawal(request)}


@router.get("/bank-accounts")
async def list_bank_accounts(
    db: AsyncSession = Depends(get_db), user: AuthUser = Depends(get_current_user)
):
    rows = await withdrawal_service.list_bank_accounts(db, user.id)
    return {
        "accounts": [withdrawal_service.public_bank(b) for b in rows],
        "verification_note": "Accounts are verified manually by the operator. No bank verification provider is configured.",
    }


@router.post("/bank-accounts")
async def add_bank_account(
    payload: BankAccountRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    try:
        bank = await withdrawal_service.add_bank_account(
            db, user, payload.holder_name, payload.account_last4, payload.ifsc
        )
    except withdrawal_service.WithdrawalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return {"account": withdrawal_service.public_bank(bank)}


@router.get("/cashback/export.csv")
async def export_my_cashback(user: AuthUser = Depends(get_current_user)):
    """Stream this user's cashback ledger as CSV. Scoped by session identity."""
    return StreamingResponse(
        export_service.cashback_csv(user.id),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="cashback.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/withdrawals/{request_id}/attempts")
async def my_payout_attempts(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    request = await db.get(withdrawal_service.WithdrawalRequest, request_id)
    if request is None or request.user_id != user.id:
        raise HTTPException(404, "Withdrawal request not found")
    rows = await payout_service.list_attempts(db, request_id)
    return {"attempts": [payout_service.public_attempt(a) for a in rows]}
