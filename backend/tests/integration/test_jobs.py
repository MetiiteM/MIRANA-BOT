import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.jobs import queue, worker
from app.jobs.schedules import PeriodicJob, schedule_due
from app.jobs.worker import execute_claim
from app.models import Job, User
from app.services import topic_reports

Sessions = async_sessionmaker[AsyncSession]
pytestmark = pytest.mark.asyncio


async def claim(sessions: Sessions, worker: str = "worker") -> queue.Claim | None:
    async with sessions.begin() as session:
        return await queue.claim(session, worker, {"synthetic"})


async def test_skip_locked_gives_distinct_jobs(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        first = await queue.enqueue(session, "synthetic", {})
        second = await queue.enqueue(session, "synthetic", {})
    async with sessions.begin() as session:
        a = await queue.claim(session, "a", {"synthetic"})
        b = await asyncio.wait_for(claim(sessions, "b"), timeout=5)
        assert a is not None and b is not None
        assert (a.job_id, b.job_id) == (first.id, second.id)


async def test_handler_error_rolls_back_backoff_and_dead_letters(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        job_id = (await queue.enqueue(session, "synthetic", {}, max_attempts=2)).id
    first = await claim(sessions)
    assert first is not None

    async def fail(session: AsyncSession, job: Job) -> None:
        session.add(User(telegram_id=200))
        await session.flush()
        raise RuntimeError("synthetic failure details")

    assert not await execute_claim(sessions, first, {"synthetic": fail})
    assert await claim(sessions) is None
    async with sessions.begin() as session:
        job = await session.get_one(Job, job_id)
        assert job.status == "pending" and job.attempts == 1
        assert job.last_error == "RuntimeError"
        now = await queue.database_now(session)
        assert timedelta() < job.run_at - now <= queue.retry_delay(1)
        assert queue.retry_delay(2) == 2 * queue.retry_delay(1)
        job.run_at = now - timedelta(seconds=1)

    second = await claim(sessions)
    assert second is not None and first.token != second.token
    assert not await execute_claim(sessions, second, {"synthetic": fail})
    async with sessions() as session:
        job = await session.get_one(Job, job_id)
        assert (job.status, job.attempts, job.lease_token) == ("dead_letter", 2, None)
        assert await session.scalar(select(func.count()).select_from(User)) == 0
    assert await claim(sessions) is None


async def test_expired_claim_can_retry_and_old_token_is_fenced(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        job_id = (await queue.enqueue(session, "synthetic", {})).id
    crashed = await claim(sessions)
    assert crashed is not None
    async with sessions.begin() as session:
        await session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                locked_until=await queue.database_now(session) - timedelta(seconds=1),
            )
        )
    assert (
        await claim(sessions) is None
    )  # Recovery schedules backoff before another worker can claim.
    async with sessions.begin() as session:
        job = await session.get_one(Job, job_id)
        assert job.status == "pending" and job.last_error == "lease_expired"
        job.run_at = await queue.database_now(session) - timedelta(seconds=1)
    replacement = await claim(sessions)
    assert replacement is not None and crashed.token != replacement.token

    async def succeed(session: AsyncSession, job: Job) -> None:
        session.add(User(telegram_id=201))

    assert not await execute_claim(sessions, crashed, {"synthetic": succeed})
    assert await execute_claim(sessions, replacement, {"synthetic": succeed})
    async with sessions() as session:
        job = await session.get_one(Job, job_id)
        assert job.status == "completed" and job.attempts == 2
        assert await session.scalar(select(func.count()).select_from(User)) == 1


async def test_running_handler_is_not_executed_twice(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        await queue.enqueue(session, "synthetic", {})
    claimed = await claim(sessions)
    assert claimed is not None
    running = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def handler(session: AsyncSession, job: Job) -> None:
        nonlocal calls
        calls += 1
        running.set()
        await release.wait()

    task = asyncio.create_task(execute_claim(sessions, claimed, {"synthetic": handler}))
    try:
        await asyncio.wait_for(running.wait(), timeout=5)
        assert not await execute_claim(sessions, claimed, {"synthetic": handler})
        assert await claim(sessions, "other") is None
    finally:
        release.set()
        assert await task
    assert calls == 1


async def test_periodic_scheduler_deduplicates_across_workers(sessions: Sessions) -> None:
    definition = PeriodicJob("synthetic", "synthetic", timedelta(days=10_000))

    async def schedule() -> None:
        async with sessions.begin() as session:
            await schedule_due(session, [definition])

    await asyncio.gather(schedule(), schedule())
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 1


async def test_busy_worker_limits_periodic_schedule_checks(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with sessions.begin() as session:
        for _ in range(3):
            await queue.enqueue(session, "synthetic", {})
    monkeypatch.setattr(worker, "create_engine", lambda settings: sessions.kw["bind"])
    ticks = iter((100.0, 102.0, 105.0))
    monkeypatch.setattr(worker, "monotonic", lambda: next(ticks))
    scheduled: list[int] = []
    completed: list[int] = []
    stop = asyncio.Event()

    async def schedule(session: AsyncSession, definitions: list[PeriodicJob]) -> None:
        scheduled.append(len(completed))

    async def handler(session: AsyncSession, job: Job) -> None:
        completed.append(job.id)
        if len(completed) == 3:
            stop.set()

    monkeypatch.setattr(worker, "schedule_due", schedule)
    await asyncio.wait_for(
        worker.run(
            Settings(),
            stop,
            {"synthetic": handler},
            [PeriodicJob("maintenance", "synthetic", timedelta(minutes=1))],
        ),
        timeout=10,
    )
    assert scheduled == [0, 2]
    assert len(completed) == 3


async def test_worker_finishes_active_job_on_stop(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with sessions.begin() as session:
        job_id = (await queue.enqueue(session, "synthetic", {})).id
    monkeypatch.setattr(worker, "create_engine", lambda settings: sessions.kw["bind"])
    stop = asyncio.Event()
    running = asyncio.Event()
    release = asyncio.Event()

    async def handler(session: AsyncSession, job: Job) -> None:
        running.set()
        await release.wait()
        session.add(User(telegram_id=301))

    task = asyncio.create_task(worker.run(Settings(), stop, {"synthetic": handler}))
    try:
        await asyncio.wait_for(running.wait(), timeout=5)
        stop.set()
        assert not task.done()
    finally:
        stop.set()
        release.set()
        await asyncio.wait_for(task, timeout=5)
    async with sessions() as session:
        job = await session.get_one(Job, job_id)
        assert job.status == "completed"
        assert await session.scalar(select(func.count()).select_from(User)) == 1


async def test_backup_delivery_does_not_block_regular_jobs(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions.begin() as session:
        backup = await queue.enqueue(session, topic_reports.DELIVER_BACKUP, {})
        regular = await queue.enqueue(session, "synthetic", {})
    monkeypatch.setattr(worker, "create_engine", lambda settings: sessions.kw["bind"])
    stop = asyncio.Event()
    uploading = asyncio.Event()
    finish_upload = asyncio.Event()
    handled = asyncio.Event()

    async def upload(session: AsyncSession, job: Job) -> None:
        uploading.set()
        await finish_upload.wait()

    async def regular_job(session: AsyncSession, job: Job) -> None:
        await uploading.wait()
        handled.set()

    task = asyncio.create_task(
        worker.run(
            Settings(), stop, {topic_reports.DELIVER_BACKUP: upload, "synthetic": regular_job}
        )
    )
    try:
        await asyncio.wait_for(handled.wait(), timeout=8)
        assert not finish_upload.is_set()
    finally:
        stop.set()
        finish_upload.set()
        await asyncio.wait_for(task, timeout=8)
    async with sessions() as session:
        assert (await session.get_one(Job, backup.id)).status == "completed"
        assert (await session.get_one(Job, regular.id)).status == "completed"
