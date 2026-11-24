from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperation
from app.jobs.queue import database_now, enqueue

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class PeriodicJob:
    key: str
    job_type: str
    interval: timedelta
    payload: dict[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.key.strip() or len(self.key) > 100 or self.interval < timedelta(seconds=1):
            raise InvalidOperation("Invalid periodic job key or interval.")


async def schedule_due(session: AsyncSession, schedules: Iterable[PeriodicJob]) -> None:
    now = await database_now(session)
    for definition in sorted(schedules, key=lambda item: item.key):
        slot = _EPOCH + ((now - _EPOCH) // definition.interval) * definition.interval
        await enqueue(
            session,
            definition.job_type,
            definition.payload,
            run_at=slot,
            dedupe_key=f"periodic:{definition.key}:{slot.isoformat()}",
        )
