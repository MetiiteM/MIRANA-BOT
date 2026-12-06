from datetime import datetime
from typing import Annotated

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, SecretStr

from app.api.admin.deps import DB, Active, require, signed_in
from app.bot.dispatcher import make_session
from app.bot.storefronts import webhook_url
from app.core.config import Settings
from app.core.security import SecretBox
from app.models import Storefront
from app.services import admin_auth, storefronts

router = APIRouter(tags=["admin storefronts"], dependencies=[Depends(signed_in)])
Elevated = Annotated[admin_auth.Current, Depends(require(elevated=True))]


class StorefrontOut(BaseModel):
    bot_id: int
    label: str
    username: str
    enabled: bool
    created_at: datetime


class StorefrontAdd(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    token: SecretStr = Field(min_length=31, max_length=128)
    preset: storefronts.Preset = "standard"


class StorefrontStatus(BaseModel):
    enabled: bool


def _primary(db: DB, ctx: Active) -> None:
    if ctx.role_key != "owner" or db.info.get("storefront") is not None:
        raise HTTPException(403, "The installation owner manages storefronts from the main bot.")


def _out(row: Storefront) -> StorefrontOut:
    return StorefrontOut(
        bot_id=row.bot_id,
        label=row.label,
        username=row.username,
        enabled=row.enabled,
        created_at=row.created_at,
    )


@router.get("/storefronts")
async def list_storefronts(db: DB, ctx: Active) -> list[StorefrontOut]:
    _primary(db, ctx)
    return [_out(row) for row in await storefronts.list_bots(db)]


@router.post("/storefronts", status_code=201)
async def add_storefront(
    request: Request,
    data: StorefrontAdd,
    db: DB,
    ctx: Elevated,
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
        )
    )


@router.patch("/storefronts/{bot_id}")
async def set_storefront_status(
    request: Request,
    bot_id: Annotated[int, Path(gt=0, le=9_007_199_254_740_991)],
    data: StorefrontStatus,
    db: DB,
    ctx: Elevated,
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
