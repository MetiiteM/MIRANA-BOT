import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseEventIsolation, BaseStorage, StorageKey
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import BotFSM

_JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


def storage_key(key: StorageKey) -> str:
    return json.dumps(
        (
            key.bot_id,
            key.chat_id,
            key.user_id,
            key.thread_id,
            key.business_connection_id,
            key.destiny,
            key.is_guest,
        ),
        separators=(",", ":"),
    )


class PostgreSQLStorage(BaseStorage):
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def set_state(self, key: StorageKey, state: str | State | None = None) -> None:
        name = state.state if isinstance(state, State) else state
        statement = insert(BotFSM).values(key=storage_key(key), state=name)
        async with self._sessions.begin() as session:
            await session.execute(
                statement.on_conflict_do_update(index_elements=[BotFSM.key], set_={"state": name})
            )

    async def get_state(self, key: StorageKey) -> str | None:
        async with self._sessions() as session:
            return await session.scalar(select(BotFSM.state).where(BotFSM.key == storage_key(key)))

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        value = _JSON_OBJECT.validate_python(dict(data), strict=True)
        statement = insert(BotFSM).values(key=storage_key(key), data=value)
        async with self._sessions.begin() as session:
            await session.execute(
                statement.on_conflict_do_update(index_elements=[BotFSM.key], set_={"data": value})
            )

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        async with self._sessions() as session:
            value = await session.scalar(select(BotFSM.data).where(BotFSM.key == storage_key(key)))
        return value if value is not None else {}

    async def update_data(self, key: StorageKey, data: Mapping[str, Any]) -> dict[str, Any]:
        value = _JSON_OBJECT.validate_python(dict(data), strict=True)
        statement = insert(BotFSM).values(key=storage_key(key), data=value)
        merged = BotFSM.data.op("||")(statement.excluded.data)
        async with self._sessions.begin() as session:
            result = await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[BotFSM.key],
                    set_={"data": merged},
                ).returning(BotFSM.data)
            )
            return result.scalar_one()

    async def close(self) -> None:
        """The web or polling entry point owns the shared database engine."""


class EventIsolation(BaseEventIsolation):
    def __init__(self) -> None:
        self._locks = tuple(asyncio.Lock() for _ in range(256))

    @asynccontextmanager
    async def lock(self, key: StorageKey) -> AsyncIterator[None]:
        async with self._locks[hash(key) % len(self._locks)]:
            yield

    async def close(self) -> None:
        """The owning dispatcher releases the in-process locks on shutdown."""
