import asyncio
from datetime import UTC, datetime
from typing import Annotated, Literal

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.deps import DB, Active, signed_in
from app.bot.dispatcher import make_session
from app.bot.storefronts import webhook_url
from app.core.config import Settings
from app.core.db import DATABASE_ERRORS
from app.core.errors import ConfigurationError, SecretDecryptionError
from app.core.security import SecretBox
from app.core.storefront_runtime import Storefronts
from app.models import Storefront
from app.services import storefront_health, storefronts

type TransportHealth = Literal[
    "unconfigured",
    "disabled",
    "unreachable",
    "polling",
    "missing",
    "mismatch",
    "healthy",
    "degraded",
]
_HEALTH_ERRORS = DATABASE_ERRORS + (ConfigurationError, SecretDecryptionError)

router = APIRouter(tags=["admin storefronts"], dependencies=[Depends(signed_in)])


class StorefrontOut(BaseModel):
    bot_id: int
    label: str
    username: str
    telegram_name: str | None
    owner_telegram_id: int | None
    enabled: bool
    created_at: datetime


class BotHealth(BaseModel):
    bot_id: int | None
    label: str | None
    enabled: bool
    transport: TransportHealth = "unreachable"
    pending_updates: int | None = None
    webhook_error_at: datetime | None = None
    queue: storefront_health.QueueHealth | None = None
    panels: list[storefront_health.PanelHealth] | None = None
    checked_at: datetime


async def _transport(result: BotHealth, settings: Settings) -> None:
    token = settings.telegram_bot_token
    if not result.enabled:
        result.transport = "disabled"
        return
    if token is None or result.bot_id is None:
        result.transport = "unconfigured"
        return
    bot = Bot(token.get_secret_value(), session=make_session(settings))
    try:
        async with asyncio.timeout(5), bot.session:
            info = await bot.get_webhook_info(request_timeout=4)
    except (TelegramAPIError, OSError, TimeoutError):
        return
    result.pending_updates = info.pending_update_count
    if settings.telegram_mode == "polling":
        result.transport = "mismatch" if info.url else "polling"
        return
    if result.label is None:
        origin = str(settings.admin_origin).rstrip("/") if settings.admin_origin else ""
        expected = f"{origin}/tg/webhook" if origin else None
    else:
        expected = webhook_url(settings, result.bot_id)
    result.webhook_error_at = info.last_error_date
    if not info.url:
        result.transport = "missing"
    elif info.url != expected:
        result.transport = "mismatch"
    elif info.last_error_date and (result.checked_at - info.last_error_date).total_seconds() < 600:
        result.transport = "degraded"
    else:
        result.transport = "healthy"


async def _health(result: BotHealth, db: AsyncSession, settings: Settings) -> BotHealth:
    try:
        async with asyncio.timeout(5):
            result.queue, result.panels = await storefront_health.metrics(db)
    except DATABASE_ERRORS:
        pass
    await _transport(result, settings)
    return result


async def _scoped_health(registry: Storefronts, row: Storefront) -> BotHealth:
    result = BotHealth(
        bot_id=row.bot_id,
        label=row.label,
        enabled=row.enabled,
        checked_at=datetime.now(UTC),
        transport="unreachable" if row.enabled else "disabled",
    )
    try:
        async with asyncio.timeout(5):
            connection = await registry.resolve(row.bot_id, version=row.credential_version)
    except _HEALTH_ERRORS:
        return result
    if connection is None:
        return result
    async with connection.sessions() as db:
        return await _health(result, db, connection.settings)


class StorefrontAdd(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    token: SecretStr = Field(min_length=31, max_length=128)
    preset: storefronts.Preset = "standard"
    owner_telegram_id: Annotated[int, Field(gt=0, le=2**52 - 1)] | None = None


class StorefrontStatus(BaseModel):
    enabled: bool


class StorefrontIdentity(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    telegram_name: str | None = Field(default=None, min_length=1, max_length=64)
    owner_telegram_id: Annotated[int, Field(gt=0, le=2**52 - 1)] | None = None
    token: SecretStr | None = Field(default=None, min_length=31, max_length=128)


def _primary(db: DB, ctx: Active) -> None:
    if ctx.role_key != "owner" or db.info.get("storefront") is not None:
        raise HTTPException(403, "The installation owner manages storefronts from the main bot.")


def _out(row: Storefront) -> StorefrontOut:
    return StorefrontOut(
        bot_id=row.bot_id,
        label=row.label,
        username=row.username,
        telegram_name=row.telegram_name,
        owner_telegram_id=row.owner_telegram_id,
        enabled=row.enabled,
        created_at=row.created_at,
    )


@router.get("/storefronts")
async def list_storefronts(db: DB, ctx: Active) -> list[StorefrontOut]:
    _primary(db, ctx)
    return [_out(row) for row in await storefronts.list_bots(db)]


@router.get("/storefronts/health")
async def health(request: Request, db: DB, ctx: Active) -> list[BotHealth]:
    _primary(db, ctx)
    registry: Storefronts = request.app.state.storefronts
    settings: Settings = request.app.state.settings
    rows = await storefronts.list_bots(db)
    primary = BotHealth(
        bot_id=storefronts.token_id(settings.telegram_bot_token),
        label=None,
        enabled=True,
        checked_at=datetime.now(UTC),
    )
    return list(
        await asyncio.gather(
            _health(primary, db, settings), *(_scoped_health(registry, row) for row in rows)
        )
    )


@router.post("/storefronts", status_code=201)
async def add_storefront(
    request: Request,
    data: StorefrontAdd,
    db: DB,
    ctx: Active,
) -> StorefrontOut:
    _primary(db, ctx)
    settings: Settings = request.app.state.settings
    bot_id = storefronts.token_id(data.token)
    if not bot_id or bot_id == storefronts.token_id(settings.telegram_bot_token):
        raise HTTPException(400, "storefront_bad_token")
    if await db.get(Storefront, bot_id) is not None:
        raise HTTPException(409, "storefront_duplicate")
    bot = Bot(data.token.get_secret_value(), session=make_session(settings))
    try:
        async with bot.session:
            identity = await bot.get_me(request_timeout=10)
    except (OSError, TimeoutError, TelegramAPIError):
        raise HTTPException(400, "storefront_token_unverified") from None
    if identity.id != bot_id or not identity.is_bot or not identity.username:
        raise HTTPException(400, "storefront_token_unverified")
    return _out(
        await storefronts.create(
            db,
            settings,
            actor=ctx.actor,
            token=data.token,
            username=identity.username,
            label=data.label,
            preset=data.preset,
            owner_telegram_id=data.owner_telegram_id,
            telegram_name=identity.first_name,
        )
    )


@router.put("/storefronts/{bot_id}/identity")
async def set_storefront_identity(
    request: Request,
    bot_id: Annotated[int, Path(gt=0, le=9_007_199_254_740_991)],
    data: StorefrontIdentity,
    db: DB,
    ctx: Active,
) -> StorefrontOut:
    _primary(db, ctx)
    row = await db.get(Storefront, bot_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Storefront not found.")
    label = data.label.strip()
    telegram_name = data.telegram_name.strip() if data.telegram_name is not None else None
    if (
        not label
        or not label.isprintable()
        or (telegram_name is not None and not telegram_name.isprintable())
    ):
        raise HTTPException(400, "storefront_invalid_name")
    if data.token is not None and storefronts.token_id(data.token) != bot_id:
        raise HTTPException(400, "storefront_replacement_token")
    settings: Settings = request.app.state.settings
    username, effective_name = row.username, row.telegram_name
    rename = telegram_name is not None and telegram_name != row.telegram_name
    if data.token is not None or rename:
        token = data.token or SecretBox(settings).decrypt(row.token_enc)
        bot = Bot(token.get_secret_value(), session=make_session(settings))
        try:
            async with bot.session:
                identity = await bot.get_me(request_timeout=10)
                if identity.id != bot_id or not identity.is_bot or not identity.username:
                    raise HTTPException(400, "storefront_replacement_token")
                username, effective_name = identity.username, identity.first_name
                if rename:
                    if not await bot.set_my_name(name=telegram_name, request_timeout=10):
                        raise HTTPException(400, "storefront_identity_unverified")
                    effective_name = telegram_name
        except (OSError, TimeoutError, TelegramAPIError):
            raise HTTPException(400, "storefront_identity_unverified") from None
    await storefronts.update_identity(
        db,
        settings,
        row,
        actor=ctx.actor,
        label=label,
        telegram_name=effective_name,
        owner_telegram_id=data.owner_telegram_id,
        token=data.token,
        username=username,
    )
    return _out(row)


@router.patch("/storefronts/{bot_id}")
async def set_storefront_status(
    request: Request,
    bot_id: Annotated[int, Path(gt=0, le=9_007_199_254_740_991)],
    data: StorefrontStatus,
    db: DB,
    ctx: Active,
) -> StorefrontOut:
    _primary(db, ctx)
    if data.enabled:
        row = await db.get(Storefront, bot_id, with_for_update=True)
        if row is None:
            raise HTTPException(404, "Storefront not found.")
        if not row.enabled:
            settings: Settings = request.app.state.settings
            target = webhook_url(settings, bot_id)
            if settings.telegram_mode == "webhook" and target is None:
                raise HTTPException(503, "storefront_webhook_origin")
            token = SecretBox(settings).decrypt(row.token_enc)
            if storefronts.token_id(token) != bot_id or bot_id == storefronts.token_id(
                settings.telegram_bot_token
            ):
                raise HTTPException(400, "storefront_bad_token")
            bot = Bot(token.get_secret_value(), session=make_session(settings))
            try:
                async with bot.session:
                    existing = await bot.get_webhook_info(request_timeout=10)
            except (OSError, TimeoutError, TelegramAPIError):
                raise HTTPException(400, "storefront_token_unverified") from None
            if existing.url and existing.url not in {target, row.managed_webhook}:
                raise HTTPException(409, "storefront_webhook_conflict")
    return _out(await storefronts.configure(db, bot_id, actor=ctx.actor, enabled=data.enabled))
