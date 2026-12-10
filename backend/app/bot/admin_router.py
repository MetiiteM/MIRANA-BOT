"""Route Telegram administration independently of the customer bot."""

from contextlib import suppress
from dataclasses import dataclass

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.admin_console import Console, web_destination
from app.bot.admin_ui import Copy, Screen
from app.bot.callbacks import CallbackSigner
from app.bot.middleware import Throttle
from app.bot.payment_delivery import review_content
from app.core.config import Settings
from app.core.db import lock_key
from app.core.errors import AppError, AuthorizationError
from app.core.security import SecretBox
from app.services import defaults, release_updates, telegram_admin
from app.services.bot_content import clip_text


def _private(message: Message, user: User) -> bool:
    return message.chat.type == ChatType.PRIVATE and message.chat.id == user.id and not user.is_bot


@dataclass(slots=True)
class Page:
    screen: Screen
    access: telegram_admin.Access | None = None


class AdminRouter:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        signer: CallbackSigner,
        throttle: Throttle,
        cipher: SecretBox,
        origin: str,
    ) -> None:
        self.sessions = sessions
        self.signer = signer
        self.throttle = throttle
        self.cipher = cipher
        self.origin = origin

    async def notice(self, key: str, language: defaults.Language | None = None) -> Page:
        async with self.sessions() as db:
            copy = await Copy.load(db, language or await telegram_admin.language(db))
        return Page(Screen(copy("ta_title"), [copy(key)]))

    async def locked(self, db: AsyncSession, user: User, copy: Copy, key: str) -> Page:
        screen = Screen(copy("ta_title"), [copy(key)])
        scope = db.info.get("storefront")
        url = web_destination(self.origin, "telegram", bot_id=scope.bot_id if scope else None)
        if url and await telegram_admin.has_linked_owner(db, user.id):
            screen.url = (copy("ta_open_access_setup"), url)
        return Page(screen)

    async def deliver(
        self,
        message: Message,
        page: Page,
        bot: Bot,
        *,
        edit: bool = False,
        edit_target: int | None = None,
        url: tuple[str, str] | None = None,
    ) -> None:
        rows: list[list[InlineKeyboardButton]] = []
        url = url or page.screen.url
        if page.access:
            for row in page.screen.rows:
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=clip_text(label, 64),
                            style="primary" if action.startswith("y:") else None,
                            callback_data=self.signer.sign(
                                "a",
                                f"{page.access.generation}:{action}",
                                bot_id=bot.id,
                                chat_id=message.chat.id,
                                user_id=message.chat.id,
                            ),
                        )
                        for label, action in row
                    ]
                )
        if url:
            rows.append([InlineKeyboardButton(text=clip_text(url[0], 64), url=url[1])])
        keyboard = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
        if page.screen.receipt_id is not None and page.access is not None:
            content = None
            async with self.sessions.begin() as db:
                access = await telegram_admin.active(db, message.chat.id, bot.id)
                if (
                    access
                    and access.generation == page.access.generation
                    and access.allows("payments.read", "payments.review")
                ):
                    with suppress(AppError):
                        content = await review_content(
                            db,
                            bot,
                            self.signer,
                            self.cipher,
                            message.chat.id,
                            page.screen.receipt_id,
                            keyboard=keyboard,
                        )
            if content is not None:
                photo, caption, controls = content
                await bot.send_photo(
                    message.chat.id,
                    photo,
                    caption=caption,
                    parse_mode=None,
                    protect_content=True,
                    reply_markup=controls,
                )
                return
            keyboard = None
        if edit and message.text is None:
            with suppress(TelegramBadRequest):
                await message.edit_reply_markup(reply_markup=None)
            edit = False
        if edit_target is not None:
            try:
                await bot.edit_message_text(
                    text=page.screen.render(),
                    chat_id=message.chat.id,
                    message_id=edit_target,
                    parse_mode=ParseMode.HTML,
                    reply_markup=keyboard,
                )
                return
            except TelegramBadRequest as error:
                if "message is not modified" in error.message:
                    return
                if (
                    "message to edit not found" not in error.message
                    and "message can't be edited" not in error.message
                ):
                    raise
        if edit:
            try:
                await message.edit_text(
                    page.screen.render(), parse_mode=ParseMode.HTML, reply_markup=keyboard
                )
            except TelegramBadRequest as error:
                if "message is not modified" not in error.message:
                    raise
        else:
            await message.answer(
                page.screen.render(),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
                protect_content=True,
            )

    async def group(self, message: Message, user: User, bot: Bot) -> None:
        async with self.sessions() as db:
            copy = await Copy.load(db, await telegram_admin.language(db))
        username = (await bot.me()).username
        url = (copy("ta_open"), f"https://t.me/{username}?start=manage") if username else None
        await self.deliver(
            message, Page(Screen(copy("ta_title"), [copy("ta_private")])), bot, url=url
        )

    async def private_throttle(self, user: User) -> tuple[bool, bool]:
        allowed, notify = self.throttle.take(user.id)
        if allowed:
            return True, False
        async with self.sessions() as db:
            if await telegram_admin.has_linked_owner(db, user.id):
                return True, False
        return False, notify

    async def topic_id(self, message: Message, bot: Bot) -> None:
        user = message.from_user
        if (
            user is None
            or user.is_bot
            or message.chat.type != ChatType.SUPERGROUP
            or not message.chat.is_forum
            or not self.throttle.take(user.id)[0]
        ):
            return
        async with self.sessions() as db:
            if not await telegram_admin.has_linked_owner(db, user.id):
                return
            copy = await Copy.load(db, await telegram_admin.language(db))
        topic = message.message_thread_id if message.is_topic_message else 1
        if topic is None:
            return
        await bot.send_message(
            message.chat.id,
            copy("ta_topic_coordinates", chat_id=message.chat.id, topic_id=topic),
            message_thread_id=None if topic == 1 else topic,
            parse_mode=None,
        )

    async def open(self, message: Message, command: CommandObject, bot: Bot) -> None:
        user = message.from_user
        if user is None or user.is_bot:
            return
        args = (command.args or "").strip() if command.command == "admin" else ""
        allowed, notify = (
            await self.private_throttle(user)
            if _private(message, user)
            else self.throttle.take(user.id)
        )
        if not allowed:
            if notify and _private(message, user):
                await self.deliver(message, await self.notice("ta_rate"), bot)
            return
        if args:
            with suppress(TelegramBadRequest, TelegramForbiddenError):
                await message.delete()
        if not _private(message, user):
            await self.group(message, user, bot)
            return
        async with self.sessions.begin() as db:
            owner = bool(args) and await telegram_admin.has_linked_owner(db, user.id)
            if args and not owner and not await telegram_admin.connect(db, user.id, bot.id, args):
                copy = await Copy.load(db, await telegram_admin.language(db))
                page = await self.locked(db, user, copy, "ta_invalid")
            else:
                access = await telegram_admin.active(db, user.id, bot.id)
                copy = await Copy.load(db, await telegram_admin.language(db, access))
                if access:
                    access.discard()
                    page = Page(
                        await Console(db, copy, access, self.cipher, self.origin).home(), access
                    )
                else:
                    page = await self.locked(db, user, copy, "ta_locked")
        await self.deliver(message, page, bot)

    async def draft(self, message: Message, command: CommandObject, bot: Bot) -> None:
        user = message.from_user
        if (
            user is None
            or not _private(message, user)
            or not (await self.private_throttle(user))[0]
        ):
            return
        page = await self.action(user, bot, draft=command.args or "")
        await self.deliver(message, page, bot)

    async def setting_text(self, message: Message, bot: Bot) -> None:
        user = message.from_user
        if user is None or not _private(message, user) or message.text is None:
            raise SkipHandler
        async with self.sessions() as db:
            prompt = await telegram_admin.settings_prompt(db, user.id, bot.id)
        if prompt is None:
            raise SkipHandler
        if (await self.private_throttle(user))[0]:
            page = await self.action(
                user, bot, draft=message.text, prompt=prompt, source_id=prompt[1]
            )
            await self.deliver(message, page, bot, edit_target=prompt[1])

    async def callback(self, query: CallbackQuery, bot: Bot) -> None:
        message, user = query.message, query.from_user
        if not isinstance(message, Message) or not _private(message, user):
            await query.answer()
            return
        allowed, notify = await self.private_throttle(user)
        if notify:
            notice = await self.notice("ta_rate")
            await query.answer(clip_text(notice.screen.lines[0], 200))
        else:
            await query.answer()
        if not allowed:
            return
        target = self.signer.resolve(
            query.data, bot_id=bot.id, chat_id=message.chat.id, user_id=user.id
        )
        if target is None or target.kind != "a":
            return
        generation, _, route = target.value.partition(":")
        page = await self.action(
            user, bot, generation=generation, route=route, source_id=message.message_id
        )
        await self.deliver(message, page, bot, edit=True)

    async def action(
        self,
        user: User,
        bot: Bot,
        *,
        generation: str = "",
        route: str = "",
        draft: str | None = None,
        prompt: tuple[str, int] | None = None,
        source_id: int | None = None,
    ) -> Page:
        language = None
        try:
            async with self.sessions.begin() as db:
                if route.startswith("y:"):
                    await lock_key(db, "admin", "roles")
                access = await telegram_admin.active(db, user.id, bot.id)
                language = await telegram_admin.language(db, access)
                copy = await Copy.load(db, language)
                if prompt is not None and (
                    access is None or not access.allows("settings.read", "settings.write")
                ):
                    raise SkipHandler
                if access is None:
                    return await self.locked(db, user, copy, "ta_locked")
                if draft is None and generation != access.generation:
                    return Page(Screen(copy("ta_title"), [copy("ta_stale")]))
                if prompt is not None and access.pending() != (prompt[0], str(prompt[1])):
                    return Page(Screen(copy("ta_title"), [copy("ta_stale")]), access)
                console = Console(db, copy, access, self.cipher, self.origin)
                screen = (
                    await console.follow(route) if draft is None else await console.draft(draft)
                )
                pending = access.pending()
                if (
                    source_id is not None
                    and pending is not None
                    and pending[0].startswith(telegram_admin.SETTINGS_INPUT)
                ):
                    access.stage(pending[0], value=str(source_id))
            if screen.update_request is not None:
                await release_updates.request(*screen.update_request)
            return Page(screen, access)
        except AuthorizationError:
            return await self.notice("ta_permission_denied", language)
        except AppError:
            return await self.notice("ta_failed", language)


def create_admin_router(
    sessions: async_sessionmaker[AsyncSession],
    signer: CallbackSigner,
    throttle: Throttle,
    settings: Settings,
) -> Router:
    origin = str(settings.admin_origin).rstrip("/") if settings.admin_origin else ""
    handler = AdminRouter(sessions, signer, throttle, SecretBox(settings), origin)
    router = Router(name="telegram-admin")
    router.message.register(handler.open, Command("admin"))
    router.message.register(handler.topic_id, Command("topic_id"))
    router.message.register(handler.open, CommandStart(deep_link=True, magic=F.args == "manage"))
    router.message.register(handler.draft, Command("admin_text"))
    router.message.register(handler.setting_text, F.text, ~F.text.startswith("/"))
    router.callback_query.register(handler.callback, F.data.startswith("a."))
    return router
