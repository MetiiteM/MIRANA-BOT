import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters.command import CommandObject
from aiogram.types import (
    CallbackQuery,
    ChatMemberAdministrator,
    ChatMemberMember,
    ChatMemberOwner,
    ChatMemberRestricted,
    InlineKeyboardButton,
    Message,
    TelegramObject,
    Update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.support import SupportInput
from app.bot.views import BotContext, BotViews
from app.core.errors import InvalidOperation
from app.core.logging import correlation_id
from app.jobs import queue
from app.services import defaults, referrals
from app.services.bot_content import Audience, clip_text
from app.services.bot_users import upsert_user
from app.services.settings import SettingsStore

type Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]
type BotEvent = Message | CallbackQuery


@dataclass(slots=True)
class Bucket:
    updated: float
    tokens: float
    notice_after: float = 0
    language: defaults.Language = "fa"


class Throttle:
    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._buckets: OrderedDict[int, Bucket] = OrderedDict()

    def take(self, user_id: int) -> tuple[bool, bool]:
        now = self._clock()
        bucket = self._buckets.pop(user_id, Bucket(now, 5))
        self._buckets[user_id] = bucket
        if len(self._buckets) > 4096:
            self._buckets.popitem(last=False)
        bucket.tokens = min(5, bucket.tokens + max(0, now - bucket.updated))
        bucket.updated = now
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return True, False
        if now >= bucket.notice_after:
            bucket.notice_after = now + 5
            return False, True
        return False, False

    def remember_language(self, user_id: int, language: defaults.Language) -> None:
        if bucket := self._buckets.get(user_id):
            bucket.language = language

    def language(self, user_id: int) -> defaults.Language:
        return self._buckets[user_id].language


class CorrelateUpdates(BaseMiddleware):
    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        if not isinstance(event, Update):
            return await handler(event, data)
        context = correlation_id.set(correlation_id.get() or f"telegram-{event.update_id}")
        try:
            return await handler(event, data)
        finally:
            correlation_id.reset(context)


def private_message(event: BotEvent) -> Message | None:
    message = event.message if isinstance(event, CallbackQuery) else event
    return (
        message if isinstance(message, Message) and message.chat.type == ChatType.PRIVATE else None
    )


async def notify(event: BotEvent, text: str) -> None:
    if isinstance(event, CallbackQuery):
        await event.answer(clip_text(text, 200), show_alert=True)
    else:
        await event.answer(text, parse_mode=None)


def channel_ids(values: list[str]) -> list[str | int]:
    if len(values) > 10:
        raise InvalidOperation("The channel membership settings contain too many entries.")
    ids: list[str | int] = []
    for value in values:
        if re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{4,31}", value):
            ids.append(value)
        elif re.fullmatch(r"-[1-9][0-9]{0,14}", value):
            ids.append(int(value))
        else:
            raise InvalidOperation("Invalid required Telegram channel setting.")
    return list(dict.fromkeys(ids))


async def missing_channels(bot: Bot, user_id: int, channels: list[str | int]) -> list[str | int]:
    missing: list[str | int] = []
    for channel in channels:
        member = await bot.get_chat_member(channel, user_id, request_timeout=5)
        if not (
            isinstance(member, ChatMemberOwner | ChatMemberAdministrator | ChatMemberMember)
            or isinstance(member, ChatMemberRestricted)
            and member.is_member
        ):
            missing.append(channel)
    return missing


class BotGate(BaseMiddleware):
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], views: BotViews, throttle: Throttle
    ) -> None:
        self._sessions = sessions
        self._views = views
        self._settings = SettingsStore()
        self._throttle = throttle

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        if not isinstance(event, (Message, CallbackQuery)):
            return None
        message = private_message(event)
        sender = event.from_user
        if message is None or sender is None or sender.is_bot or sender.id <= 0:
            return None
        allowed, warn = self._throttle.take(sender.id)
        if not allowed:
            if warn:
                text = await self._views.texts.render(
                    "rate_limited", self._throttle.language(sender.id), html=False
                )
                await notify(event, text)
            return None

        async with self._sessions.begin() as session:
            language = await self._settings.get(session, defaults.DEFAULT_LANGUAGE)
            command = data.get("command")
            referrer = (
                await referrals.inviter(session, sender.id, command.args)
                if isinstance(command, CommandObject)
                and command.command == "start"
                and command.args
                else None
            )
            user = await upsert_user(
                session,
                telegram_id=sender.id,
                name=sender.full_name,
                username=sender.username,
                default_language=language,
                referrer_id=referrer,
            )
            maintenance = await self._settings.get(session, defaults.MAINTENANCE_MODE)
            automatic = await self._settings.get(session, defaults.AUTO_MAINTENANCE)
            flags = await self._settings.get(session, defaults.BOT_FEATURE_FLAGS)
            channels = await self._settings.get(session, defaults.FORCE_JOIN)
            campaigns = await self._settings.get(session, defaults.JOIN_CAMPAIGNS)
            active = []
            if campaigns:
                now = await queue.database_now(session)
                active = [
                    item.channel for item in campaigns if item.starts_at <= now < item.ends_at
                ]

        ctx = BotContext(
            user,
            Audience(user.trust, frozenset(flags)),
            via_callback=isinstance(event, CallbackQuery),
        )
        self._throttle.remember_language(sender.id, user.language)
        data["ctx"] = ctx
        auto_block = automatic and not self._support_update(event, message, ctx, data)
        if user.blocked or maintenance or auto_block:
            key = (
                "blocked"
                if user.blocked
                else "maintenance"
                if maintenance
                else "ops_maintenance_user"
            )
            await notify(event, await self._views.texts.render(key, user.language, html=False))
            return None

        if channels or active:
            if message.bot is None:
                return None
            try:
                missing = await missing_channels(
                    message.bot,
                    user.telegram_id,
                    list(dict.fromkeys([*channel_ids(channels), *channel_ids(active)])),
                )
            except (TelegramAPIError, InvalidOperation):
                await notify(
                    event, await self._views.texts.render("maintenance", user.language, html=False)
                )
                return None
            if missing:
                await self._join_prompt(event, message, ctx, missing)
                return None
        return await handler(event, data)

    def _support_update(
        self, event: BotEvent, message: Message, ctx: BotContext, data: dict[str, Any]
    ) -> bool:
        if isinstance(event, Message):
            content = event.text or ""
            command = content.split(" ", 1)[0].split("@", 1)[0]
            return command == "/support" or (
                data.get("raw_state") == SupportInput.waiting.state and not content.startswith("/")
            )
        if message.bot is None:
            return False
        target = self._views.signer.resolve(
            event.data,
            bot_id=message.bot.id,
            chat_id=message.chat.id,
            user_id=ctx.user.telegram_id,
        )
        return target is not None and target.kind == "s"

    async def _join_prompt(
        self, event: BotEvent, message: Message, ctx: BotContext, channels: list[str | int]
    ) -> None:
        if isinstance(event, CallbackQuery):
            await event.answer()
        rows = []
        for channel in channels:
            if isinstance(channel, str):
                label = await self._views.texts.render(
                    "join_channel", ctx.user.language, {"channel": channel}, html=False
                )
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=clip_text(label, 64), url=f"https://t.me/{channel[1:]}"
                        )
                    ]
                )
        check = await self._views.texts.render("join_check", ctx.user.language, html=False)
        rows.append(
            [
                InlineKeyboardButton(
                    text=clip_text(check, 64),
                    callback_data=self._views.sign(message, ctx, "j", "0"),
                )
            ]
        )
        await self._views.send(message, ctx, "join_required", rows=rows)
