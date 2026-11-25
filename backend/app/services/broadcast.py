from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from sqlalchemy import Select, and_, exists, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict, InvalidOperation, NotFound
from app.jobs import queue
from app.models import (
    Broadcast,
    BroadcastClock,
    BroadcastTarget,
    Job,
    Location,
    Plan,
    Service,
    User,
)
from app.services import audit
from app.services.provisioning import payload_id

PREPARE = "broadcast.prepare"
GLOBAL_INTERVAL = timedelta(milliseconds=67)
CHAT_INTERVAL = timedelta(seconds=1)
LEASE = timedelta(minutes=2)
MAX_ATTEMPTS = 5

type Segment = Literal["all", "expiring", "expired", "inactive", "plan", "location"]
type DeliveryStatus = Literal["sent", "failed", "uncertain", "retry"]


@dataclass(frozen=True, slots=True)
class Delivery:
    campaign_id: int
    user_id: int
    telegram_id: int
    text: str
    attempt: int


def audience(segment: Segment, value: int | None, now: datetime) -> Select[int]:
    if segment in {"expiring", "inactive"} and (value is None or not 1 <= value <= 365):
        raise InvalidOperation("Choose between 1 and 365 days.")
    users = select(User.id).where(User.status == "active")
    if segment == "all":
        return users
    if segment == "inactive":
        return users.where(
            func.coalesce(User.last_seen_at, User.created_at) < now - timedelta(days=value or 30)
        )
    services = select(Service.id).where(Service.user_id == User.id)
    if segment == "expiring":
        services = services.where(
            Service.status == "active",
            Service.expires_at > now,
            Service.expires_at <= now + timedelta(days=value or 7),
        )
    elif segment == "expired":
        services = services.where(
            or_(
                Service.status == "expired",
                and_(Service.status == "active", Service.expires_at <= now),
            )
        )
    elif segment == "plan":
        services = services.where(
            Service.status == "active", Service.plan_snapshot["plan_id"].as_string() == str(value)
        )
    else:
        services = services.where(Service.status == "active", Service.location_id == value)
    return users.where(services.exists())


async def schedule(
    db: AsyncSession,
    *,
    segment: Segment,
    value: int | None,
    run_at: datetime,
    body: str,
    request_key: str,
    actor: audit.Actor,
) -> Broadcast:
    content = body.strip()
    if (
        not 1 <= len(content) <= 3500
        or "\x00" in content
        or run_at.utcoffset() is None
        or actor.id is None
    ):
        raise InvalidOperation("Invalid broadcast text, time or administrator.")
    audience(segment, value, run_at)
    if segment in {"all", "expired"} and value is not None:
        raise InvalidOperation("This broadcast segment has no filter.")
    if segment == "plan" and (value is None or await db.get(Plan, value) is None):
        raise InvalidOperation("Choose an existing plan.")
    if segment == "location" and (value is None or await db.get(Location, value) is None):
        raise InvalidOperation("Choose an existing location.")
    await lock_key(db, "broadcast-key", request_key)
    run_at = run_at.astimezone(UTC)
    existing = await db.scalar(select(Broadcast).where(Broadcast.request_key == request_key))
    if existing is not None:
        if (
            existing.admin_id,
            existing.body,
            existing.segment,
            existing.filter_value,
            existing.run_at,
        ) != (
            actor.id,
            content,
            segment,
            value,
            run_at,
        ):
            raise IdempotencyConflict("The broadcast key belongs to a different request.")
        return existing
    campaign = Broadcast(
        admin_id=actor.id,
        body=content,
        segment=segment,
        filter_value=value,
        run_at=run_at,
        request_key=request_key,
    )
    db.add(campaign)
    await db.flush()
    await queue.enqueue(
        db,
        PREPARE,
        {"broadcast_id": campaign.id},
        run_at=run_at,
        dedupe_key=f"broadcast:{campaign.id}",
    )
    await audit.log(
        db,
        actor=actor,
        action="broadcast.schedule",
        entity="broadcast",
        entity_id=campaign.id,
        after={"segment": segment, "scheduled_at": run_at.isoformat()},
    )
    return campaign


async def _lock(db: AsyncSession) -> None:
    await lock_key(db, "broadcast", "delivery")


async def prepare(db: AsyncSession, job: Job) -> None:
    await _lock(db)
    campaign = await db.get(Broadcast, payload_id(job, "broadcast_id"))
    if campaign is None or campaign.status != "scheduled":
        return
    now = await queue.database_now(db)
    users = audience(cast(Segment, campaign.segment), campaign.filter_value, now).subquery()
    await db.execute(
        insert(BroadcastTarget)
        .from_select(
            ["broadcast_id", "user_id", "run_at"],
            select(literal(campaign.id), users.c.id, literal(now)),
        )
        .on_conflict_do_nothing()
    )
    campaign.status = "sending"
    await _finalize(db, campaign.id)


async def cancel(db: AsyncSession, campaign_id: int, actor: audit.Actor) -> Broadcast:
    await _lock(db)
    campaign = await db.get(Broadcast, campaign_id)
    if campaign is None:
        raise NotFound("Broadcast not found.")
    if campaign.status in {"scheduled", "sending"}:
        campaign.status = "cancelled"
        await db.execute(
            update(BroadcastTarget)
            .where(BroadcastTarget.broadcast_id == campaign_id, BroadcastTarget.status == "pending")
            .values(status="cancelled")
        )
        await audit.log(
            db, actor=actor, action="broadcast.cancel", entity="broadcast", entity_id=campaign_id
        )
    return campaign


async def _finalize(db: AsyncSession, campaign_id: int) -> None:
    await db.flush()
    remaining = select(BroadcastTarget.user_id).where(
        BroadcastTarget.broadcast_id == campaign_id,
        BroadcastTarget.status.in_(("pending", "sending")),
    )
    await db.execute(
        update(Broadcast)
        .where(
            Broadcast.id == campaign_id,
            Broadcast.status == "sending",
            ~exists(remaining),
        )
        .values(status="completed")
    )


async def reserve(db: AsyncSession) -> Delivery | None:
    await _lock(db)
    now = await queue.database_now(db)
    stale = list(
        await db.scalars(
            update(BroadcastTarget)
            .where(BroadcastTarget.status == "sending", BroadcastTarget.attempted_at <= now - LEASE)
            .values(status="uncertain", failure="interrupted")
            .returning(BroadcastTarget.broadcast_id)
        )
    )
    for campaign_id in set(stale):
        await _finalize(db, campaign_id)
    clock = await db.get(BroadcastClock, 1)
    if clock is not None and clock.next_at > now:
        return None
    recent = aliased(BroadcastTarget)
    row = (
        await db.execute(
            select(BroadcastTarget, Broadcast, User)
            .join(Broadcast, Broadcast.id == BroadcastTarget.broadcast_id)
            .join(User, User.id == BroadcastTarget.user_id)
            .where(
                BroadcastTarget.status == "pending",
                BroadcastTarget.run_at <= now,
                Broadcast.status == "sending",
                ~exists(
                    select(recent.user_id).where(
                        recent.user_id == BroadcastTarget.user_id,
                        recent.attempted_at > now - CHAT_INTERVAL,
                    )
                ),
            )
            .order_by(BroadcastTarget.run_at, BroadcastTarget.broadcast_id, BroadcastTarget.user_id)
            .limit(1)
        )
    ).one_or_none()
    if row is None:
        return None
    target, campaign, user = row
    if user.status != "active":
        target.status, target.failure = "failed", "blocked"
        await _finalize(db, campaign.id)
        return None
    if clock is None:
        db.add(BroadcastClock(id=1, next_at=now + GLOBAL_INTERVAL))
    else:
        clock.next_at = now + GLOBAL_INTERVAL
    target.status, target.attempted_at = "sending", now
    target.attempts += 1
    return Delivery(campaign.id, user.id, user.telegram_id, campaign.body, target.attempts)


async def complete(
    db: AsyncSession,
    delivery: Delivery,
    status: DeliveryStatus,
    *,
    retry_after: int = 0,
    failure: str | None = None,
) -> None:
    await _lock(db)
    target = await db.get(BroadcastTarget, (delivery.campaign_id, delivery.user_id))
    if target is None or target.status != "sending" or target.attempts != delivery.attempt:
        return
    if status == "retry":
        now = await queue.database_now(db)
        retry_at = now + timedelta(seconds=max(1, retry_after))
        clock = await db.get(BroadcastClock, 1)
        if clock is not None:
            clock.next_at = max(clock.next_at, retry_at)
        campaign = await db.get_one(Broadcast, delivery.campaign_id)
        if campaign.status == "cancelled":
            target.status, target.failure = "cancelled", None
        elif target.attempts < MAX_ATTEMPTS:
            target.status, target.run_at = "pending", retry_at
        else:
            target.status, target.failure = "failed", "rate_limit"
    else:
        target.status, target.failure = status, failure
    await _finalize(db, delivery.campaign_id)
