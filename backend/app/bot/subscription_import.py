from collections.abc import Mapping

from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from app.bot.commerce import CommerceView
from app.bot.service_media import compact_id
from app.services import subscription_import


class SubscriptionInput(StatesGroup):
    waiting = State()


async def prompt_subscription(view: CommerceView, state: FSMContext) -> None:
    await state.set_data({"prompt_message_id": view.message.message_id})
    await state.set_state(SubscriptionInput.waiting)
    await view.send("service_link_prompt", rows=[await view.action("back", "v:0")])


async def submit_subscription(view: CommerceView, state: FSMContext) -> None:
    prompt_id = (await state.get_data()).get("prompt_message_id")
    credential = view.message.text
    if credential is not None:
        try:
            await view.message.delete()
        except TelegramAPIError:
            # Telegram may deny message deletion after its edit window.
            pass
    rows = [await view.action("back", "v:0")]
    values: Mapping[str, str | int] | None = None
    try:
        async with view.views.sessions.begin() as session:
            result = await subscription_import.link(
                session, view.telegram_id, credential or "", view.views.cipher
            )
    except subscription_import.InvalidSubscriptionCredential:
        key = "service_link_invalid"
    except subscription_import.SubscriptionNotLinkable:
        key = "service_link_not_found"
    except subscription_import.SubscriptionLookupUnavailable:
        key = "service_link_unavailable"
    else:
        await state.clear()
        key = "service_link_success" if result.created else "service_link_existing"
        values = {"id": result.service_id}
        rows.insert(0, await view.action("service_link_open", f"s:{compact_id(result.service_id)}"))
    await view.views.send(
        view.message,
        view.ctx,
        key,
        values,
        rows,
        edit_message_id=prompt_id if type(prompt_id) is int else None,
    )
