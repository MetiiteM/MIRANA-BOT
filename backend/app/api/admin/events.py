import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import ColumnElement, and_, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.admin.deps import DB, Client, Cookie, require, signed_in
from app.api.admin.storefront_scope import scope_connection
from app.core.errors import AuthorizationError
from app.core.money import MAX_RIAL
from app.models import AuditLog
from app.services import admin_auth

router = APIRouter(dependencies=[Depends(signed_in)])
EventsRead = Annotated[
    admin_auth.Current, Depends(require("payments.review", "jobs.read", any_of=True))
]


def _event_filter(current: admin_auth.Current) -> ColumnElement[bool]:
    filters = []
    if "payments.review" in current.permissions:
        filters.append(
            and_(
                AuditLog.action == "payment.transition",
                AuditLog.after["status"].as_string() == "receipt_submitted",
            )
        )
    if "jobs.read" in current.permissions:
        filters.append(
            or_(
                and_(
                    AuditLog.action == "wallet.reconcile",
                    AuditLog.after["mismatch_count"].as_integer() > 0,
                ),
                AuditLog.action.in_(("panel.health", "panel.reconcile", "maintenance.automatic")),
                and_(
                    AuditLog.action == "order.transition",
                    AuditLog.after["status"].as_string() == "failed",
                ),
            )
        )
    if not filters:
        return false()
    return or_(*filters)


async def read_events(db: AsyncSession, current: admin_auth.Current, cursor: int) -> list[AuditLog]:
    return list(
        await db.scalars(
            select(AuditLog)
            .where(AuditLog.id > cursor, _event_filter(current))
            .order_by(AuditLog.id)
            .limit(100)
        )
    )


async def _stream(
    request: Request,
    sessions: async_sessionmaker[AsyncSession],
    cookie: str | None,
    cursor: int,
    allow_local_owner_password: bool,
) -> AsyncIterator[str]:
    yield ": connected\n\n"
    for cycle in range(15):
        if await request.is_disconnected():
            break
        try:
            async with sessions() as db:
                current = await admin_auth.current(
                    db, cookie, touch=False, allow_local_owner_password=allow_local_owner_password
                )
                if not current.permissions.intersection({"payments.review", "jobs.read"}) or (
                    db.info.get("storefront") is not None and current.role_key != "owner"
                ):
                    break
                rows = await read_events(db, current, cursor)
        except AuthorizationError:
            break
        for row in rows:
            cursor = row.id
            event = "receipt" if row.action == "payment.transition" else "alert"
            payload = json.dumps(
                {"entity": row.entity, "entity_id": row.entity_id, "at": row.at.isoformat()}
            )
            yield f"id: {row.id}\nevent: {event}\ndata: {payload}\n\n"
        if cycle and cycle % 7 == 0:
            yield ": heartbeat\n\n"
        await asyncio.sleep(2)


@router.get("/events", tags=["admin realtime"])
async def events(
    request: Request,
    db: DB,
    client: Client,
    cookie: Cookie,
    current: EventsRead,
    last_event_id: Annotated[str | None, Header(max_length=19)] = None,
) -> StreamingResponse:
    if last_event_id is not None and (
        not last_event_id.isascii()
        or not last_event_id.isdecimal()
        or int(last_event_id) > MAX_RIAL
    ):
        raise HTTPException(400, "Invalid event cursor.")
    cursor = (
        int(last_event_id)
        if last_event_id is not None
        else (await db.scalar(select(func.max(AuditLog.id)).where(_event_filter(current))) or 0)
    )
    factory: async_sessionmaker[AsyncSession] = request.app.state.admin_sessions
    scoped = await scope_connection(request)
    if scoped is not None:
        factory = scoped.sessions
    return StreamingResponse(
        _stream(request, factory, cookie, cursor, client.allow_local_owner_password),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )
