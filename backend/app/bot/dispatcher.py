import ssl
from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.base import BaseSession
from aiogram.client.telegram import TelegramAPIServer
from aiohttp import ClientSession, TCPConnector
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.admin_router import create_admin_router
from app.bot.callbacks import CallbackSigner
from app.bot.handlers import create_router
from app.bot.middleware import BotGate, CorrelateUpdates, Throttle
from app.bot.storage import EventIsolation, PostgreSQLStorage
from app.bot.views import BotViews
from app.core.config import Settings
from app.core.errors import ConfigurationError


class HttpsProxySession(AiohttpSession):
    """Use aiohttp's TLS proxy support while keeping aiogram request encoding."""

    def __init__(self, proxy: str, api: TelegramAPIServer) -> None:
        super().__init__(api=api)
        self._https_proxy = proxy
        self._client: ClientSession | None = None

    async def create_session(self) -> ClientSession:
        if self._client is None or self._client.closed:
            tls = ssl.create_default_context()
            self._client = ClientSession(
                proxy=self._https_proxy, connector=TCPConnector(ssl=tls), trust_env=False
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.closed:
            await self._client.close()


@dataclass(frozen=True, slots=True)
class BotRuntime:
    bot: Bot
    dispatcher: Dispatcher


def make_session(settings: Settings) -> BaseSession:
    api = TelegramAPIServer.from_base(str(settings.telegram_api_base_url).rstrip("/"))
    proxy = settings.telegram_proxy_url.get_secret_value() if settings.telegram_proxy_url else None
    if proxy and proxy.startswith("https://"):
        return HttpsProxySession(proxy, api)
    if proxy and proxy.startswith("socks5h://"):
        proxy = "socks5://" + proxy.removeprefix("socks5h://")
    return AiohttpSession(api=api, proxy=proxy)


def build_bot(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    *,
    session: BaseSession | None = None,
    throttle: Throttle | None = None,
) -> BotRuntime:
    if settings.telegram_bot_token is None:
        raise ConfigurationError("Set TELEGRAM_BOT_TOKEN before starting the bot.")
    signer = CallbackSigner(settings)
    views = BotViews(sessions, signer, settings)
    bot = Bot(
        settings.telegram_bot_token.get_secret_value(), session=session or make_session(settings)
    )
    dispatcher = Dispatcher(
        storage=PostgreSQLStorage(sessions), events_isolation=EventIsolation(), views=views
    )
    dispatcher.update.outer_middleware(CorrelateUpdates())
    dispatcher.include_router(
        create_admin_router(sessions, signer, throttle or Throttle(), settings)
    )
    router = create_router()
    gate = BotGate(sessions, views, throttle or Throttle())
    router.message.middleware(gate)
    router.callback_query.middleware(gate)
    dispatcher.include_router(router)
    return BotRuntime(bot, dispatcher)
