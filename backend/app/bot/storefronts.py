import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from aiogram.types import TelegramObject

from app.bot.dispatcher import BotRuntime, build_bot
from app.bot.polling import embedded_polling
from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.core.readiness import waiting_for_release
from app.core.storefront_runtime import ScopeConnection, Storefronts, supervise


def webhook_url(settings: Settings, bot_id: int) -> str | None:
    if settings.telegram_mode == "webhook" and settings.admin_origin is not None:
        return f"{str(settings.admin_origin).rstrip('/')}/tg/webhook/{bot_id}"
    return None


class TelegramStorefronts:
    def __init__(self, registry: Storefronts) -> None:
        self.registry = registry
        self.webhooks: dict[int, tuple[BotRuntime, ScopeConnection]] = {}

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task = asyncio.create_task(supervise(self.registry, stop, self.serve))
        try:
            yield
        finally:
            stop.set()
            await task

    async def serve(self, connection: ScopeConnection, stop: asyncio.Event) -> None:
        settings = connection.settings
        while await waiting_for_release():
            try:
                await asyncio.wait_for(stop.wait(), timeout=1)
                return
            except TimeoutError:
                pass
        runtime = build_bot(settings, connection.sessions)
        bot_id = runtime.bot.id
        if settings.telegram_mode == "polling":
            await self.poll(runtime, connection.credential_version, stop)
            return
        secret = settings.telegram_webhook_secret
        target = webhook_url(settings, bot_id)
        if target is None or secret is None:
            raise ConfigurationError("An HTTPS origin is required for the storefront webhook.")
        async with runtime.bot.session:
            info = await runtime.bot.get_webhook_info()
            previous = await self.registry.managed_webhook(bot_id)
            if info.url and info.url not in {target, previous}:
                raise ConfigurationError("The storefront bot already uses a different webhook.")
            await runtime.dispatcher.emit_startup(bot=runtime.bot)
            self.webhooks[bot_id] = (runtime, connection)
            try:
                await runtime.bot.set_webhook(
                    url=target,
                    secret_token=secret.get_secret_value(),
                    allowed_updates=runtime.dispatcher.resolve_used_update_types(),
                )
                await self.registry.record_webhook(bot_id, target)
                await stop.wait()
                if not await self.registry.enabled(bot_id):
                    info = await runtime.bot.get_webhook_info()
                    if info.url == target:
                        await runtime.bot.delete_webhook(drop_pending_updates=False)
                        await self.registry.record_webhook(bot_id, None)
            finally:
                self.webhooks.pop(bot_id, None)
                await runtime.dispatcher.emit_shutdown(bot=runtime.bot)

    async def poll(self, runtime: BotRuntime, version: int, stop: asyncio.Event) -> None:
        bot_id = runtime.bot.id

        async def enabled_only(
            handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
            event: TelegramObject,
            data: dict[str, Any],
        ) -> Any:
            if await self.registry.enabled_version(bot_id) == version:
                return await handler(event, data)
            return None

        runtime.dispatcher.update.outer_middleware(enabled_only)
        previous = await self.registry.managed_webhook(bot_id)
        if previous:
            async with runtime.bot.session:
                info = await runtime.bot.get_webhook_info()
                if info.url == previous:
                    await runtime.bot.delete_webhook(drop_pending_updates=False)
                await self.registry.record_webhook(bot_id, None)
        async with embedded_polling(runtime) as task:
            cancelled = asyncio.create_task(stop.wait())
            try:
                await asyncio.wait((task, cancelled), return_when=asyncio.FIRST_COMPLETED)
            finally:
                cancelled.cancel()
                await asyncio.gather(cancelled, return_exceptions=True)
