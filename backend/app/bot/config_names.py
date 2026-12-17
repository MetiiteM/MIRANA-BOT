from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from app.bot.commerce import CommerceView, _id
from app.bot.views import delete_quietly
from app.core.config_name import CUSTOMER_LIMIT, customer_name, random_tag
from app.core.errors import (
    CommerceError,
    ConfigNameTaken,
    IdempotencyConflict,
    InvalidOperation,
    TrialCooldown,
)


class ConfigNameInput(StatesGroup):
    waiting = State()


def _back(command: str) -> str:
    prefix, _, rest = command.partition(":")
    if prefix == "e":
        return f"o:{rest}"
    return f"p:{rest.partition(':')[0]}:0" if prefix == "n" else "h"


async def _prompt(
    view: CommerceView, command: str, message_id: int, *, invalid: bool = False
) -> None:
    rows = [
        await view.action("config_name_random", "rn", style="primary"),
        await view.action("back", _back(command)),
    ]
    await view.send(
        "config_name_invalid" if invalid else "config_name_prompt",
        {"limit": CUSTOMER_LIMIT},
        rows,
        edit_message_id=message_id,
    )


async def ask(view: CommerceView, command: str, state: FSMContext) -> None:
    await state.set_data(
        {"config_name_command": command, "config_name_message": view.message.message_id}
    )
    await state.set_state(ConfigNameInput.waiting)
    await _prompt(view, command, view.message.message_id)


async def _apply_name(view: CommerceView, state: FSMContext, name: str) -> None:
    draft = await state.get_data()
    command, message_id = draft.get("config_name_command"), draft.get("config_name_message")
    if not isinstance(command, str) or type(message_id) is not int:
        await state.clear()
        await view.send("unavailable", rows=[await view.action("back", "h")])
        return
    try:
        if command.startswith("e:"):
            await view.rename_order(
                _id(command.partition(":")[2]), name, edit_message_id=message_id
            )
        else:
            await view.mutate(command, requested_name=name, edit_message_id=message_id)
    except ConfigNameTaken:
        await view.send(
            "config_name_taken",
            rows=[
                await view.action("config_name_random", "rn", style="primary"),
                await view.action("back", _back(command)),
            ],
            edit_message_id=message_id,
        )
        return
    except TrialCooldown:
        await view.send(
            "trial_cooldown", rows=[await view.action("back", "h")], edit_message_id=message_id
        )
    except (CommerceError, IdempotencyConflict, InvalidOperation, ValueError):
        await view.send(
            "unavailable",
            rows=[await view.action("back", _back(command))],
            edit_message_id=message_id,
        )
    await state.clear()


async def random_pick(view: CommerceView, state: FSMContext) -> None:
    await _apply_name(view, state, random_tag("alpha", 4))


async def submit(view: CommerceView, state: FSMContext) -> None:
    draft = await state.get_data()
    command, message_id = draft.get("config_name_command"), draft.get("config_name_message")
    raw_text = view.message.text or ""
    await delete_quietly(view.message)
    if not isinstance(command, str) or type(message_id) is not int:
        await state.clear()
        await view.send("unavailable", rows=[await view.action("back", "h")])
        return
    try:
        name = customer_name(raw_text)
    except InvalidOperation:
        await _prompt(view, command, message_id, invalid=True)
        return
    await _apply_name(view, state, name)
