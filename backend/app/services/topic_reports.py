from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import queue
from app.models import Order, ServiceEvent, WalletEntry
from app.services import defaults
from app.services.bot_content import clip_text
from app.services.settings import SettingsStore

DELIVER = "operations.topic_report"
DELIVER_BACKUP = "operations.topic_backup"
DAILY = "operations.daily_report"
TEHRAN = ZoneInfo("Asia/Tehran")
_MAX_TEXT = 240


def _clean_value(value: str | int) -> str | int:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise TypeError("Topic report values must be strings or integers.")
    if isinstance(value, str):
        return clip_text(" ".join(value.split()), _MAX_TEXT) or "—"
    return value


async def enqueue(
    db: AsyncSession,
    topic: defaults.TopicKind,
    template: str,
    event_key: str,
    *,
    job_type: str = DELIVER,
    **values: str | int,
) -> bool:
    routes = await SettingsStore().get(db, defaults.ADMIN_TOPICS)
    destination: defaults.TopicDestination | None = getattr(routes, topic)
    if destination is None:
        return False
    await queue.enqueue(
        db,
        job_type,
        {
            "topic": topic,
            "template": template,
            "chat_id": destination.chat_id,
            "thread_id": destination.thread_id,
            "values": {key: _clean_value(value) for key, value in values.items()},
        },
        dedupe_key=f"topic:{topic}:{event_key}:{destination.chat_id}:{destination.thread_id}",
    )
    return True


def preceding_day(boundary: datetime) -> tuple[datetime, datetime]:
    end_day = boundary.astimezone(TEHRAN).date()
    day = end_day - timedelta(days=1)
    return datetime.combine(day, time.min, TEHRAN), datetime.combine(end_day, time.min, TEHRAN)


async def totals(db: AsyncSession, start: datetime, end: datetime) -> dict[str, int]:
    sales = await db.execute(
        select(Order.kind, func.count(), func.sum(Order.final_amount))
        .join(ServiceEvent, (ServiceEvent.order_id == Order.id) & (ServiceEvent.kind == Order.kind))
        .where(
            ServiceEvent.created_at >= start,
            ServiceEvent.created_at < end,
            Order.status == "completed",
            Order.is_trial.is_(False),
            Order.kind.in_(("new", "renew")),
        )
        .group_by(Order.kind)
    )
    new_count, new_rial = 0, 0
    renew_count, renew_rial = 0, 0
    for kind, count, amount in sales:
        if kind == "new":
            new_count, new_rial = count, int(amount)
        else:
            renew_count, renew_rial = count, int(amount)
    topup_count, topup_rial = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(WalletEntry.delta), 0)).where(
                WalletEntry.reason == "topup",
                WalletEntry.delta > 0,
                WalletEntry.created_at >= start,
                WalletEntry.created_at < end,
            )
        )
    ).one()
    return {
        "new_count": new_count,
        "new_rial": new_rial,
        "renew_count": renew_count,
        "renew_rial": renew_rial,
        "topup_count": topup_count,
        "topup_rial": int(topup_rial),
    }
