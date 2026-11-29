from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict
from app.services import audit
from app.services.settings import Definition, SettingsStore

Platform = Literal["android", "ios", "windows", "macos", "linux", "other"]
Link = Annotated[str, Field(min_length=9, max_length=512)]


class GuideApp(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]
    name: Annotated[str, Field(min_length=1, max_length=48)]
    platform: Platform
    description: Annotated[str, Field(min_length=1, max_length=1200)]
    description_en: Annotated[str, Field(min_length=1, max_length=1200)] | None = None
    download_url: Link
    instructions_url: Link | None = None

    @field_validator("download_url", "instructions_url")
    @classmethod
    def https_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
            raise ValueError("Use a valid HTTPS URL.")
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port == 0
        ):
            raise ValueError("Use a valid HTTPS URL.")
        return value


GuideApps = Annotated[list[GuideApp], Field(max_length=12)]


class GuideUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    previous: GuideApps
    apps: GuideApps

    @field_validator("apps")
    @classmethod
    def distinct_ids(cls, value: list[GuideApp]) -> list[GuideApp]:
        if len({entry.id for entry in value}) != len(value):
            raise ValueError("App IDs must be unique.")
        return value


CONNECT_APPS = Definition("connection_guide_apps", "array", [], TypeAdapter(GuideApps))


async def apps(db: AsyncSession) -> list[GuideApp]:
    return await SettingsStore().get(db, CONNECT_APPS)


async def save(db: AsyncSession, data: GuideUpdate, actor: audit.Actor) -> list[GuideApp]:
    await lock_key(db, "settings", CONNECT_APPS.key)
    if await apps(db) != data.previous:
        raise IdempotencyConflict("The connection guide changed while it was being edited.")
    await SettingsStore().set(db, CONNECT_APPS, data.apps, actor=actor)
    return data.apps
