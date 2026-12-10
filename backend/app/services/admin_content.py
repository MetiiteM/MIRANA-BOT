from typing import Any

from pydantic import JsonValue
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation, InvalidPaymentOffsets, NotFound
from app.models import BotText, MenuLabel, MenuNode
from app.schemas.admin import MenuReorder, MenuValue, SettingOut
from app.services import audit, defaults
from app.services.bot_content import MenuItem
from app.services.settings import Definition, SettingsStore

_DEFINITIONS: dict[str, Definition[Any]] = {item.key: item for item in defaults.SETTINGS}
_ACTIONS = {key for key, kind, _, _ in defaults.MENU if kind == "action"}


async def list_settings(db: AsyncSession) -> list[SettingOut]:
    store = SettingsStore()
    return [
        SettingOut(
            key=key,
            value=definition.encode(await store.get(db, definition)),
            type=definition.type_name,
        )
        for key, definition in sorted(_DEFINITIONS.items())
    ]


async def get_setting(db: AsyncSession, key: str) -> JsonValue:
    definition = _DEFINITIONS.get(key)
    if definition is None:
        raise NotFound("Setting not found.")
    return definition.encode(await SettingsStore().get(db, definition))


async def set_setting(
    db: AsyncSession, key: str, value: JsonValue, actor: audit.Actor
) -> SettingOut:
    definition = _DEFINITIONS.get(key)
    if definition is None:
        raise NotFound("Setting not found.")
    valid = definition.validate(value)
    store = SettingsStore()
    low, high = defaults.UNIQUE_AMOUNT_MIN, defaults.UNIQUE_AMOUNT_MAX
    if key in {low.key, high.key}:
        for bound in (low, high):
            await lock_key(db, "settings", bound.key)
        minimum = valid if key == low.key else await store.get(db, low)
        maximum = valid if key == high.key else await store.get(db, high)
        if minimum > maximum:
            raise InvalidPaymentOffsets("The minimum payment offset cannot exceed the maximum.")
    await store.set(db, definition, valid, actor=actor)
    return SettingOut(key=key, value=definition.encode(valid), type=definition.type_name)


async def save_text(
    db: AsyncSession, key: str, lang: str, value: str, actor: audit.Actor
) -> BotText:
    await lock_key(db, "bot-text", f"{key}:{lang}")
    old = await db.get(BotText, (key, lang))
    before = old.value if old is not None else None
    if old is None:
        old = BotText(key=key, lang=lang, value=value, updated_by=actor.id)
        db.add(old)
    elif before != value:
        old.value, old.updated_by = value, actor.id
    if before != value:
        await audit.log(
            db,
            actor=actor,
            action="bot_text.set",
            entity="bot_text",
            entity_id=f"{key}:{lang}",
            before={"value": before},
            after={"value": value},
        )
    return old


async def reset_text(db: AsyncSession, key: str, lang: str, actor: audit.Actor) -> None:
    await lock_key(db, "bot-text", f"{key}:{lang}")
    old = await db.get(BotText, (key, lang))
    if old is None:
        return
    await db.delete(old)
    await audit.log(
        db,
        actor=actor,
        action="bot_text.reset",
        entity="bot_text",
        entity_id=f"{key}:{lang}",
        before={"value": old.value},
    )


def _node_payload(data: MenuValue) -> dict[str, object]:
    if not data.labels or any(not label.strip() for label in data.labels.values()):
        raise InvalidOperation("At least one readable menu label is required.")
    if data.type == "action":
        if data.action_ref not in _ACTIONS or data.text_key or data.url:
            raise InvalidOperation("Select a built-in menu action.")
        return {}
    if data.action_ref is not None:
        raise InvalidOperation("Only action nodes can specify a built-in action.")
    if data.type == "page":
        if data.text_key is None or data.url:
            raise InvalidOperation("A text key is required for a menu page.")
        return {"text_key": data.text_key}
    if data.type in {"url", "webapp"}:
        item = MenuItem(0, None, data.key, data.type, None, {"url": data.url}, None, True)
        url = item.url()
        if (
            url is None
            or (data.type == "webapp" and not url.startswith("https://"))
            or data.text_key
        ):
            raise InvalidOperation("Use a valid menu link.")
        return {"url": url}
    if data.text_key or data.url:
        raise InvalidOperation("A submenu contains child nodes.")
    return {}


async def save_menu(
    db: AsyncSession,
    data: MenuValue,
    actor: audit.Actor,
    *,
    node_id: int | None = None,
) -> MenuNode:
    await lock_key(db, "menu", "tree")
    nodes = {node.id: node for node in await db.scalars(select(MenuNode))}
    current = nodes.get(node_id) if node_id is not None else None
    if node_id is not None and current is None:
        raise NotFound("Menu node not found.")
    if data.key == "main" or (current is not None and current.key == "main"):
        if (
            current is None
            or current.key != "main"
            or data.key != "main"
            or (data.parent_id is not None or data.type != "submenu" or not data.enabled)
        ):
            raise InvalidOperation("The root menu is protected.")
    else:
        parent = nodes.get(data.parent_id) if data.parent_id is not None else None
        if parent is None or parent.type != "submenu":
            raise InvalidOperation("Select a parent submenu.")
        seen = {node_id}
        while parent is not None:
            if parent.id in seen:
                raise InvalidOperation("A menu node cannot be moved into its own descendants.")
            seen.add(parent.id)
            if parent.key == "main" and parent.parent_id is None:
                break
            parent = nodes.get(parent.parent_id) if parent.parent_id is not None else None
        else:
            raise InvalidOperation("The selected submenu is disconnected from the root.")
    if (
        data.type != "submenu"
        and node_id is not None
        and any(node.parent_id == node_id for node in nodes.values())
    ):
        raise InvalidOperation("Move this submenu's children first.")
    fields = data.model_dump(exclude={"labels", "visibility", "text_key", "url"})
    if data.same_row is None:
        fields.pop("same_row")
    fields["payload_json"] = _node_payload(data)
    fields["visibility_json"] = data.visibility.model_dump(mode="json")
    if current is None:
        current = MenuNode(**fields)
        db.add(current)
        await db.flush()
    else:
        for key, value in fields.items():
            setattr(current, key, value)
        await db.execute(delete(MenuLabel).where(MenuLabel.node_id == current.id))
    db.add_all(
        MenuLabel(node_id=current.id, lang=lang, label=label) for lang, label in data.labels.items()
    )
    await audit.log(
        db,
        actor=actor,
        action="menu.update" if node_id else "menu.create",
        entity="menu_node",
        entity_id=current.id,
        after={"key": current.key, "parent_id": current.parent_id, "same_row": current.same_row},
    )
    return current


async def delete_menu(db: AsyncSession, node_id: int, actor: audit.Actor) -> None:
    await lock_key(db, "menu", "tree")
    node = await db.get(MenuNode, node_id)
    if node is None:
        raise NotFound("Menu node not found.")
    if (
        node.key == "main"
        or await db.scalar(select(MenuNode.id).where(MenuNode.parent_id == node_id).limit(1))
        is not None
    ):
        raise InvalidOperation("The root menu and submenus with children cannot be removed.")
    await db.delete(node)
    await audit.log(db, actor=actor, action="menu.delete", entity="menu_node", entity_id=node_id)


async def reorder_menu(db: AsyncSession, data: MenuReorder, actor: audit.Actor) -> None:
    await lock_key(db, "menu", "tree")
    parent = await db.get(MenuNode, data.parent_id)
    if parent is None or parent.type != "submenu":
        raise NotFound("Parent submenu not found.")
    children = {
        item.id: item
        for item in await db.scalars(select(MenuNode).where(MenuNode.parent_id == parent.id))
    }
    if len(data.child_ids) != len(children) or set(data.child_ids) != set(children):
        raise InvalidOperation("Send every child ID of this submenu exactly once.")
    for order, node_id in enumerate(data.child_ids):
        children[node_id].sort = order
    await audit.log(
        db,
        actor=actor,
        action="menu.reorder",
        entity="menu_node",
        entity_id=parent.id,
        after={"children": list(data.child_ids)},
    )
