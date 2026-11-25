from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict, InvalidOperation, NotFound
from app.jobs import queue
from app.models import Ticket, TicketMessage, User
from app.services import audit

NOTICE = "support.reply_notice"
MAX_BODY = 2000


def message_body(value: str) -> str:
    body = value.strip()
    if not 1 <= len(body) <= MAX_BODY or "\x00" in body:
        raise InvalidOperation("Enter a nonempty support message of at most 2000 characters.")
    return body


async def telegram_user(db: AsyncSession, telegram_id: int) -> User:
    user = await db.scalar(
        select(User).where(User.telegram_id == telegram_id, User.status == "active")
    )
    if user is None:
        raise NotFound("Support account not found.")
    return user


async def get_ticket(
    db: AsyncSession, ticket_id: int, user_id: int | None = None, *, lock: bool = False
) -> Ticket:
    ticket = await db.get(Ticket, ticket_id, with_for_update=lock)
    if ticket is None or (user_id is not None and ticket.user_id != user_id):
        raise NotFound("Ticket not found.")
    return ticket


async def _prior(
    db: AsyncSession, key: str, body: str, admin_id: int | None
) -> TicketMessage | None:
    item = await db.scalar(select(TicketMessage).where(TicketMessage.request_key == key))
    if item is not None and (item.body != body or item.admin_id != admin_id):
        raise IdempotencyConflict("The request key belongs to another message.")
    return item


async def post(
    db: AsyncSession,
    *,
    body: str,
    request_key: str,
    actor: audit.Actor,
    ticket_id: int | None = None,
) -> TicketMessage:
    value = message_body(body)
    if actor.id is None or actor.kind not in {"admin", "user"}:
        raise InvalidOperation("A support participant is required.")
    admin_id = actor.id if actor.kind == "admin" else None
    user_id = actor.id if actor.kind == "user" else None
    key = f"{actor.kind}:{actor.id}:{request_key}"
    if not 1 <= len(request_key) <= 80 or not request_key.isascii():
        raise InvalidOperation("Invalid support request key.")
    await lock_key(db, "ticket-message", key)
    prior = await _prior(db, key, value, admin_id)
    if prior is not None:
        if ticket_id is not None and prior.ticket_id != ticket_id:
            raise IdempotencyConflict("The request key belongs to another ticket.")
        return prior
    if ticket_id is None:
        if user_id is None:
            raise InvalidOperation("Administrators reply to existing tickets.")
        ticket = Ticket(user_id=user_id)
        db.add(ticket)
        await db.flush()
    else:
        ticket = await get_ticket(db, ticket_id, user_id, lock=True)
        if ticket.status != "open":
            raise InvalidOperation("This ticket is closed.")
    ticket.updated_at = await queue.database_now(db)
    item = TicketMessage(ticket_id=ticket.id, body=value, admin_id=admin_id, request_key=key)
    db.add(item)
    await db.flush()
    await audit.log(
        db,
        actor=actor,
        action="ticket.open" if ticket_id is None else "ticket.message",
        entity="ticket",
        entity_id=ticket.id,
        after={"message_id": item.id},
    )
    if admin_id is not None:
        await queue.enqueue(
            db, NOTICE, {"message_id": item.id}, dedupe_key=f"ticket-reply:{item.id}"
        )
    return item


async def set_status(db: AsyncSession, ticket_id: int, status: str, actor: audit.Actor) -> Ticket:
    ticket = await get_ticket(db, ticket_id, lock=True)
    if status not in {"open", "closed"}:
        raise InvalidOperation("Invalid ticket status.")
    if status != ticket.status:
        before = ticket.status
        ticket.status = status
        ticket.updated_at = await queue.database_now(db)
        await audit.log(
            db,
            actor=actor,
            action="ticket.status",
            entity="ticket",
            entity_id=ticket.id,
            before={"status": before},
            after={"status": status},
        )
    return ticket
