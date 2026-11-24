from copy import deepcopy
from dataclasses import dataclass
from typing import cast
from uuid import UUID, uuid4

from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.models import Setting
from app.services import audit


@dataclass(frozen=True, slots=True)
class Definition[T]:
    key: str
    type_name: str
    default: T
    adapter: TypeAdapter[T]

    def validate(self, value: object) -> T:
        try:
            return self.adapter.validate_python(value, strict=True)
        except ValidationError:
            raise InvalidOperation(f"Invalid value for setting {self.key}.") from None

    def encode(self, value: object) -> JsonValue:
        return cast(JsonValue, self.adapter.dump_python(self.validate(value), mode="json"))


class SettingsStore:
    """Cache validated values and check revisions in PostgreSQL on every read."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[UUID, object, object]] = {}

    async def get[T](self, session: AsyncSession, definition: Definition[T]) -> T:
        cached = self._cache.get(definition.key)
        if cached is not None and cached[1] is definition:
            revision = await session.scalar(
                select(Setting.revision).where(Setting.key == definition.key)
            )
            if revision == cached[0]:
                return deepcopy(cast(T, cached[2]))

        result = await session.execute(
            select(Setting.revision, Setting.type, Setting.value_json).where(
                Setting.key == definition.key
            )
        )
        row = result.one_or_none()
        if row is None:
            self._cache.pop(definition.key, None)
            return deepcopy(definition.default)
        revision, type_name, value_json = row
        if type_name != definition.type_name:
            raise InvalidOperation(f"Stored type does not match setting {definition.key}.")
        value = definition.validate(value_json)
        self._cache[definition.key] = (revision, definition, value)
        return deepcopy(value)

    async def set[T](
        self,
        session: AsyncSession,
        definition: Definition[T],
        value: T,
        *,
        actor: audit.Actor,
    ) -> None:
        encoded = definition.encode(value)
        await lock_key(session, "settings", definition.key)
        previous = await session.execute(
            select(Setting.type, Setting.value_json).where(Setting.key == definition.key)
        )
        row = previous.one_or_none()
        if row is not None and row[0] != definition.type_name:
            raise InvalidOperation(f"Stored type does not match setting {definition.key}.")
        if row is not None and row[1] == encoded:
            return

        fields = {
            "value_json": encoded,
            "type": definition.type_name,
            "revision": uuid4(),
            "updated_by": actor.id if actor.kind == "admin" else None,
        }
        statement = insert(Setting).values(key=definition.key, **fields)
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[Setting.key], set_={**fields, "updated_at": func.now()}
            )
        )
        self._cache.pop(definition.key, None)
        await audit.log(
            session,
            actor=actor,
            action="setting.set",
            entity="setting",
            entity_id=definition.key,
            before=row[1] if row else None,
            after=encoded,
        )


async def seed_setting(session: AsyncSession, key: str, type_name: str, value: JsonValue) -> bool:
    await lock_key(session, "settings", key)
    statement = (
        insert(Setting)
        .values(
            key=key,
            type=type_name,
            value_json=value,
            revision=uuid4(),
        )
        .on_conflict_do_nothing(index_elements=[Setting.key])
        .returning(Setting.key)
    )
    return await session.scalar(statement) is not None
