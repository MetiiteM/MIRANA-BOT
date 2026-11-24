from collections.abc import Mapping
from dataclasses import dataclass

from aiogram.enums import ParseMode
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.callbacks import CallbackKind, CallbackSigner
from app.core.config import Settings
from app.core.security import SecretBox
from app.services import defaults
from app.services.bot_content import Audience, MenuItem, MenuTree, TextCatalog, clip_text, load_menu
from app.services.bot_users import BotUser
from app.services.settings import SettingsStore


@dataclass(frozen=True, slots=True)
class BotContext:
    user: BotUser
    audience: Audience


class BotViews:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], signer: CallbackSigner, settings: Settings
    ) -> None:
        self.sessions = sessions
        self.signer = signer
        self.texts = TextCatalog(sessions)
        self.cipher = SecretBox(settings)
        self.development = settings.app_environment == "development"

    async def menu(self) -> MenuTree:
        async with self.sessions() as session:
            return await load_menu(session)

    def sign(self, message: Message, ctx: BotContext, kind: CallbackKind, value: str) -> str:
        if message.bot is None:
            raise RuntimeError("A dispatcher-bound message is required.")
        return self.signer.sign(
            kind,
            value,
            bot_id=message.bot.id,
            chat_id=message.chat.id,
            user_id=ctx.user.telegram_id,
        )

    async def send(
        self,
        message: Message,
        ctx: BotContext,
        key: str,
        values: Mapping[str, str | int] | None = None,
        rows: list[list[InlineKeyboardButton]] | None = None,
    ) -> None:
        text = await self.texts.render(key, ctx.user.language, values)
        await message.answer(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None,
        )

    async def back_button(
        self,
        message: Message,
        ctx: BotContext,
        parent_id: int,
    ) -> list[InlineKeyboardButton]:
        label = await self.texts.render("back", ctx.user.language, html=False)
        return [
            InlineKeyboardButton(
                text=clip_text(label, 64),
                callback_data=self.sign(message, ctx, "m", str(parent_id)),
            )
        ]

    async def show_submenu(
        self,
        message: Message,
        ctx: BotContext,
        tree: MenuTree,
        node: MenuItem,
        actions: frozenset[str],
        *,
        welcome: bool = False,
    ) -> None:
        rows = []
        for child in tree.children(node.id, ctx.audience):
            label = child.label(ctx.user.language)
            if not label:
                continue
            if child.action == "trial":
                async with self.sessions() as session:
                    if await SettingsStore().get(session, defaults.TRIAL_PLAN_ID) is None:
                        continue
            if child.kind == "url":
                url = child.url()
                if url:
                    rows.append([InlineKeyboardButton(text=label, url=url)])
            elif (
                child.kind == "submenu"
                or (child.kind == "page" and child.page_key())
                or (child.kind == "action" and child.action in actions)
            ):
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=label, callback_data=self.sign(message, ctx, "m", str(child.id))
                        )
                    ]
                )
        if node.parent_id is not None:
            rows.append(await self.back_button(message, ctx, node.parent_id))
        markup = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
        if welcome:
            await self.send(message, ctx, "welcome", {"name": ctx.user.name}, rows)
        elif not node.label(ctx.user.language):
            await self.send(message, ctx, "main_menu", rows=rows)
        else:
            await message.answer(
                node.label(ctx.user.language), parse_mode=None, reply_markup=markup
            )
