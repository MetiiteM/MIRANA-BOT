import asyncio

from aiogram.exceptions import TelegramAPIError

from app.bot.dispatcher import build_bot
from app.bot.polling import check_polling, poll_updates
from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import ConfigurationError
from app.core.logging import configure_logging
from app.core.readiness import mark_ready


async def poll(settings: Settings) -> None:
    if settings.telegram_mode != "polling":
        raise ConfigurationError("Set TELEGRAM_MODE=polling on the development bot host.")
    engine = create_engine(settings)
    try:
        runtime = build_bot(settings, create_session_factory(engine))
        async with runtime.bot.session:
            await check_polling(runtime)
            await mark_ready()
            await poll_updates(runtime)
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
