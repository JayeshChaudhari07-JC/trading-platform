"""Administrator endpoints for every platform module.

All routes require ``role == "admin"`` server-side (``require_admin``). The
overview is computed from real tables only: if no data exists the counters are
zero, and blocked modules say why they are blocked rather than showing green.
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.config import settings
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.modules import (
    AuditLog,
    Broker,
    BrokerAccount,
    CashbackEntry,
    Notification,
    Partner,
    PartnerCommission,
    Referral,
    WalletEntry,
    WalletTransaction,
    WithdrawalRequest,
)
from app.models.position import Position
from app.models.price_cache import PriceCache
from app.models.scan_attempt_status import ScanAttemptStatus
from app.models.user import User
from app.schemas.modules import (
    BankVerifyRequest,
    BrokerAdminUpdate,
    CashbackReviewRequest,
    CommissionDecisionRequest,
    ConfigUpdateRequest,
    PartnerReviewRequest,
    ReconciliationRequest,
    ReferralDecisionRequest,
    RetentionArchiveRequest,
    PayoutFailRequest,
    PayoutInitiateRequest,
    PayoutReleaseRequest,
    DisputeReviewRequest,
    WebhookSecretRequest,
    WithdrawalDecisionRequest,
    WithdrawalPaidRequest,
)
from app.services import broker_sync
from app.services import brokers as broker_service
from app.services import cashback as cashback_service
from app.services import disputes as dispute_service
from app.services import exports as export_service
from app.services import payouts as payout_service
from app.services import retention as retention_service
from app.services import partners as partner_service
from app.services import reconciliation as recon_service
from app.services import referrals as referral_service
from app.services import withdrawals as withdrawal_service
from app.services.audit import all_config, audit_rows, set_config
from app.services.notifications import channels_status
from app.services import delivery as delivery_service

router = APIRouter(prefix="/api/admin", tags=["administration"])


def _fail(exc) -> None:
    raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=getattr(exc, "message", str(exc)))


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
@router.get("/overview")
async def overview(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    total_users = int(await db.scalar(select(func.count()).select_from(User)) or 0)
    active_users = int(
        await db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0
    )
    admins = int(
        await db.scalar(
            select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
        )
        or 0
    )
    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)

    open_positions = int(
        await db.scalar(select(func.count()).select_from(Position).where(Position.status == "OPEN")) or 0
    )
    closed_today = int(
        await db.scalar(
            select(func.count()).select_from(Position)
            .where(Position.status != "OPEN", Position.closed_at >= today)
        )
        or 0
    )

    brokers_total = int(await db.scalar(select(func.count()).select_from(Broker)) or 0)
    brokers_enabled = int(
        await db.scalar(select(func.count()).select_from(Broker).where(Broker.enabled.is_(True))) or 0
    )
    connected_links = int(
        await db.scalar(
            select(func.count()).select_from(BrokerAccount).where(BrokerAccount.status == "connected")
        )
        or 0
    )
    pending_links = int(
        await db.scalar(
            select(func.count()).select_from(BrokerAccount)
            .where(BrokerAccount.status.in_(("pending", "pending_verification", "error")))
        )
        or 0
    )

    cashback = await cashback_service.summary(db)
    referrals = await referral_service.summary(db)

    partner_total = int(await db.scalar(select(func.count()).select_from(Partner)) or 0)
    partner_active = int(
        await db.scalar(select(func.count()).select_from(Partner).where(Partner.status == "active")) or 0
    )
    commission_pending = int(
        await db.scalar(
            select(func.coalesce(func.sum(PartnerCommission.amount_paise), 0))
            .where(PartnerCommission.status == "pending")
        )
        or 0
    )

    # Wallet balances are derived, never stored.
    signed = case(
        (WalletEntry.direction == "credit", WalletEntry.amount_paise),
        else_=-WalletEntry.amount_paise,
    )
    wallet_balances = int(
        await db.scalar(
            select(func.coalesce(func.sum(signed), 0))
            .select_from(WalletEntry)
            .join(WalletTransaction, WalletTransaction.id == WalletEntry.transaction_id)
            .where(
                WalletEntry.account == "user_wallet",
                WalletTransaction.status == "posted",
            )
        )
        or 0
    )

    withdrawals = await withdrawal_service.summary(db)

    audit_count = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)
    recent_audit = await audit_rows(db, limit=10)

    batches = await recon_service.list_batches(db, limit=5)

    last_feed = await db.scalar(select(func.max(PriceCache.fetched_at)))
    attempt = (
        await db.execute(select(ScanAttemptStatus).order_by(ScanAttemptStatus.id.desc()).limit(1))
    ).scalar_one_or_none()

    db_ok = True
    try:
        await db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False

    config = await all_config(db)
    broker_provider = bool(settings.BROKER_OAUTH_CLIENT_ID and settings.BROKER_OAUTH_CLIENT_SECRET)

    modules = [
        {
            "key": "brokers",
            "label": "Broker linking",
            "state": "ready" if broker_provider else "blocked",
            "detail": (
                "OAuth client configured; linking enabled per broker."
                if broker_provider
                else "No broker OAuth client in this deployment. Catalogue and admin registry are live; linking is blocked."
            ),
        },
        {
            "key": "cashback",
            "label": "Cashback",
            "state": "active" if config["cashback"].get("enabled") else "disabled",
            "detail": (
                f"Rate {config['cashback'].get('rate_bps', 0)} bps of verified brokerage."
                if config["cashback"].get("enabled")
                else "Disabled until a broker agreement and verified trade feed exist."
            ),
        },
        {
            "key": "wallet",
            "label": "Wallet",
            "state": "blocked" if not config["wallet"].get("enabled") else "active",
            "detail": (
                "Ledger posts module credits only; no deposits, custody or transfers."
                if not config["wallet"].get("enabled")
                else "Real-money wallet enabled by operator."
            ),
        },
        {
            "key": "withdrawals",
            "label": "Withdrawals",
            "state": "blocked" if not (
                config["withdrawals"].get("enabled")
                and config["withdrawals"].get("payouts_enabled")
                and withdrawal_service.payout_provider_configured()
            ) else "active",
            "detail": (
                "Payout provider not configured; requests cannot be settled."
                if not withdrawal_service.payout_provider_configured()
                else "Payout provider configured."
            ),
        },
        {
            "key": "referrals",
            "label": "Referrals",
            "state": "active" if config["referrals"].get("enabled") else "disabled",
            "detail": "Codes issued per account; rewards released by an administrator.",
        },
        {
            "key": "partners",
            "label": "Partner programme",
            "state": "active" if config["partners"].get("enabled") else "disabled",
            "detail": "Commission ledger built; programme disabled by default.",
        },
        {
            "key": "notifications",
            "label": "Notifications",
            "state": "in_app",
            "detail": "In-app delivery active. Email/push interfaces report their provider configuration honestly.",
        },
    ]

    warnings = []
    if not broker_provider:
        warnings.append("No broker OAuth client configured: broker linking is blocked.")
    if not withdrawal_service.payout_provider_configured():
        warnings.append("No payout provider configured: withdrawals cannot be settled.")
    if not channels_status()["email"]:
        warnings.append("SMTP not configured: password-reset and email notifications cannot be delivered.")
    if attempt is not None and attempt.status == "FAILED":
        warnings.append(f"Last market scan failed at {attempt.attempted_at.isoformat()}.")
    if last_feed is not None and datetime.utcnow() - last_feed > timedelta(days=2):
        warnings.append("Price cache has not been refreshed in over two days.")

    return {
        "accounts": {
            "total": total_users,
            "active": active_users,
            "disabled": total_users - active_users,
            "admins": admins,
        },
        "activity": {"open_positions": open_positions, "closed_today": closed_today},
        "brokers": {
            "catalogue": brokers_total,
            "enabled": brokers_enabled,
            "connected_links": connected_links,
            "pending_links": pending_links,
            "oauth_client_configured": broker_provider,
        },
        "cashback": cashback,
        "referrals": referrals,
        "partners": {
            "total": partner_total,
            "active": partner_active,
            "pending_commission_paise": commission_pending,
        },
        "wallet": {
            "total_balances_paise": wallet_balances,
            "module": config["wallet"],
        },
        "withdrawals": withdrawals,
        "audit": {"events": audit_count},
        "reconciliation": {
            "batches": len(batches),
            "last_status": batches[0].status if batches else None,
            "last_at": batches[0].created_at.isoformat() if batches else None,
        },
        "system": {
            "database": db_ok,
            "data_feed_last_fetch": last_feed.isoformat() if last_feed else None,
            "scan_status": attempt.status if attempt else None,
            "scan_attempted_at": attempt.attempted_at.isoformat() if attempt else None,
        },
        "modules": modules,
        "warnings": warnings,
        "recent_actions": [
            {
                "id": a.id,
                "action": a.action,
                "actor_email": a.actor_email,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in recent_audit
        ],
        "config": config,
    }


# --------------------------------------------------------------------------- #
# Broker registry
# --------------------------------------------------------------------------- #
@router.get("/brokers")
async def admin_brokers(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    rows = await broker_service.list_brokers(db)
    links = (
        await db.execute(
            select(BrokerAccount.broker_id, BrokerAccount.status, func.count())
            .group_by(BrokerAccount.broker_id, BrokerAccount.status)
        )
    ).all()
    counts: dict[int, dict[str, int]] = {}
    for broker_id, status, count in links:
        counts.setdefault(broker_id, {})[status] = int(count)
    return {
        "brokers": [
            {**broker_service.public_broker(b), "links": counts.get(b.id, {})} for b in rows
        ]
    }


@router.patch("/brokers/{broker_id}")
async def admin_update_broker(
    broker_id: int,
    payload: BrokerAdminUpdate,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    broker = await db.get(Broker, broker_id)
    if broker is None:
        raise HTTPException(404, "Broker not found")
    changes = payload.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "No changes supplied")
    for key, value in changes.items():
        setattr(broker, key, value)
    from app.services.audit import record

    record(db, admin, "broker.registry_updated", "broker", broker.id, changes)
    await db.commit()
    await db.refresh(broker)
    return {"broker": broker_service.public_broker(broker)}


# --------------------------------------------------------------------------- #
# Cashback review
# --------------------------------------------------------------------------- #
@router.get("/cashback")
async def admin_cashback(
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    rows = await cashback_service.list_entries(db, status=status)
    return {
        "entries": [cashback_service.public_entry(e) for e in rows],
        "summary": await cashback_service.summary(db),
    }


@router.post("/cashback/{entry_id}/review")
async def admin_review_cashback(
    entry_id: int,
    payload: CashbackReviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        if payload.decision == "reverse":
            entry = await cashback_service.reverse_entry(db, admin, entry_id, payload.note)
        else:
            entry = await cashback_service.review(db, admin, entry_id, payload.decision, payload.note)
    except cashback_service.CashbackError as exc:
        _fail(exc)
    return {"entry": cashback_service.public_entry(entry)}


@router.post("/cashback/{entry_id}/credit")
async def admin_credit_cashback(
    entry_id: int,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        entry = await cashback_service.pay_to_wallet(db, admin, entry_id)
    except cashback_service.CashbackError as exc:
        _fail(exc)
    return {"entry": cashback_service.public_entry(entry)}


# --------------------------------------------------------------------------- #
# Withdrawals and bank verification
# --------------------------------------------------------------------------- #
@router.get("/withdrawals")
async def admin_withdrawals(
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    rows = await withdrawal_service.list_requests(db, status=status)
    return {
        "requests": [withdrawal_service.public_withdrawal(w) for w in rows],
        "summary": await withdrawal_service.summary(db),
    }


@router.post("/withdrawals/{request_id}/decide")
async def admin_decide_withdrawal(
    request_id: int,
    payload: WithdrawalDecisionRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        request = await withdrawal_service.decide(db, admin, request_id, payload.decision, payload.note)
    except withdrawal_service.WithdrawalError as exc:
        _fail(exc)
    return {"request": withdrawal_service.public_withdrawal(request)}


@router.post("/withdrawals/{request_id}/paid")
async def admin_mark_paid(
    request_id: int,
    payload: WithdrawalPaidRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        request = await withdrawal_service.mark_paid(db, admin, request_id, payload.provider_ref)
    except withdrawal_service.WithdrawalError as exc:
        _fail(exc)
    return {"request": withdrawal_service.public_withdrawal(request)}


@router.get("/bank-accounts")
async def admin_bank_accounts(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    from app.models.modules import BankAccount

    rows = (
        await db.execute(select(BankAccount).order_by(BankAccount.id.desc()).limit(500))
    ).scalars().all()
    return {"accounts": [withdrawal_service.public_bank(b) for b in rows]}


@router.post("/bank-accounts/{bank_id}/verify")
async def admin_verify_bank(
    bank_id: int,
    payload: BankVerifyRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        bank = await withdrawal_service.verify_bank_account(
            db, admin, bank_id, payload.verified, payload.note
        )
    except withdrawal_service.WithdrawalError as exc:
        _fail(exc)
    return {"account": withdrawal_service.public_bank(bank)}


# --------------------------------------------------------------------------- #
# Referrals
# --------------------------------------------------------------------------- #
@router.get("/referrals")
async def admin_referrals(
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    rows = await referral_service.list_all(db, status=status)
    users = {
        u.id: u.email
        for u in (
            await db.execute(
                select(User).where(
                    User.id.in_({r.referrer_user_id for r in rows} | {r.referred_user_id for r in rows})
                )
            )
        ).scalars().all()
    } if rows else {}
    return {
        "referrals": [
            referral_service.public_referral(r, users.get(r.referrer_user_id), users.get(r.referred_user_id))
            for r in rows
        ],
        "summary": await referral_service.summary(db),
    }


@router.post("/referrals/{referral_id}/review")
async def admin_review_referral(
    referral_id: int,
    payload: ReferralDecisionRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        referral = await referral_service.review(
            db, admin, referral_id, payload.decision, payload.note
        )
    except referral_service.ReferralError as exc:
        _fail(exc)
    return {"referral": referral_service.public_referral(referral)}


# --------------------------------------------------------------------------- #
# Partners
# --------------------------------------------------------------------------- #
@router.get("/partners")
async def admin_partners(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    rows = await partner_service.list_partners(db)
    users = {
        u.id: u.email
        for u in (
            await db.execute(select(User).where(User.id.in_([p.user_id for p in rows])))
        ).scalars().all()
    } if rows else {}
    return {"partners": [partner_service.public_partner(p, users.get(p.user_id)) for p in rows]}


@router.post("/partners/{partner_id}/review")
async def admin_review_partner(
    partner_id: int,
    payload: PartnerReviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        partner = await partner_service.review(
            db, admin, partner_id, payload.decision, payload.commission_rate_bps
        )
    except partner_service.PartnerError as exc:
        _fail(exc)
    return {"partner": partner_service.public_partner(partner)}


@router.get("/partner-commissions")
async def admin_partner_commissions(
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    query = select(PartnerCommission).order_by(PartnerCommission.id.desc()).limit(500)
    if status:
        query = query.where(PartnerCommission.status == status)
    rows = (await db.execute(query)).scalars().all()
    return {"commissions": [partner_service.public_commission(c) for c in rows]}


@router.post("/partner-commissions/{commission_id}/review")
async def admin_review_commission(
    commission_id: int,
    payload: CommissionDecisionRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        commission = await partner_service.decide_commission(
            db, admin, commission_id, payload.decision, payload.note
        )
    except partner_service.PartnerError as exc:
        _fail(exc)
    return {"commission": partner_service.public_commission(commission)}


# --------------------------------------------------------------------------- #
# Audit, configuration and reconciliation
# --------------------------------------------------------------------------- #
@router.get("/audit")
async def admin_audit(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    action: str | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    rows = await audit_rows(db, limit=limit, offset=offset, action=action)
    return {
        "events": [
            {
                "id": a.id,
                "actor_user_id": a.actor_user_id,
                "actor_email": a.actor_email,
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "detail": a.detail,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ]
    }


@router.get("/config")
async def admin_config(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    return {"config": await all_config(db)}


@router.patch("/config")
async def admin_update_config(
    payload: ConfigUpdateRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        value = await set_config(db, payload.key, payload.value, admin)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"key": payload.key, "value": value}


@router.get("/reconciliation")
async def admin_reconciliation(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    batches = await recon_service.list_batches(db)
    return {
        "batches": [recon_service.public_batch(b) for b in batches],
        "can_reconcile": True,
        "note": (
            "Reconciliation compares an external statement against wallet transactions. "
            "No statement has been imported yet."
            if not batches
            else "Batches are matched against real wallet transactions by reference."
        ),
    }


@router.post("/reconciliation")
async def admin_import_statement(
    payload: ReconciliationRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        batch, items = await recon_service.create_batch(
            db,
            admin,
            source=payload.source,
            statement_ref=payload.statement_ref,
            period_start=payload.period_start,
            period_end=payload.period_end,
            opening_paise=payload.opening_paise,
            closing_paise=payload.closing_paise,
            rows=[r.model_dump() for r in payload.rows],
        )
    except recon_service.ReconciliationError as exc:
        _fail(exc)
    return {
        "batch": recon_service.public_batch(batch),
        "items": [recon_service.public_item(i) for i in items],
    }


@router.get("/reconciliation/{batch_id}")
async def admin_reconciliation_detail(
    batch_id: int,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    batch = await db.get(recon_service.ReconciliationBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "Batch not found")
    items = await recon_service.batch_items(db, batch_id)
    return {
        "batch": recon_service.public_batch(batch),
        "items": [recon_service.public_item(i) for i in items],
    }


@router.post("/reconciliation/{batch_id}/close")
async def admin_close_reconciliation(
    batch_id: int,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        batch = await recon_service.close_batch(db, admin, batch_id)
    except recon_service.ReconciliationError as exc:
        _fail(exc)
    return {"batch": recon_service.public_batch(batch)}


# --------------------------------------------------------------------------- #
# CSV exports (administrator scope)
# --------------------------------------------------------------------------- #
def _csv_response(iterator, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iterator,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/exports/cashback.csv")
async def export_cashback(_admin: AuthUser = Depends(require_admin)):
    return _csv_response(export_service.cashback_csv(None), "cashback-all.csv")


@router.get("/exports/partner-commissions.csv")
async def export_commissions(_admin: AuthUser = Depends(require_admin)):
    return _csv_response(
        export_service.partner_commissions_csv(), "partner-commissions-all.csv"
    )


@router.get("/exports/audit.csv")
async def export_audit(_admin: AuthUser = Depends(require_admin)):
    return _csv_response(export_service.audit_csv(), "audit-log.csv")


@router.get("/exports/reconciliation.csv")
async def export_reconciliation(
    batch_id: int | None = None,
    _admin: AuthUser = Depends(require_admin),
):
    return _csv_response(
        export_service.reconciliation_csv(batch_id), "reconciliation-exceptions.csv"
    )


# --------------------------------------------------------------------------- #
# Payout failure / retry
# --------------------------------------------------------------------------- #
@router.get("/withdrawals/{request_id}/attempts")
async def admin_payout_attempts(
    request_id: int,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    rows = await payout_service.list_attempts(db, request_id)
    return {"attempts": [payout_service.public_attempt(a) for a in rows]}


@router.post("/withdrawals/{request_id}/payout")
async def admin_initiate_payout(
    request_id: int,
    payload: PayoutInitiateRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        request, attempt, created = await payout_service.initiate(
            db, admin, request_id, payload.idempotency_key
        )
    except payout_service.PayoutError as exc:
        _fail(exc)
    return {
        "request": withdrawal_service.public_withdrawal(request),
        "attempt": payout_service.public_attempt(attempt),
        "created": created,
    }


@router.post("/withdrawals/{request_id}/fail")
async def admin_fail_payout(
    request_id: int,
    payload: PayoutFailRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        request = await payout_service.mark_failed(
            db, admin, request_id, payload.reason, payload.provider_ref
        )
    except payout_service.PayoutError as exc:
        _fail(exc)
    return {"request": withdrawal_service.public_withdrawal(request)}


@router.post("/withdrawals/{request_id}/release")
async def admin_release_failed(
    request_id: int,
    payload: PayoutReleaseRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        request = await payout_service.release_failed(db, admin, request_id, payload.note)
    except payout_service.PayoutError as exc:
        _fail(exc)
    return {"request": withdrawal_service.public_withdrawal(request)}


# --------------------------------------------------------------------------- #
# Broker webhook secret
# --------------------------------------------------------------------------- #
@router.post("/brokers/{broker_id}/webhook-secret")
async def admin_set_webhook_secret(
    broker_id: int,
    payload: WebhookSecretRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        broker = await broker_sync.set_webhook_secret(db, admin, broker_id, payload.secret)
    except broker_service.BrokerError as exc:
        _fail(exc)
    data = broker_service.public_broker(broker)
    return {"broker": data, "secret_set": bool(broker.webhook_configured)}


# --------------------------------------------------------------------------- #
# Disputes
# --------------------------------------------------------------------------- #
@router.get("/disputes")
async def admin_disputes(
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    try:
        rows = await dispute_service.list_all(db, status)
    except dispute_service.DisputeError as exc:
        _fail(exc)
    return {
        "disputes": [dispute_service.public_dispute(d) for d in rows],
        "summary": await dispute_service.summary(db),
    }


@router.post("/disputes/{dispute_id}/review")
async def admin_review_dispute(
    dispute_id: int,
    payload: DisputeReviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        row = await dispute_service.review(db, admin, dispute_id, payload.status, payload.note)
    except dispute_service.DisputeError as exc:
        _fail(exc)
    return {"dispute": dispute_service.public_dispute(row)}


# --------------------------------------------------------------------------- #
# Audit retention and archives
# --------------------------------------------------------------------------- #
@router.get("/audit/retention")
async def audit_retention_plan(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    return {"retention": await retention_service.plan(db)}


@router.post("/audit/archive")
async def audit_archive(
    payload: RetentionArchiveRequest,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        return await retention_service.archive(db, admin, dry_run=payload.dry_run)
    except retention_service.RetentionError as exc:
        _fail(exc)


@router.get("/audit/archives")
async def audit_archives(
    db: AsyncSession = Depends(get_db), _admin: AuthUser = Depends(require_admin)
):
    rows = await retention_service.list_archives(db)
    return {"archives": [retention_service.public_archive(a) for a in rows]}


@router.post("/audit/archives/{archive_id}/verify")
async def audit_archive_verify(
    archive_id: int,
    db: AsyncSession = Depends(get_db),
    admin: AuthUser = Depends(require_admin),
):
    try:
        return await retention_service.verify(db, admin, archive_id)
    except retention_service.RetentionError as exc:
        _fail(exc)


@router.get("/audit/archives/{archive_id}/download")
async def audit_archive_download(
    archive_id: int,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    try:
        row = await retention_service.get_archive(db, archive_id)
        data = retention_service.read_archive(row)
    except retention_service.RetentionError as exc:
        _fail(exc)
    return Response(
        data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{row.storage_ref.split("/")[-1]}"',
            "Cache-Control": "no-store",
        },
    )


# --------------------------------------------------------------------------- #
# Notification delivery retry (all users)
# --------------------------------------------------------------------------- #
@router.post("/notifications/dispatch")
async def admin_dispatch_notifications(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    _admin: AuthUser = Depends(require_admin),
):
    user_ids = (
        await db.execute(
            select(Notification.user_id)
            .where(
                Notification.email_status.in_(("pending", "failed"))
                | Notification.push_status.in_(("pending", "failed"))
            )
            .distinct()
            .limit(max(1, min(limit, 200)))
        )
    ).scalars().all()
    totals = {"attempted": 0, "delivered": 0, "failed": 0, "disabled": 0, "users": len(user_ids)}
    for user_id in user_ids:
        result = await delivery_service.dispatch_for_user(db, user_id, 20)
        for key in ("attempted", "delivered", "failed", "disabled"):
            totals[key] += result[key]
    return {"result": totals}
