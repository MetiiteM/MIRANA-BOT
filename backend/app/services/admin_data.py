from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict, InvalidOperation, NotFound
from app.jobs import queue
from app.models import AuditLog, Job, Order, Panel, Payment, Service, User, WalletEntry
from app.payments.card_to_card import REVIEW_STATES
from app.schemas.admin import Dashboard, UserUpdate, WalletAdjustment
from app.services import admin_auth, audit, ledger, provisioning, subscriptions

_AUDIT_DIGEST = str.maketrans("0123456789abcdef", "abcdefghijklmnop")


async def dashboard(db: AsyncSession) -> Dashboard:
    row = (
        await db.execute(
            select(
                select(func.count()).select_from(User).scalar_subquery(),
                select(func.count())
                .select_from(Service)
                .where(Service.status == "active")
                .scalar_subquery(),
                select(func.count()).select_from(Order).scalar_subquery(),
                select(func.count())
                .select_from(Payment)
                .where(Payment.status.in_(REVIEW_STATES))
                .scalar_subquery(),
                select(
                    func.coalesce(func.sum(func.coalesce(Payment.unique_amount, Payment.amount)), 0)
                )
                .where(Payment.kind == "order", Payment.status.in_(("approved", "auto_approved")))
                .scalar_subquery(),
                select(func.count())
                .select_from(Job)
                .where(Job.status == "dead_letter")
                .scalar_subquery(),
            )
        )
    ).one()
    statuses = await db.execute(select(Panel.status, func.count()).group_by(Panel.status))
    return Dashboard(
        users=row[0],
        active_services=row[1],
        orders=row[2],
        pending_reviews=row[3],
        paid_order_rial=int(row[4]),
        dead_letter_jobs=row[5],
        panels={status: count for status, count in statuses},
    )


async def update_user(
    db: AsyncSession, user_id: int, change: UserUpdate, actor: audit.Actor
) -> User:
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise NotFound("User not found.")
    before: dict[str, JsonValue] = {
        "status": user.status,
        "trust_level": user.trust_level,
        "admin_note": user.admin_note,
    }
    if change.status is not None:
        user.status = change.status
    if change.trust_level is not None:
        user.trust_level = change.trust_level
    if "admin_note" in change.model_fields_set:
        user.admin_note = change.admin_note
    after: dict[str, JsonValue] = {
        "status": user.status,
        "trust_level": user.trust_level,
        "admin_note": user.admin_note,
    }
    if before != after:
        await audit.log(
            db,
            actor=actor,
            action="user.update",
            entity="user",
            entity_id=user.id,
            before=before,
            after=after,
        )
    return user


async def adjust_wallet(
    db: AsyncSession,
    user_id: int,
    change: WalletAdjustment,
    actor: audit.Actor,
) -> WalletEntry:
    if not change.amount or not change.reason.strip():
        raise InvalidOperation("A nonzero adjustment and reason are required.")
    key = f"admin-wallet:{user_id}:{change.key}"
    await lock_key(db, "wallet", key)
    prior = await db.scalar(select(WalletEntry).where(WalletEntry.idempotency_key == key))
    fingerprint = admin_auth.digest(change.reason.strip()).translate(_AUDIT_DIGEST)
    reference = admin_auth.digest(key).translate(_AUDIT_DIGEST)
    if prior is not None:
        saved = await db.scalar(
            select(AuditLog.after["reason_fingerprint"].as_string())
            .where(
                AuditLog.action == "wallet.adjust",
                AuditLog.after["request_ref"].as_string() == reference,
            )
            .limit(1)
        )
        if saved != fingerprint:
            raise IdempotencyConflict("This adjustment key was used with a different reason.")
    movement = ledger.credit if change.amount > 0 else ledger.debit
    result = await movement(
        db,
        user_id,
        abs(change.amount),
        reason="admin_adjustment",
        idempotency_key=key,
    )
    if prior is None:
        await audit.log(
            db,
            actor=actor,
            action="wallet.adjust",
            entity="user",
            entity_id=user_id,
            after={
                "entry_id": result.id,
                "amount": change.amount,
                "reason": change.reason.strip(),
                "reason_fingerprint": fingerprint,
                "request_ref": reference,
            },
        )
    return result


async def delete_service(db: AsyncSession, service_id: int, actor: audit.Actor) -> None:
    service = await db.get(Service, service_id)
    if service is None:
        raise NotFound("Service not found.")
    # An already queued deletion can be rechecked after a terminal failure.
    now = await queue.database_now(db)
    key = f"admin-service-delete:{service_id}:{int(now.timestamp())}"
    if await subscriptions.request_delete_for_user(db, service.user_id, service.id, key):
        await audit.log(
            db,
            actor=actor,
            action="service.deletion_requested",
            entity="service",
            entity_id=service_id,
        )


async def sync_panel(db: AsyncSession, panel_id: int, actor: audit.Actor) -> int:
    if await db.get(Panel, panel_id) is None:
        raise NotFound("Panel not found.")
    now = await queue.database_now(db)
    key = f"admin-sync:{panel_id}:{int(now.timestamp()) // 60}"
    job = await queue.enqueue(
        db, provisioning.SYNC, {"panel_id": panel_id}, dedupe_key=key, max_attempts=2
    )
    await audit.log(
        db,
        actor=actor,
        action="panel.sync_requested",
        entity="panel",
        entity_id=panel_id,
        after={"job_id": job.id},
    )
    return job.id


async def retry_job(db: AsyncSession, job_id: int, actor: audit.Actor) -> Job:
    job = await db.get(Job, job_id, with_for_update=True, populate_existing=True)
    if job is None:
        raise NotFound("Job not found.")
    if job.status == "pending":
        return job
    safe = {"commerce.sync", "commerce.notify", "payments.notice", "payments.review"}
    if job.status != "dead_letter" or job.type not in safe:
        raise InvalidOperation("This job requires workflow-specific recovery.")
    job.status, job.attempts, job.last_error = "pending", 0, None
    job.run_at = await queue.database_now(db)
    await audit.log(db, actor=actor, action="job.retry", entity="job", entity_id=job.id)
    return job
