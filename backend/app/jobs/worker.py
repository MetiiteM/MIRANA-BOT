import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import timedelta
from functools import partial
from time import monotonic
from uuid import uuid4

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot import broadcast_delivery, topic_delivery
from app.bot import support as bot_support
from app.bot.callbacks import CallbackSigner
from app.bot.dispatcher import make_session
from app.bot.notifications import TelegramDelivery
from app.bot.payment_delivery import PaymentDelivery
from app.core.config import Settings
from app.core.db import DATABASE_ERRORS, create_engine, create_session_factory, database_is_ready
from app.core.logging import configure_logging, correlation_id
from app.core.readiness import mark_ready, waiting_for_release
from app.core.security import SecretBox
from app.core.storefront_runtime import ScopeConnection, Storefronts, supervise
from app.jobs import queue
from app.jobs.schedules import PeriodicJob, schedule_due
from app.models import Job
from app.payments.base import NOTICE_JOB, REVIEW_JOB, VERIFY_JOB
from app.payments.card_to_card import expire_due
from app.payments.verification.ocr import Tesseract
from app.services import (
    admin_auth,
    backups,
    broadcast,
    ledger,
    operations,
    orders,
    provisioning,
    receipt_verification,
    referrals,
    subscriptions,
    support,
    topic_reports,
)

logger = logging.getLogger(__name__)
Handler = Callable[[AsyncSession, Job], Awaitable[None]]
PAYMENT_EXPIRY = "payments.expire"
WALLET_RECONCILE = "payments.wallet_reconcile"
_JOB_TIMEOUTS = {backups.BACKUP: 600, topic_reports.DELIVER_BACKUP: 180}
_BACKUP_JOBS = frozenset({backups.BACKUP, topic_reports.DELIVER_BACKUP})


async def _expire_payments(session: AsyncSession, job: Job) -> None:
    await expire_due(session, await queue.database_now(session))


async def execute_claim(
    sessions: async_sessionmaker[AsyncSession],
    claimed: queue.Claim,
    handlers: Mapping[str, Handler],
    *,
    timeout: float | None = None,
) -> bool:
    """Run one job and commit its DB changes together with completion.

    Handlers use the supplied transaction and leave commit or rollback to the worker.
    """
    context = correlation_id.set(f"job-{claimed.job_id}-{claimed.token}")
    try:
        try:
            async with sessions.begin() as session:
                job = await queue.lock_claim(session, claimed)
                if job is None:
                    return False
                limit = timeout if timeout is not None else _JOB_TIMEOUTS.get(job.type, 25)
                async with asyncio.timeout(limit):
                    await handlers[job.type](session, job)
                queue.complete(job)
        except Exception as error:
            code = type(error).__name__
            async with sessions.begin() as session:
                recorded = await queue.record_failure(session, claimed, code)
            if recorded:
                logger.warning("Job %s failed (%s)", claimed.job_id, code)
            return False
        return True
    finally:
        correlation_id.reset(context)


async def _run_backup_jobs(
    sessions: async_sessionmaker[AsyncSession],
    stop: asyncio.Event,
    handlers: Mapping[str, Handler],
) -> None:
    worker = str(uuid4())
    while not stop.is_set():
        try:
            async with sessions.begin() as session:
                claimed = await queue.claim(session, worker, handlers.keys())
            if claimed is not None:
                await execute_claim(sessions, claimed, handlers)
                continue
        except DATABASE_ERRORS as error:
            logger.warning("Backup worker database operation failed (%s)", type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass


async def run(
    settings: Settings,
    stop: asyncio.Event,
    handlers: Mapping[str, Handler],
    schedules: Sequence[PeriodicJob] = (),
    bot: Bot | None = None,
) -> None:
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    worker = str(uuid4())
    background_tasks: list[asyncio.Task[None]] = []
    regular_handlers = {
        kind: handler for kind, handler in handlers.items() if kind not in _BACKUP_JOBS
    }
    backup_handlers = {kind: handler for kind, handler in handlers.items() if kind in _BACKUP_JOBS}
    schedule_interval = min(
        5.0, min((job.interval.total_seconds() for job in schedules), default=5.0)
    )
    next_schedule_check = 0.0
    logger.info("Worker started.")
    ready = False
    try:
        while await waiting_for_release():
            if stop.is_set():
                return
            if settings.storefront is None and not ready and await database_is_ready(engine):
                await mark_ready()
                ready = True
            await asyncio.sleep(1)
        if bot is not None:
            background_tasks.append(
                asyncio.create_task(broadcast_delivery.run(bot, sessions, stop))
            )
        if backup_handlers:
            background_tasks.append(
                asyncio.create_task(_run_backup_jobs(sessions, stop, backup_handlers))
            )
        while not stop.is_set():
            try:
                now = monotonic()
                check_schedule = bool(schedules) and now >= next_schedule_check
                async with sessions.begin() as session:
                    if check_schedule:
                        await schedule_due(session, schedules)
                    claimed = await queue.claim(session, worker, regular_handlers.keys())
                if check_schedule:
                    next_schedule_check = now + schedule_interval
                if settings.storefront is None and not ready:
                    await mark_ready()
                    ready = True
                if claimed is not None:
                    await execute_claim(sessions, claimed, regular_handlers)
                    continue
            except DATABASE_ERRORS as error:
                logger.warning("Worker database operation failed (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=1)
            except TimeoutError:
                pass
    finally:
        try:
            if background_tasks:
                stop.set()
                await asyncio.gather(*background_tasks)
        finally:
            await engine.dispose()
        logger.info("Worker stopped.")


async def _serve(settings: Settings) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop(_: int, __: object) -> None:
        loop.call_soon_threadsafe(stop.set)

    previous = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        primary_engine = create_engine(settings)
        registry = Storefronts(settings, create_session_factory(primary_engine))

        async def serve_storefront(connection: ScopeConnection, halted: asyncio.Event) -> None:
            await _serve_jobs(connection.settings, halted)

        managed = (
            asyncio.create_task(supervise(registry, stop, serve_storefront))
            if settings.app_encryption_key is not None
            else None
        )
        try:
            await _serve_jobs(settings, stop)
        finally:
            stop.set()
            if managed is not None:
                await managed
            await registry.close()
            await primary_engine.dispose()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


async def _serve_jobs(settings: Settings, stop: asyncio.Event) -> None:
    if settings.app_encryption_key is None:
        logger.warning("Set APP_ENCRYPTION_KEY to process subscription jobs.")
        await run(settings, stop, handlers={})
        return
    cipher = SecretBox(settings)
    commerce = provisioning.Provisioning(cipher)
    verifier = receipt_verification.ReceiptVerifier(cipher, Tesseract(settings.tesseract_path))
    handlers: dict[str, Handler] = {
        orders.PROVISION: commerce.apply_order,
        subscriptions.DELETE: commerce.delete,
        provisioning.MAINTAIN: commerce.maintain,
        provisioning.SYNC: commerce.sync,
        PAYMENT_EXPIRY: _expire_payments,
        WALLET_RECONCILE: ledger.reconcile,
        admin_auth.PRUNE: admin_auth.prune_expired,
        VERIFY_JOB: verifier.verify,
        referrals.AWARD: referrals.award,
        receipt_verification.FALLBACK_JOB: receipt_verification.recover_failed,
        operations.HEALTH_WAVE: operations.health_wave,
        operations.PROBE: partial(operations.probe, cipher=cipher),
        operations.RECONCILE_WAVE: operations.reconcile_wave,
        operations.RECONCILE_SERVICE: partial(operations.reconcile_service, cipher=cipher),
        operations.RECEIPT_RETENTION: operations.purge_receipts,
        broadcast.PREPARE: broadcast.prepare,
    }
    schedules: tuple[PeriodicJob, ...] = (
        *provisioning.SCHEDULES,
        PeriodicJob("payment-expiry", PAYMENT_EXPIRY, timedelta(minutes=1)),
        PeriodicJob("wallet-reconcile", WALLET_RECONCILE, timedelta(days=1)),
        PeriodicJob("admin-prune-auth", admin_auth.PRUNE, timedelta(minutes=10)),
        PeriodicJob("panel-health", operations.HEALTH_WAVE, timedelta(minutes=2)),
        PeriodicJob("panel-reconcile", operations.RECONCILE_WAVE, timedelta(days=1)),
        PeriodicJob("receipt-retention", operations.RECEIPT_RETENTION, timedelta(minutes=10)),
        PeriodicJob(
            "receipt-verification-fallback",
            receipt_verification.FALLBACK_JOB,
            timedelta(minutes=1),
        ),
    )
    if backups.directory(settings) is not None:
        handlers[backups.BACKUP] = partial(backups.run, settings=settings)
        schedules = (
            *schedules,
            PeriodicJob("database-backup", backups.BACKUP, timedelta(days=1)),
        )
    if settings.telegram_bot_token is None:
        await run(settings, stop, handlers, schedules)
    else:
        bot = Bot(settings.telegram_bot_token.get_secret_value(), session=make_session(settings))
        handlers[subscriptions.NOTIFY] = TelegramDelivery(bot, settings, cipher).send
        payments = PaymentDelivery(bot, CallbackSigner(settings), cipher)
        handlers[NOTICE_JOB] = payments.notice
        handlers[REVIEW_JOB] = payments.review
        handlers[operations.ALERT] = partial(bot_support.send_alert, bot)
        handlers[support.NOTICE] = partial(bot_support.send_reply, bot)
        handlers[topic_reports.DELIVER] = partial(topic_delivery.send_report, bot)
        handlers[topic_reports.DELIVER_BACKUP] = partial(topic_delivery.send_backup, bot, settings)
        handlers[topic_reports.DAILY] = partial(topic_delivery.send_daily, bot)
        schedules = (
            *schedules,
            PeriodicJob(
                "daily-admin-report",
                topic_reports.DAILY,
                timedelta(days=1),
                daily_timezone=topic_reports.TEHRAN,
                delay=timedelta(minutes=1),
            ),
        )
        async with bot.session:
            await run(settings, stop, handlers, schedules, bot)


def main() -> None:
    settings = Settings()
    configure_logging(settings)
    asyncio.run(_serve(settings))


if __name__ == "__main__":
    main()
