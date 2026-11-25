import asyncio

from aiogram.exceptions import TelegramAPIError

from app.bot.dispatcher import build_bot
from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import ConfigurationError
from app.core.logging import configure_logging
from app.core.readiness import mark_ready, waiting_for_release


async def poll(settings: Settings) -> None:
    if settings.telegram_mode != "polling":
        raise ConfigurationError("Set TELEGRAM_MODE=polling on the development bot host.")
    engine = create_engine(settings)
    try:
        runtime = build_bot(settings, create_session_factory(engine))
        async with runtime.bot.session:
            webhook = await runtime.bot.get_webhook_info()
            if webhook.url:
                raise ConfigurationError(
                    "The configured bot has a Telegram webhook. Use a separate polling bot."
                )
            await mark_ready()
            while await waiting_for_release():
                await asyncio.sleep(1)
            await runtime.dispatcher.start_polling(
                runtime.bot,
                allowed_updates=runtime.dispatcher.resolve_used_update_types(),
                close_bot_session=False,
                tasks_concurrency_limit=16,
            )
    finally:
        await engine.dispose()


def main() -> None:
    settings = Settings()
    configure_logging(settings)
    try:
        asyncio.run(poll(settings))
    except ConfigurationError as error:
        raise SystemExit(str(error)) from None
    except TelegramAPIError as error:
        raise SystemExit(f"Telegram startup check failed ({type(error).__name__}).") from None


if __name__ == "__main__":
    main()
