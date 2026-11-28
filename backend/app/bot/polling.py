import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram.exceptions import TelegramAPIError

from app.bot.dispatcher import BotRuntime
from app.core.errors import ConfigurationError
from app.core.readiness import waiting_for_release

logger = logging.getLogger(__name__)


async def check_polling(runtime: BotRuntime) -> None:
    try:
        webhook = await runtime.bot.get_webhook_info()
    except TelegramAPIError as error:
        raise ConfigurationError(
            f"Telegram startup check failed ({type(error).__name__})."
        ) from None
    if webhook.url:
        raise ConfigurationError("The configured bot has a Telegram webhook.")


async def poll_updates(runtime: BotRuntime, *, started: asyncio.Event | None = None) -> None:
    while await waiting_for_release():
        await asyncio.sleep(1)
    embedded = started is not None
    if started is not None:
        started.set()
    await runtime.dispatcher.start_polling(
        runtime.bot,
        allowed_updates=runtime.dispatcher.resolve_used_update_types(),
        close_bot_session=False,
        handle_signals=not embedded,
        tasks_concurrency_limit=16,
        tasks_shutdown_timeout=5 if embedded else None,
    )


def _log_polling_failure(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        logger.error("Telegram polling stopped (%s).", type(error).__name__)


@asynccontextmanager
async def embedded_polling(runtime: BotRuntime) -> AsyncIterator[asyncio.Task[None]]:
    async with runtime.bot.session:
        await check_polling(runtime)
        started = asyncio.Event()
        task = asyncio.create_task(poll_updates(runtime, started=started), name="telegram-polling")
        task.add_done_callback(_log_polling_failure)
        try:
            yield task
        finally:
            if not task.done():
                if started.is_set():
                    await runtime.dispatcher.stop_polling()
                else:
                    task.cancel()
            await asyncio.gather(task, return_exceptions=True)
