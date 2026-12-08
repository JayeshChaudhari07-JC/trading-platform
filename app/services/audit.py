"""Append-only audit trail and operator-tunable module configuration."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthUser
from app.models.modules import AuditLog, ModuleConfig


def record(
    db: AsyncSession,
    actor: AuthUser | None,
    action: str,
    entity_type: str,
    entity_id: Any = None,
    detail: dict | None = None,
) -> AuditLog:
    """Stage an audit row on the caller's transaction.

    Deliberately does not commit: the audit row must land atomically with the
    action it describes. If the action rolls back, so does its log.
    """
    entry = AuditLog(
        actor_user_id=getattr(actor, "id", None),
        actor_email=getattr(actor, "email", None),
        action=action,
        entity_type=entity_type,
        entity_id=None if entity_id is None else str(entity_id),
        detail=detail or {},
    )
    db.add(entry)
    return entry


async def audit_rows(
    db: AsyncSession, *, limit: int = 100, offset: int = 0, action: str | None = None
) -> list[AuditLog]:
    query = select(AuditLog).order_by(AuditLog.id.desc())
    if action:
        query = query.where(AuditLog.action == action)
    result = await db.execute(query.offset(offset).limit(max(1, min(limit, 500))))
    return list(result.scalars().all())


# --------------------------------------------------------------------------- #
# Module configuration
# --------------------------------------------------------------------------- #
DEFAULTS: dict[str, dict] = {
    # Cashback: percentage of verified brokerage returned to the trader.
    "cashback": {"enabled": False, "rate_bps": 1000, "min_brokerage_paise": 100},
    # Referrals: reward credited to the referrer's wallet after qualification.
    "referrals": {"enabled": True, "reward_paise": 10_000, "require_first_trade": True},
    # Wallet: real-money movement stays blocked until an operator enables it.
    "wallet": {"enabled": False, "deposits_enabled": False, "transfers_enabled": False},
    # Withdrawals: limits in paise, and the payout gate.
    "withdrawals": {
        "enabled": False,
        "min_paise": 10_000,
        "max_paise": 1_000_000,
        "fee_paise": 0,
        "payouts_enabled": False,
    },
    # Partner programme: commission as a percentage of the referral reward.
    "partners": {"enabled": False, "default_commission_bps": 2000},
    # Audit retention. Disabled by default: nothing is archived or deleted until
    # an operator enables a policy after legal review. Financial audit events
    # are never eligible for deletion.
    "audit_retention": {
        "enabled": False,
        "retain_days": 365,
        "delete_after_archive": False,
        "exclude_financial": True,
    },
}


async def get_config(db: AsyncSession, key: str) -> dict:
    row = (
        await db.execute(select(ModuleConfig).where(ModuleConfig.key == key))
    ).scalar_one_or_none()
    merged = dict(DEFAULTS.get(key, {}))
    if row and isinstance(row.value, dict):
        merged.update(row.value)
    return merged


async def all_config(db: AsyncSession) -> dict[str, dict]:
    rows = (await db.execute(select(ModuleConfig))).scalars().all()
    stored = {r.key: r.value if isinstance(r.value, dict) else {} for r in rows}
    out: dict[str, dict] = {}
    for key, default in DEFAULTS.items():
        merged = dict(default)
        merged.update(stored.get(key, {}))
        out[key] = merged
    return out


async def set_config(
    db: AsyncSession, key: str, value: dict, actor: AuthUser | None = None
) -> dict:
    if key not in DEFAULTS:
        raise ValueError(f"Unknown configuration key: {key}")
    row = (
        await db.execute(select(ModuleConfig).where(ModuleConfig.key == key))
    ).scalar_one_or_none()
    merged = dict(DEFAULTS[key])
    if row and isinstance(row.value, dict):
        merged.update(row.value)
    merged.update(value or {})
    if row is None:
        row = ModuleConfig(key=key, value=merged, updated_by=getattr(actor, "id", None))
        db.add(row)
    else:
        row.value = merged
        row.updated_by = getattr(actor, "id", None)
    record(db, actor, "config.update", "module_config", key, {"value": merged})
    await db.commit()
    return merged
