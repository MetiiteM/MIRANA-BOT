from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, Panel


class QueueHealth(BaseModel):
    due: int
    oldest_due_seconds: int | None
    failed: int


class PanelHealth(BaseModel):
    id: int
    name: str
    state: str
    checked_at: datetime | None
    latency_ms: int | None


async def metrics(db: AsyncSession) -> tuple[QueueHealth, list[PanelHealth]]:
    now = func.now()
    due = (Job.status == "pending") & (Job.run_at <= now)
    count, age, failed = (
        await db.execute(
            select(
                func.count().filter(due),
                func.extract("epoch", now - func.min(Job.run_at).filter(due)),
                func.count().filter(Job.status == "dead_letter"),
            ).select_from(Job)
        )
    ).one()
    panels = (
        await db.execute(
            select(
                Panel.id, Panel.name, Panel.health_state, Panel.health_at, Panel.health_latency_ms
            ).order_by(Panel.name, Panel.id)
        )
    ).all()
    return (
        QueueHealth(
            due=count, oldest_due_seconds=int(age) if age is not None else None, failed=failed
        ),
        [
            PanelHealth(id=id_, name=name, state=state, checked_at=at, latency_ms=latency)
            for id_, name, state, at, latency in panels
        ],
    )
