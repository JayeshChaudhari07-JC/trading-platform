"""Audit retention and archival.

Defaults are deliberately conservative: retention is **disabled**, nothing is
deleted, and financial audit events are permanently excluded from deletion.
Enabling the policy only writes archives unless ``delete_after_archive`` is also
explicitly turned on. Every archive is hash-addressed, downloadable by an
administrator, verifiable later, and itself audited.

Archive files are written under ``AUDIT_ARCHIVE_DIR`` (gitignored) and are never
served as static files.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth import AuthUser
from app.models.modules import AuditArchive, AuditLog
from app.services.audit import get_config, record

FINANCIAL_ENTITY_TYPES = {
    "wallet_transaction",
    "withdrawal",
    "cashback_entry",
    "referral",
    "partner_commission",
    "reconciliation_batch",
    "bank_account",
}
# Audit actions that must survive regardless of entity type.
PROTECTED_ACTION_PREFIXES = ("withdrawal.", "wallet.", "cashback.", "referral.", "commission.")


class RetentionError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def public_archive(a: AuditArchive) -> dict:
    return {
        "id": a.id,
        "period_start": a.period_start.isoformat() if a.period_start else None,
        "period_end": a.period_end.isoformat() if a.period_end else None,
        "record_count": a.record_count,
        "sha256": a.sha256,
        "status": a.status,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "filename": Path(a.storage_ref).name,
    }


def _cutoff(days: int) -> datetime:
    return datetime.utcnow() - timedelta(days=max(1, int(days)))


def _eligible_query(cutoff: datetime):
    # Everything older than the cutoff is eligible for archiving; protection
    # is applied at deletion time so financial records are never removed.
    return select(AuditLog).where(AuditLog.created_at < cutoff)


async def plan(db: AsyncSession) -> dict:
    config = await get_config(db, "audit_retention")
    cutoff = _cutoff(int(config.get("retain_days") or 365))
    eligible = int(
        await db.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.created_at < cutoff,
            )
        )
        or 0
    )
    protected = int(
        await db.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.created_at < cutoff,
                (
                    AuditLog.entity_type.in_(FINANCIAL_ENTITY_TYPES)
                    | AuditLog.action.like("withdrawal.%")
                    | AuditLog.action.like("wallet.%")
                    | AuditLog.action.like("cashback.%")
                    | AuditLog.action.like("referral.%")
                    | AuditLog.action.like("commission.%")
                ),
            )
        )
        or 0
    )
    total = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)
    return {
        "config": config,
        "cutoff": cutoff.isoformat(),
        "eligible_records": eligible,
        "protected_financial_records": protected,
        "total_records": total,
        "deletion_would_occur": bool(
            config.get("enabled") and config.get("delete_after_archive")
        ),
    }


def _archive_dir() -> Path:
    directory = Path(settings.AUDIT_ARCHIVE_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


async def archive(db: AsyncSession, admin: AuthUser, dry_run: bool = True) -> dict:
    config = await get_config(db, "audit_retention")
    if not dry_run and not config.get("enabled"):
        raise RetentionError(
            "Audit retention is disabled. Enable it in configuration before archiving.", 409
        )
    cutoff = _cutoff(int(config.get("retain_days") or 365))
    rows = list(
        (
            await db.execute(_eligible_query(cutoff).order_by(AuditLog.id))
        ).scalars().all()
    )
    eligible = len(rows)
    protected = await plan(db)
    if dry_run:
        return {
            "dry_run": True,
            "would_archive": eligible,
            "protected_financial_records": protected["protected_financial_records"],
            "delete_after_archive": bool(
                config.get("enabled") and config.get("delete_after_archive")
            ),
            "cutoff": cutoff.isoformat(),
        }
    if not rows:
        return {"created": False, "archived": 0, "deleted": 0, "message": "Nothing to archive."}

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "created_at", "actor_email", "action", "entity_type", "entity_id", "detail"])
    for row in rows:
        writer.writerow([
            row.id,
            row.created_at.isoformat() if row.created_at else "",
            row.actor_email or "",
            row.action,
            row.entity_type,
            row.entity_id or "",
            json.dumps(row.detail or {}, ensure_ascii=False, sort_keys=True),
        ])
    payload = buf.getvalue().encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    filename = f"audit-{stamp}-{eligible}-{digest[:12]}.csv"
    directory = _archive_dir()
    path = directory / filename
    path.write_bytes(payload)

    batch = AuditArchive(
        created_by=admin.id,
        period_start=rows[0].created_at if rows else None,
        period_end=cutoff,
        record_count=eligible,
        sha256=digest,
        storage_ref=str(path),
        status="archived",
    )
    db.add(batch)
    await db.flush()
    deleted = 0
    if config.get("delete_after_archive"):
        # Only non-financial, non-protected events are ever removed.
        deletable_ids = [
            r.id for r in rows
            if r.entity_type not in FINANCIAL_ENTITY_TYPES
            and not r.action.startswith(PROTECTED_ACTION_PREFIXES)
        ]
        if deletable_ids:
            result = await db.execute(delete(AuditLog).where(AuditLog.id.in_(deletable_ids)))
            deleted = int(result.rowcount or 0)
    record(db, admin, "audit.archive_created", "audit_archive", batch.id,
           {"records": eligible, "deleted": deleted, "sha256": digest[:16]})
    await db.commit()
    await db.refresh(batch)
    return {
        "created": True,
        "archive": public_archive(batch),
        "archived": eligible,
        "deleted": deleted,
    }


async def list_archives(db: AsyncSession, limit: int = 100) -> list[AuditArchive]:
    return list(
        (
            await db.execute(
                select(AuditArchive).order_by(AuditArchive.id.desc()).limit(max(1, min(limit, 200)))
            )
        ).scalars().all()
    )


async def get_archive(db: AsyncSession, archive_id: int) -> AuditArchive:
    row = await db.get(AuditArchive, archive_id)
    if row is None:
        raise RetentionError("Archive not found.", 404)
    return row


def read_archive(row: AuditArchive) -> bytes:
    path = Path(row.storage_ref).resolve()
    base = _archive_dir().resolve()
    if base not in path.parents:
        raise RetentionError("Archive path is outside the configured directory.", 400)
    if not path.is_file():
        raise RetentionError("Archive file is missing.", 404)
    return path.read_bytes()


async def verify(db: AsyncSession, admin: AuthUser, archive_id: int) -> dict:
    row = await get_archive(db, archive_id)
    data = read_archive(row)
    digest = hashlib.sha256(data).hexdigest()
    valid = digest == row.sha256
    row.status = "verified" if valid else "corrupt"
    record(db, admin, "audit.archive_verified", "audit_archive", row.id,
           {"valid": valid})
    await db.commit()
    return {"id": row.id, "valid": valid, "sha256": digest, "expected": row.sha256}
