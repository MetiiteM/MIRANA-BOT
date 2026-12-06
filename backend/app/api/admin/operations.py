import asyncio
from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from app.api.admin.deps import DB, require, signed_in
from app.api.admin.query import PathId, Slice, one, page
from app.api.admin.storefront_scope import current_settings
from app.core.errors import ConfigurationError
from app.jobs import queue
from app.models import AuditLog, Broadcast, BroadcastTarget, Job, Panel, Ticket, TicketMessage
from app.schemas import operations as schema
from app.schemas.admin import AuditOut, JobOut, Page
from app.services import admin_auth, audit, backups, broadcast, defaults, support
from app.services.settings import SettingsStore

router = APIRouter(dependencies=[Depends(signed_in)], tags=["admin operations"])
OperationsRead = Annotated[
    admin_auth.Current, Depends(require("dashboard.read", "jobs.read", any_of=True))
]
SupportRead = Annotated[admin_auth.Current, Depends(require("support.write"))]
BroadcastRead = Annotated[admin_auth.Current, Depends(require("broadcasts.read"))]
BroadcastWrite = Annotated[admin_auth.Current, Depends(require("broadcasts.write", elevated=True))]
BackupRead = Annotated[admin_auth.Current, Depends(require("backups.read"))]
BackupWrite = Annotated[admin_auth.Current, Depends(require("backups.write", elevated=True))]


@router.get("/operations")
async def overview(db: DB, _: OperationsRead) -> schema.OperationsOut:
    wallet = await db.scalar(
        select(AuditLog)
        .where(AuditLog.action == "wallet.reconcile")
        .order_by(AuditLog.id.desc())
        .limit(1)
    )
    reports = await db.scalars(
        select(AuditLog)
        .where(
            AuditLog.action.in_(
                (
                    "panel.reconcile",
                    "panel.health",
                    "maintenance.automatic",
                    "receipt.retention",
                    "backup.completed",
                )
            )
        )
        .order_by(AuditLog.id.desc())
        .limit(30)
    )
    pending, running, opened, campaigns = (
        await db.execute(
            select(
                select(func.count())
                .select_from(Job)
                .where(Job.status == "pending")
                .scalar_subquery(),
                select(func.count())
                .select_from(Job)
                .where(Job.status == "running")
                .scalar_subquery(),
                select(func.count())
                .select_from(Ticket)
                .where(Ticket.status == "open")
                .scalar_subquery(),
                select(func.count())
                .select_from(Broadcast)
                .where(Broadcast.status.in_(("sending", "scheduled")))
                .scalar_subquery(),
            )
        )
    ).one()
    store = SettingsStore()
    panels = await db.scalars(select(Panel).order_by(Panel.id))
    return schema.OperationsOut(
        manual_maintenance=await store.get(db, defaults.MAINTENANCE_MODE),
        automatic_maintenance=await store.get(db, defaults.AUTO_MAINTENANCE),
        queue_pending=pending,
        queue_running=running,
        open_tickets=opened,
        active_broadcasts=campaigns,
        panels=[schema.ProbeOut.model_validate(row) for row in panels],
        wallet_report=AuditOut.model_validate(wallet) if wallet is not None else None,
        recent_reports=[AuditOut.model_validate(row) for row in reports],
    )


@router.get("/tickets")
async def tickets(
    db: DB, options: Slice, _: SupportRead, status: Literal["open", "closed"] | None = None
) -> Page[schema.TicketOut]:
    query = select(Ticket)
    if status is not None:
        query = query.where(Ticket.status == status)
    return await page(db, query, Ticket.updated_at, schema.TicketOut, options)


@router.get("/tickets/{ticket_id}/messages")
async def thread(
    ticket_id: PathId, db: DB, options: Slice, _: SupportRead
) -> Page[schema.TicketMessageOut]:
    await support.get_ticket(db, ticket_id)
    return await page(
        db,
        select(TicketMessage).where(TicketMessage.ticket_id == ticket_id),
        TicketMessage.id,
        schema.TicketMessageOut,
        options,
    )


@router.post("/tickets/{ticket_id}/messages", status_code=201)
async def reply(
    ticket_id: PathId, data: schema.TicketReply, db: DB, ctx: SupportRead
) -> schema.TicketMessageOut:
    item = await support.post(
        db, body=data.body, request_key=data.key, actor=ctx.actor, ticket_id=ticket_id
    )
    return schema.TicketMessageOut.model_validate(item)


@router.patch("/tickets/{ticket_id}")
async def ticket_status(
    ticket_id: PathId, data: schema.TicketStatus, db: DB, ctx: SupportRead
) -> schema.TicketOut:
    return schema.TicketOut.model_validate(
        await support.set_status(db, ticket_id, data.status, ctx.actor)
    )


async def _counts(db: DB, items: list[schema.BroadcastOut]) -> None:
    indexed = {item.id: item.counts for item in items}
    if indexed:
        grouped = await db.execute(
            select(
                BroadcastTarget.broadcast_id,
                BroadcastTarget.status,
                func.count(),
            )
            .where(BroadcastTarget.broadcast_id.in_(indexed))
            .group_by(BroadcastTarget.broadcast_id, BroadcastTarget.status)
        )
        for broadcast_id, status, count in grouped:
            indexed[broadcast_id][status] = count


@router.get("/broadcasts")
async def campaigns(db: DB, options: Slice, _: BroadcastRead) -> Page[schema.BroadcastOut]:
    result = await page(db, select(Broadcast), Broadcast.id, schema.BroadcastOut, options)
    await _counts(db, result.items)
    return result


@router.get("/broadcasts/audience")
async def preview_audience(
    db: DB,
    _: BroadcastRead,
    segment: broadcast.Segment,
    filter_value: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> int:
    query = broadcast.audience(segment, filter_value, await queue.database_now(db))
    return int(await db.scalar(select(func.count()).select_from(query.subquery())) or 0)


@router.post("/broadcasts", status_code=201)
async def schedule(data: schema.BroadcastInput, db: DB, ctx: BroadcastWrite) -> schema.BroadcastOut:
    instant = (
        data.run_at
        if data.run_at.tzinfo is not None
        else data.run_at.replace(tzinfo=ZoneInfo("Asia/Tehran"))
    )
    row = await broadcast.schedule(
        db,
        segment=data.segment,
        value=data.filter_value,
        run_at=instant,
        body=data.body,
        request_key=data.key,
        actor=ctx.actor,
    )
    result = schema.BroadcastOut.model_validate(row)
    await _counts(db, [result])
    return result


@router.post("/broadcasts/{broadcast_id}/cancel")
async def cancel(broadcast_id: PathId, db: DB, ctx: BroadcastWrite) -> schema.BroadcastOut:
    row = await broadcast.cancel(db, broadcast_id, ctx.actor)
    result = schema.BroadcastOut.model_validate(row)
    await _counts(db, [result])
    return result


@router.get("/broadcasts/{broadcast_id}/deliveries")
async def deliveries(
    broadcast_id: PathId,
    db: DB,
    options: Slice,
    _: BroadcastRead,
    status: Literal["pending", "sending", "sent", "failed", "uncertain", "cancelled"] | None = None,
) -> Page[schema.DeliveryOut]:
    await one(db, Broadcast, broadcast_id)
    query = select(BroadcastTarget).where(BroadcastTarget.broadcast_id == broadcast_id)
    if status is not None:
        query = query.where(BroadcastTarget.status == status)
    return await page(db, query, BroadcastTarget.user_id, schema.DeliveryOut, options)


@router.get("/backups")
async def backup_list(request: Request, _: BackupRead) -> schema.BackupList:
    settings = current_settings(request)
    folder = backups.directory(settings)

    def list_archives() -> list[schema.ArchiveOut]:
        result = []
        for item in backups.archives(folder)[:100] if folder is not None else []:
            try:
                info = item.stat()
            except FileNotFoundError:
                continue
            result.append(
                schema.ArchiveOut(
                    name=item.name,
                    size=info.st_size,
                    created_at=datetime.fromtimestamp(info.st_mtime, UTC),
                )
            )
        return result

    return schema.BackupList(
        enabled=folder is not None,
        secondary=settings.backup_secondary_dir is not None,
        archives=await asyncio.to_thread(list_archives),
    )


@router.post("/backups", status_code=202)
async def trigger_backup(
    data: schema.BackupRequest, request: Request, db: DB, ctx: BackupWrite
) -> JobOut:
    settings = current_settings(request)
    if backups.directory(settings) is None:
        raise ConfigurationError("Configure a backup directory.")
    job = await queue.enqueue(
        db, backups.BACKUP, {}, dedupe_key=f"backup:{ctx.admin.id}:{data.key}"
    )
    if job.attempts == 0:
        if (
            await db.scalar(
                select(AuditLog.id).where(
                    AuditLog.action == "backup.request", AuditLog.entity_id == str(job.id)
                )
            )
            is None
        ):
            await audit.log(
                db, actor=ctx.actor, action="backup.request", entity="backup", entity_id=job.id
            )
    return JobOut.model_validate(job)
