from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperation
from app.jobs.queue import database_now, enqueue

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SCHEDULED_FOR = "scheduled_for"


@dataclass(frozen=True, slots=True)
class PeriodicJob:
    key: str
    job_type: str
    interval: timedelta
    payload: dict[str, JsonValue] = field(default_factory=dict)
    daily_timezone: ZoneInfo | None = None
    delay: timedelta = timedelta()

    def __post_init__(self) -> None:
        if not self.key.strip() or len(self.key) > 100 or self.interval < timedelta(seconds=1):
            raise InvalidOperation("Invalid periodic job key or interval.")
        if self.daily_timezone is not None and self.interval != timedelta(days=1):
            raise InvalidOperation("A timezone requires a daily interval.")
        if not timedelta() <= self.delay < self.interval:
            raise InvalidOperation("A periodic delay must be shorter than its interval.")


async def schedule_due(session: AsyncSession, schedules: Iterable[PeriodicJob]) -> None:
    now = await database_now(session)
    for definition in sorted(schedules, key=lambda item: item.key):
        zone = definition.daily_timezone
        payload = definition.payload
        if zone is None:
            slot = _EPOCH + ((now - _EPOCH) // definition.interval) * definition.interval
        else:
            slot = datetime.combine(now.astimezone(zone).date(), time.min, zone).astimezone(UTC)
            payload = {**payload, SCHEDULED_FOR: slot.isoformat()}
        await enqueue(
            session,
            definition.job_type,
            payload,
            run_at=slot + definition.delay,
            dedupe_key=f"periodic:{definition.key}:{slot.isoformat()}",
        )
