from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from app.bot.commerce import CommerceView
from app.bot.views import BotContext, BotViews, delete_quietly
from app.core.errors import InvalidOperation
from app.models import Order
from app.services import catalog, defaults, discounts, referrals
from app.services.settings import SettingsStore


class DiscountInput(StatesGroup):
    waiting = State()


async def show_referrals(message: Message, ctx: BotContext, views: BotViews) -> None:
    if message.bot is None:
        return
    async with views.sessions.begin() as db:
        program = await SettingsStore().get(db, defaults.REFERRAL_PROGRAM)
        if program.kind == "off":
            await views.send(message, ctx, "referral_off")
            return
        token, count = await referrals.invitation(db, ctx.user.telegram_id)
    me = await message.bot.me()
    await views.send(
        message,
        ctx,
        "referral_share",
        {"link": f"https://t.me/{me.username}?start=ref_{token}", "count": count},
    )


async def prompt_discount(view: CommerceView, order_id: int, state: FSMContext) -> None:
    async with view.views.sessions() as db:
        user = await catalog.user_for(db, view.telegram_id)
        order = await db.get(Order, order_id)
    if order is None or order.user_id != user.id or order.status != "awaiting_payment":
        raise InvalidOperation("The order cannot use a discount.")
    await state.set_data(
        {"discount_order_id": order_id, "discount_message_id": view.message.message_id}
    )
    await state.set_state(DiscountInput.waiting)
    await view.discount_prompt(order_id)


async def submit_discount(view: CommerceView, state: FSMContext) -> None:
    data = await state.get_data()
    order_id = data.get("discount_order_id")
    prompt_id = data.get("discount_message_id")
    edit_id = prompt_id if type(prompt_id) is int else None
    code = view.message.text
    await delete_quietly(view.message)
    if type(order_id) is not int or code is None:
        await state.clear()
        await view.send("discount_invalid", edit_message_id=edit_id)
        return
    try:
        async with view.views.sessions.begin() as db:
            user = await catalog.user_for(db, view.telegram_id)
            order = await discounts.apply(db, user, order_id, code)
            currency = await SettingsStore().get(db, defaults.CURRENCY_DISPLAY)
    except InvalidOperation:
        await view.discount_prompt(order_id, invalid=True, edit_message_id=edit_id)
        return
    await state.clear()
    await view.quote(order, currency, edit_message_id=edit_id)
