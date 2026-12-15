from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from typing import Literal

from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.callbacks import CallbackKind, CallbackSigner
from app.core.config import Settings
from app.core.security import SecretBox
from app.services import defaults, telegram_admin
from app.services.bot_content import Audience, MenuItem, MenuTree, TextCatalog, clip_text, load_menu
from app.services.bot_users import BotUser
from app.services.settings import SettingsStore

type ButtonStyle = Literal["primary", "success", "danger"]
_TITLED = frozenset(
    {
        "welcome",
        "main_menu",
        "profile",
        "language_select",
        "guide",
        "rules",
        "support",
        "choose_plan",
        "choose_plan_families",
        "plan_family_details",
        "plan_family_mixed",
        "plan_family_empty",
        "no_plans",
        "choose_location",
        "order_quote",
        "named_quote",
        "config_name_prompt",
        "config_name_invalid",
        "discounted_quote",
        "discount_prompt",
        "discount_invalid",
        "quote_add_days",
        "quote_add_traffic",
        "services_list",
        "services_empty",
        "service_summary",
        "named_service",
        "service_link_prompt",
        "service_link_invalid",
        "service_link_not_found",
        "service_link_unavailable",
        "service_link_success",
        "service_link_existing",
        "subscription_link",
        "config_link",
        "confirm_delete",
        "confirm_trial",
        "referral_share",
        "wallet_summary",
        "wallet_history_list",
        "wallet_history_empty",
        "wallet_insufficient",
        "wallet_confirm",
        "wallet_confirm_funded",
        "wallet_confirm_short",
        "wallet_pay_done",
        "topup_amount",
        "payment_instructions",
        "payment_open_empty",
        "payment_waiting_review",
        "payment_receipt_invalid",
        "support_home",
        "support_write",
        "support_saved",
        "support_thread",
    }
)


@dataclass(frozen=True, slots=True)
class BotContext:
    user: BotUser
    audience: Audience
    via_callback: bool = False
    menu_parent_id: int | None = None


def _is_unchanged(error: TelegramBadRequest) -> bool:
    return "message is not modified" in error.message.casefold()


def _is_edit_gone(error: TelegramBadRequest) -> bool:
    reason = error.message.casefold()
    return any(
        fragment in reason for fragment in ("message to edit not found", "message can't be edited")
    )


async def delete_quietly(message: Message) -> None:
    try:
        await message.delete()
    except TelegramBadRequest:
        pass


def _has_copy_action(message: Message) -> bool:
    markup = message.reply_markup
    if markup is None:
        return False
    return any(btn.copy_text is not None for row in markup.inline_keyboard for btn in row)


class BotViews:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], signer: CallbackSigner, settings: Settings
    ) -> None:
        self.sessions = sessions
        self.signer = signer
        self.texts = TextCatalog(sessions)
        self.cipher = SecretBox(settings)
        self.development = settings.app_environment == "development"
        self._active_menus: dict[tuple[int, int], int] = {}

    def _track_menu(self, message: Message, message_id: int) -> None:
        if message.bot is None:
            return
        if len(self._active_menus) >= 4096:
            self._active_menus.pop(next(iter(self._active_menus)), None)
        self._active_menus[(message.bot.id, message.chat.id)] = message_id

    async def _replace_menu(self, message: Message, sent_id: int) -> None:
        if message.bot is None:
            return
        key = (message.bot.id, message.chat.id)
        prev_id = self._active_menus.get(key)
        self._track_menu(message, sent_id)
        if prev_id is None or prev_id == sent_id:
            return
        try:
            await message.bot.delete_message(message.chat.id, prev_id)
        except TelegramBadRequest:
            try:
                await message.bot.edit_message_reply_markup(
                    chat_id=message.chat.id, message_id=prev_id, reply_markup=None
                )
            except TelegramBadRequest:
                pass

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
        *,
        heading: str = "",
        edit_message_id: int | None = None,
    ) -> None:
        if heading:
            body = await self.texts.render(key, ctx.user.language, values, html=False)
            text = f"<b>{escape(heading)}</b>\n\n{escape(clip_text(body, 3968))}"
        else:
            text = await self.texts.render(key, ctx.user.language, values)
        if not heading and key in _TITLED:
            heading, separator, body = text.partition("\n")
            text = f"<b>{heading}</b>{separator}{body}"
        if rows is None and ctx.via_callback:
            rows = [await self.back_button(message, ctx)]
        await self.present(
            message, ctx, text, rows, parse_mode=ParseMode.HTML, edit_message_id=edit_message_id
        )

    async def present(
        self,
        message: Message,
        ctx: BotContext,
        text: str,
        rows: list[list[InlineKeyboardButton]] | None,
        *,
        parse_mode: ParseMode | None = None,
        edit_message_id: int | None = None,
    ) -> None:
        markup = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
        if edit_message_id is not None and message.bot:
            try:
                await message.bot.edit_message_text(
                    text,
                    chat_id=message.chat.id,
                    message_id=edit_message_id,
                    parse_mode=parse_mode,
                    reply_markup=markup,
                )
                self._track_menu(message, edit_message_id)
                return
            except TelegramBadRequest as error:
                if _is_unchanged(error):
                    self._track_menu(message, edit_message_id)
                    return
                if not _is_edit_gone(error):
                    raise
        bot_message = message.bot and message.from_user and message.from_user.id == message.bot.id
        if ctx.via_callback and bot_message:
            try:
                if message.text is not None:
                    await message.edit_text(text, parse_mode=parse_mode, reply_markup=markup)
                    self._track_menu(message, message.message_id)
                    return
                if not _has_copy_action(message):
                    # Removing a media message's controls also claims this transition.
                    # Telegram rejects repeated removal as unchanged.
                    await message.edit_reply_markup(reply_markup=None)
            except TelegramBadRequest as error:
                if _is_unchanged(error):
                    return
                if not _is_edit_gone(error):
                    raise
        sent = await message.answer(text, parse_mode=parse_mode, reply_markup=markup)
        if sent is not None:
            await self._replace_menu(message, sent.message_id)

    async def back_button(
        self,
        message: Message,
        ctx: BotContext,
        parent_id: int | None = None,
    ) -> list[InlineKeyboardButton]:
        label = await self.texts.render("back", ctx.user.language, html=False)
        parent_id = parent_id if parent_id is not None else ctx.menu_parent_id
        callback = (
            self.sign(message, ctx, "m", str(parent_id))
            if parent_id is not None
            else self.sign(message, ctx, "c", "h")
        )
        return [
            InlineKeyboardButton(
                text=clip_text(label, 64),
                callback_data=callback,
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
        visible = {child.id for child in tree.children(node.id, ctx.audience)}
        trial_available: bool | None = None
        referral_available: bool | None = None
        for group in tree.button_rows(node.id):
            buttons = []
            for child in group:
                label = child.button_label(ctx.user.language)
                if child.id not in visible or not label:
                    continue
                if child.action == "trial":
                    if trial_available is None:
                        async with self.sessions() as session:
                            trial_available = (
                                await SettingsStore().get(session, defaults.TRIAL_PLAN_ID)
                                is not None
                            )
                    if not trial_available:
                        continue
                if child.action == "referral":
                    if referral_available is None:
                        async with self.sessions() as session:
                            program = await SettingsStore().get(session, defaults.REFERRAL_PROGRAM)
                        referral_available = program.kind != "off"
                    if not referral_available:
                        continue
                if child.kind == "url":
                    url = child.url()
                    if url:
                        buttons.append(InlineKeyboardButton(text=label, url=url))
                elif (
                    child.kind == "submenu"
                    or (child.kind == "page" and child.page_key())
                    or (child.kind == "action" and child.action in actions)
                ):
                    buttons.append(
                        InlineKeyboardButton(
                            text=label,
                            callback_data=self.sign(message, ctx, "m", str(child.id)),
                            style="primary"
                            if child.key == "buy" and child.action == "buy"
                            else None,
                        )
                    )
            if buttons:
                rows.append(buttons)
        if node.parent_id is not None:
            rows.append(await self.back_button(message, ctx, node.parent_id))
        elif message.bot is not None:
            async with self.sessions() as session:
                owner = await telegram_admin.has_linked_owner(session, ctx.user.telegram_id)
            if owner and (username := (await message.bot.me()).username):
                label = await self.texts.render("ta_owner_entry", ctx.user.language, html=False)
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=clip_text(label, 64), url=f"https://t.me/{username}?start=manage"
                        )
                    ]
                )
        if welcome:
            await self.send(message, ctx, "welcome", {"name": ctx.user.name}, rows)
        elif node.parent_id is None or not node.label(ctx.user.language):
            await self.send(message, ctx, "main_menu", rows=rows)
        else:
            await self.present(message, ctx, node.label(ctx.user.language), rows)
