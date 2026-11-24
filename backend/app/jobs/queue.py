import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import DateTime, func, select, type_coerce
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import IdempotencyConflict, InvalidOperation
from app.models import Job


@dataclass(frozen=True, slots=True)
class Claim:
    job_id: int
    token: UUID


async def database_now(session: AsyncSession) -> datetime:
    timestamp = type_coerce(func.clock_timestamp(), DateTime(timezone=True))
    return (await session.execute(select(timestamp))).scalar_one()


async def enqueue(
    session: AsyncSession,
    job_type: str,
    payload: dict[str, JsonValue],
    *,
    run_at: datetime | None = None,
    dedupe_key: str | None = None,
    max_attempts: int = 5,
) -> Job:
    if not job_type.strip() or len(job_type) > 100 or not 1 <= max_attempts <= 100:
        raise InvalidOperation("Invalid job type or attempt limit.")
    if dedupe_key is not None and (not dedupe_key.strip() or len(dedupe_key) > 190):
        raise InvalidOperation("Invalid job deduplication key.")
    if run_at is not None and run_at.utcoffset() is None:
        raise InvalidOperation("Job timestamps must include a timezone.")

    statement = (
        insert(Job)
        .values(
            type=job_type,
            payload=payload,
            run_at=run_at.astimezone(UTC) if run_at else func.clock_timestamp(),
            dedupe_key=dedupe_key,
            max_attempts=max_attempts,
        )
        .on_conflict_do_nothing(index_elements=[Job.dedupe_key])
        .returning(Job)
    )
    job = await session.scalar(statement)
    if job is not None:
        return job

    existing = (await session.execute(select(Job).where(Job.dedupe_key == dedupe_key))).scalar_one()
    if (existing.type, existing.payload, existing.max_attempts) != (
        job_type,
        payload,
        max_attempts,
    ):
        raise IdempotencyConflict("The job key belongs to a different operation.")
    return existing


def retry_delay(attempt: int) -> timedelta:
    seconds = min(900, 10 * 2 ** min(8, max(0, attempt - 1)))
    return timedelta(seconds=seconds)


def _clear_lease(job: Job) -> None:
    job.locked_by = None
    job.locked_until = None
    job.lease_token = None


def _retry(job: Job, error_code: str, now: datetime) -> None:
    _clear_lease(job)
    job.last_error = error_code
    if job.attempts >= job.max_attempts:
        job.status = "dead_letter"
    else:
        job.status = "pending"
        job.run_at = now + retry_delay(job.attempts)


async def recover_expired(session: AsyncSession, now: datetime, *, limit: int = 50) -> int:
    expired = await session.scalars(
        select(Job)
        .where(Job.status == "running", Job.locked_until <= now)
        .order_by(Job.locked_until, Job.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    jobs = expired.all()
    for job in jobs:
        _retry(job, "lease_expired", now)
    await session.flush()
    return len(jobs)


async def claim(
    session: AsyncSession,
    worker: str,
    job_types: Collection[str],
    *,
    lease: timedelta = timedelta(seconds=30),
) -> Claim | None:
    if not worker.strip() or len(worker) > 128 or lease <= timedelta():
        raise InvalidOperation("Invalid worker identity or lease interval.")
    now = await database_now(session)
    await recover_expired(session, now)
    if not job_types:
        return None
    job = await session.scalar(
        select(Job)
        .where(
            Job.status == "pending",
            Job.run_at <= now,
            Job.attempts < Job.max_attempts,
            Job.type.in_(job_types),
        )
        .order_by(Job.run_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if job is None:
        return None
    token = uuid4()
    job.status = "running"
    job.attempts += 1
    job.locked_by = worker
    job.locked_until = now + lease
    job.lease_token = token
    await session.flush()
    return Claim(job.id, token)


async def lock_claim(
    session: AsyncSession, claimed: Claim, *, require_current: bool = True
) -> Job | None:
    statement = (
        select(Job)
        .where(
            Job.id == claimed.job_id,
            Job.status == "running",
            Job.lease_token == claimed.token,
        )
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if require_current:
        statement = statement.where(Job.locked_until > func.clock_timestamp())
    return await session.scalar(statement)


def complete(job: Job) -> None:
    """Complete a job whose claim is locked by the current transaction."""
    _clear_lease(job)
    job.last_error = None
    job.status = "completed"


async def record_failure(session: AsyncSession, claimed: Claim, error_code: str) -> bool:
    job = await lock_claim(session, claimed, require_current=False)
    if job is None:
        return False
    code = (
        error_code if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,99}", error_code) else "handler_error"
    )
    _retry(job, code, await database_now(session))
    await session.flush()
    return True
