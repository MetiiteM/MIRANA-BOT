import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ErrorEvent, InlineKeyboardButton, Message

from app.bot import config_names
from app.bot.commerce import CommerceView, _id
from app.bot.connection_guide import show_guide
from app.bot.marketing import DiscountInput, prompt_discount, show_referrals, submit_discount
from app.bot.middleware import notify, private_message
from app.bot.payments import PaymentView, ReceiptInput, accept_receipt
from app.bot.subscription_import import SubscriptionInput, prompt_subscription, submit_subscription
from app.bot.support import SupportInput, SupportView
from app.bot.views import BotContext, BotViews, delete_quietly
from app.core.errors import CommerceError, IdempotencyConflict, InvalidOperation, TrialCooldown
from app.core.logging import correlation_id
from app.services import defaults
from app.services.bot_content import clip_text, default_text
from app.services.bot_users import set_language

logger = logging.getLogger(__name__)
type Action = Callable[[Message, BotContext, BotViews, FSMContext], Awaitable[None]]
_ACTIONS: dict[str, Action] = {}


def action(name: str) -> Callable[[Action], Action]:
    def register(handler: Action) -> Action:
        if name in _ACTIONS:
            raise ValueError("Duplicate bot action registration.")
        _ACTIONS[name] = handler
        return handler

    return register


class LanguageChoice(StatesGroup):
    selecting = State()


@action("profile")
async def _profile(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await views.send(
        message, ctx, "profile", {"name": ctx.user.name, "telegram_id": ctx.user.telegram_id}
    )


@action("buy")
async def _buy(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await _commerce_action(CommerceView(message, ctx, views), "b:0")


@action("my_services")
async def _services(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await _commerce_action(CommerceView(message, ctx, views), "v:0")


@action("trial")
async def _trial(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await CommerceView(message, ctx, views).trial()


@action("wallet")
async def _wallet(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await PaymentView(message, ctx, views, state).callback("h")


@action("support")
async def _support(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await SupportView(message, ctx, views, state).home()


@action("referral")
async def _referral(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await show_referrals(message, ctx, views)


@action("language")
async def _language(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
    await state.set_state(LanguageChoice.selecting)
    rows = []
    for language in ("fa", "en"):
        label = await views.texts.render(f"language_{language}", ctx.user.language, html=False)
        rows.append(
            [
                InlineKeyboardButton(
                    text=clip_text(label, 64), callback_data=views.sign(message, ctx, "l", language)
                )
            ]
        )
    rows.append(await views.back_button(message, ctx))
    await views.send(message, ctx, "language_select", rows=rows)


async def show_home(
    message: Message, ctx: BotContext, views: BotViews, *, welcome: bool = False
) -> None:
    tree = await views.menu()
    root = tree.resolve(tree.root_id, ctx.audience) if tree.root_id is not None else None
    if root is None:
        await views.send(message, ctx, "unavailable")
        return
    await views.show_submenu(message, ctx, tree, root, frozenset(_ACTIONS), welcome=welcome)


def create_router() -> Router:
    router = Router(name="bot")

    @router.message(CommandStart())
    async def start(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
        if await state.get_state() is not None:
            await state.clear()
        await delete_quietly(message)
        await show_home(message, ctx, views, welcome=True)

    @router.message(Command("menu"))
    async def menu(message: Message, ctx: BotContext, views: BotViews, state: FSMContext) -> None:
        if await state.get_state() is not None:
            await state.clear()
        await delete_quietly(message)
        await show_home(message, ctx, views)

    @router.message(Command("reviews"))
    async def reviews(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await PaymentView(message, ctx, views, state).callback("k:0")

    @router.message(Command("support"))
    async def support_command(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await _support(message, ctx, views, state)

    @router.message(ReceiptInput.waiting, F.photo | F.document)
    async def receipt(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await accept_receipt(message, ctx, views, state)

    @router.message(DiscountInput.waiting, F.text)
    async def discount(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await submit_discount(CommerceView(message, ctx, views), state)

    @router.message(config_names.ConfigNameInput.waiting)
    async def config_name(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await config_names.submit(CommerceView(message, ctx, views), state)

    @router.message(SubscriptionInput.waiting)
    async def subscription(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await submit_subscription(CommerceView(message, ctx, views), state)

    @router.message(SupportInput.waiting)
    async def support_message(
        message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await SupportView(message, ctx, views, state).submit()

    @router.callback_query()
    async def callback(
        query: CallbackQuery, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        await handle_callback(query, ctx, views, state)

    @router.error()
    async def update_error(event: ErrorEvent) -> bool:
        context = correlation_id.set(correlation_id.get() or f"telegram-{event.update.update_id}")
        try:
            logger.warning("Bot update failed (%s)", type(event.exception).__name__)
            source = event.update.callback_query or event.update.message
            if source is not None and private_message(source) is not None:
                user = source.from_user
                language: defaults.Language = "en" if user and user.language_code == "en" else "fa"
                try:
                    await notify(source, default_text("maintenance", language))
                except TelegramAPIError as error:
                    logger.warning("Bot error notification failed (%s)", type(error).__name__)
        finally:
            correlation_id.reset(context)
        return True

    return router


async def _unavailable(query: CallbackQuery, ctx: BotContext, views: BotViews) -> None:
    await notify(query, await views.texts.render("unavailable", ctx.user.language, html=False))


async def _commerce_action(view: CommerceView, value: str) -> None:
    try:
        await view.callback(value)
    except TrialCooldown:
        await view.send("trial_cooldown", rows=[await view.action("back", "h")])
    except (CommerceError, IdempotencyConflict, InvalidOperation, ValueError):
        await view.send("unavailable", rows=[await view.action("back", "h")])


async def _ack_callback(query: CallbackQuery) -> None:
    try:
        await query.answer()
    except TelegramBadRequest as error:
        reason = error.message.casefold()
        if "query is too old" not in reason and "query_id_invalid" not in reason:
            raise


async def handle_callback(
    query: CallbackQuery, ctx: BotContext, views: BotViews, state: FSMContext
) -> None:
    message = private_message(query)
    if message is None or message.bot is None:
        return
    target = views.signer.resolve(
        query.data, bot_id=message.bot.id, chat_id=message.chat.id, user_id=ctx.user.telegram_id
    )
    if target is None:
        await _unavailable(query, ctx, views)
        return
    if await state.get_state() in {
        SubscriptionInput.waiting.state,
        config_names.ConfigNameInput.waiting.state,
    } and not (target.kind == "c" and target.value == "rn"):
        await state.clear()
    if target.kind == "s":
        await _ack_callback(query)
        await SupportView(message, ctx, views, state).callback(target.value)
        return
    if await state.get_state() in {SupportInput.waiting.state, DiscountInput.waiting.state}:
        await state.clear()
    if target.kind == "l":
        if await state.get_state() != LanguageChoice.selecting.state:
            await _unavailable(query, ctx, views)
            return
        language: defaults.Language = "en" if target.value == "en" else "fa"
        async with views.sessions.begin() as session:
            await set_language(session, ctx.user.telegram_id, language)
        await state.clear()
        await notify(query, await views.texts.render("language_saved", language, html=False))
        await show_home(message, replace(ctx, user=replace(ctx.user, language=language)), views)
        return
    if target.kind == "j":
        await _ack_callback(query)
        await show_home(message, ctx, views)
        return
    if target.kind == "c":
        await _ack_callback(query)
        if await state.get_state() == ReceiptInput.waiting.state:
            await state.clear()
        if target.value == "h":
            await show_home(message, ctx, views)
        elif target.value.startswith("g:"):
            _, parent, *app = target.value.split(":")
            if parent.isdecimal() and len(app) <= 1:
                await show_guide(message, ctx, views, int(parent), app[0] if app else "")
            else:
                await _unavailable(query, ctx, views)
        elif target.value == "i":
            await prompt_subscription(CommerceView(message, ctx, views), state)
        elif target.value.startswith(("n:", "t:", "e:")):
            await config_names.ask(CommerceView(message, ctx, views), target.value, state)
        elif target.value == "rn":
            await config_names.random_pick(CommerceView(message, ctx, views), state)
        elif target.value.startswith("k:"):
            view = CommerceView(message, ctx, views)
            try:
                await prompt_discount(view, _id(target.value[2:]), state)
            except (InvalidOperation, ValueError):
                await view.send("discount_invalid")
        else:
            await _commerce_action(CommerceView(message, ctx, views), target.value)
        return
    if target.kind == "p":
        await _ack_callback(query)
        await PaymentView(message, ctx, views, state).callback(target.value)
        return

    tree = await views.menu()
    node = tree.resolve(int(target.value), ctx.audience)
    if node is None:
        await _unavailable(query, ctx, views)
        return
    page = node.page_key() if node.kind == "page" else None
    action_handler = _ACTIONS.get(node.action or "") if node.kind == "action" else None
    if node.kind == "submenu":
        await _ack_callback(query)
        if await state.get_state() is not None:
            await state.clear()
        await views.show_submenu(message, ctx, tree, node, frozenset(_ACTIONS))
    elif page is not None and node.parent_id is not None:
        await _ack_callback(query)
        if page == "guide":
            await show_guide(message, ctx, views, node.parent_id)
        else:
            await views.send(
                message,
                ctx,
                page,
                rows=[await views.back_button(message, ctx, node.parent_id)],
                heading=node.label(ctx.user.language),
            )
    elif action_handler is not None:
        await _ack_callback(query)
        await action_handler(message, replace(ctx, menu_parent_id=node.parent_id), views, state)
    else:
        await _unavailable(query, ctx, views)
