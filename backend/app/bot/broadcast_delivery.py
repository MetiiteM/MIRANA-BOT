import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import DATABASE_ERRORS
from app.services import broadcast

logger = logging.getLogger(__name__)


async def run(
    bot: Bot,
    sessions: async_sessionmaker[AsyncSession],
    stop: asyncio.Event,
) -> None:
    while not stop.is_set():
        sent = False
        try:
            async with sessions.begin() as db:
                delivery = await broadcast.reserve(db)
            if delivery is not None:
                await deliver(bot, sessions, delivery)
                sent = True
        except DATABASE_ERRORS as error:
            logger.warning("Broadcast database operation failed (%s)", type(error).__name__)
        if not sent:
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.2)
            except TimeoutError:
                pass


async def deliver(
    bot: Bot,
    sessions: async_sessionmaker[AsyncSession],
    delivery: broadcast.Delivery,
) -> None:
    status: broadcast.DeliveryStatus = "sent"
    retry, failure = 0, None
    try:
        async with asyncio.timeout(12):
            await bot.send_message(delivery.telegram_id, delivery.text, parse_mode=None)
    except TelegramRetryAfter as error:
        status, retry = "retry", error.retry_after
    except TelegramForbiddenError:
        status, failure = "failed", "blocked"
    except TelegramBadRequest:
        status, failure = "failed", "rejected"
    except Exception:
        # Telegram has no send idempotency key. A timeout might follow delivery.
        status, failure = "uncertain", "delivery_unknown"
    async with sessions.begin() as db:
        await broadcast.complete(db, delivery, status, retry_after=retry, failure=failure)
