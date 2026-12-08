import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import DATABASE_ERRORS, create_engine, create_session_factory
from app.core.errors import ConfigurationError, SecretDecryptionError
from app.models import Storefront
from app.services import storefronts

logger = logging.getLogger(__name__)
_REGISTRY_ERRORS = DATABASE_ERRORS + (ConfigurationError, SecretDecryptionError)


@dataclass(frozen=True, slots=True)
class ScopeConnection:
    settings: Settings
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    credential_version: int


class Storefronts:
    def __init__(self, settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.root = settings
        self.sessions = sessions
        self._connections: dict[int, ScopeConnection] = {}

    async def resolve(self, bot_id: int, *, version: int | None = None) -> ScopeConnection | None:
        known = self._connections.get(bot_id)
        if known is not None and (version is None or known.credential_version == version):
            return known
        async with self.sessions() as db:
            row = await db.get(Storefront, bot_id)
            if row is None:
                return None
            settings = await storefronts.configuration(db, self.root, row)
            credential_version = row.credential_version
        known = self._connections.get(bot_id)
        if known is None or known.credential_version < credential_version:
            engine = create_engine(settings)
            self._connections[bot_id] = ScopeConnection(
                settings, engine, create_session_factory(engine), credential_version
            )
            if known is not None:
                await known.engine.dispose()
        return self._connections[bot_id]

    async def enabled(self, bot_id: int) -> bool:
        return await self.enabled_version(bot_id) is not None

    async def enabled_version(self, bot_id: int) -> int | None:
        async with self.sessions() as db:
            return await db.scalar(
                select(Storefront.credential_version).where(
                    Storefront.bot_id == bot_id, Storefront.enabled.is_(True)
                )
            )

    async def enabled_ids(self) -> set[int]:
        return set(await self.enabled_versions())

    async def enabled_versions(self) -> dict[int, int]:
        async with self.sessions() as db:
            rows = await db.execute(
                select(Storefront.bot_id, Storefront.credential_version).where(
                    Storefront.enabled.is_(True)
                )
            )
            return {bot_id: version for bot_id, version in rows}

    async def managed_webhook(self, bot_id: int) -> str | None:
        async with self.sessions() as db:
            row = await db.get(Storefront, bot_id)
            return row.managed_webhook if row else None

    async def record_webhook(self, bot_id: int, target: str | None) -> None:
        async with self.sessions.begin() as db:
            row = await db.get(Storefront, bot_id, with_for_update=True)
            if row is not None:
                row.managed_webhook = target

    async def close(self) -> None:
        for connection in self._connections.values():
            await connection.engine.dispose()


Serve = Callable[[ScopeConnection, asyncio.Event], Awaitable[None]]


async def supervise(registry: Storefronts, stop: asyncio.Event, serve: Serve) -> None:
    """Reconcile independently so a failing storefront never stops the primary bot."""
    active: dict[int, tuple[int, asyncio.Event, asyncio.Task[None]]] = {}

    async def start(bot_id: int, version: int, halted: asyncio.Event) -> None:
        try:
            connection = await registry.resolve(bot_id, version=version)
            if connection is not None:
                await serve(connection, halted)
        except Exception as error:
            logger.warning("Storefront %s stopped (%s).", bot_id, type(error).__name__)

    try:
        while not stop.is_set():
            try:
                enabled = await registry.enabled_versions()
                for bot_id, (version, halted, task) in list(active.items()):
                    if enabled.get(bot_id) != version:
                        halted.set()
                    if task.done():
                        del active[bot_id]
                for bot_id in enabled.keys() - active.keys():
                    halted = asyncio.Event()
                    version = enabled[bot_id]
                    active[bot_id] = (
                        version,
                        halted,
                        asyncio.create_task(start(bot_id, version, halted)),
                    )
            except _REGISTRY_ERRORS as error:
                logger.warning("Storefront registry unavailable (%s).", type(error).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                pass
    finally:
        for _, halted, _ in active.values():
            halted.set()
        tasks = [task for _, _, task in active.values()]
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=12)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
