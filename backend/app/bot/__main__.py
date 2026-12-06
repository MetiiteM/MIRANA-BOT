import asyncio
from contextlib import AsyncExitStack

from aiogram.exceptions import TelegramAPIError

from app.bot.dispatcher import build_bot
from app.bot.polling import check_polling, poll_updates
from app.bot.storefronts import TelegramStorefronts
from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import ConfigurationError
from app.core.logging import configure_logging
from app.core.readiness import mark_ready
from app.core.storefront_runtime import Storefronts


async def poll(settings: Settings) -> None:
    if settings.telegram_mode != "polling":
        raise ConfigurationError("Set TELEGRAM_MODE=polling on the development bot host.")
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    registry = Storefronts(settings, sessions)
    try:
        runtime = build_bot(settings, sessions)
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(runtime.bot.session)
            await check_polling(runtime)
            if settings.app_encryption_key is not None:
                await stack.enter_async_context(TelegramStorefronts(registry).running())
            await mark_ready()
            await poll_updates(runtime)
    finally:
        await registry.close()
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
