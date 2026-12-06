"""Content operations shared by Telegram and the server console."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation, NotFound
from app.models import BotText, MenuLabel, MenuNode, Plan, PlanLocation
from app.services import admin_catalog, admin_content, audit, defaults
from app.services.bot_content import default_text

EDITABLE_TEXTS = ("welcome", "rules", "guide", "connection_guide", "maintenance")
PAGE_SIZE = 7


async def plans(db: AsyncSession, offset: int) -> list[Plan]:
    return list(
        await db.scalars(select(Plan).order_by(Plan.id).offset(offset).limit(PAGE_SIZE + 1))
    )


async def menu(
    db: AsyncSession,
    language: defaults.Language,
    offset: int,
) -> list[tuple[MenuNode, str]]:
    result = await db.execute(
        select(MenuNode, MenuLabel.label)
        .outerjoin(MenuLabel, (MenuLabel.node_id == MenuNode.id) & (MenuLabel.lang == language))
        .where(MenuNode.key != "main")
        .order_by(MenuNode.sort, MenuNode.id)
        .offset(offset)
        .limit(PAGE_SIZE + 1)
    )
    return [(node, label or node.key) for node, label in result]


async def set_plan(db: AsyncSession, plan_id: int, enabled: bool, actor: audit.Actor) -> None:
    plan = await db.get(Plan, plan_id, with_for_update=True, populate_existing=True)
    if plan is None:
        raise NotFound("Plan not found.")
    if not enabled:
        await admin_catalog.disable_catalog(db, plan, actor)
    elif not plan.enabled:
        admin_catalog.require_family_price(plan.price, plan.is_test, plan.tags)
        location_ids = list(
            await db.scalars(
                select(PlanLocation.location_id).where(PlanLocation.plan_id == plan.id)
            )
        )
        await admin_catalog.require_sale_destination(db, location_ids)
        plan.enabled = True
        await audit.log(
            db,
            actor=actor,
            action="plan.update",
            entity="plan",
            entity_id=plan.id,
            before={"enabled": False},
            after={"enabled": True},
        )


async def set_menu(db: AsyncSession, node_id: int, enabled: bool, actor: audit.Actor) -> None:
    await lock_key(db, "menu", "tree")
    node = await db.get(MenuNode, node_id, populate_existing=True)
    if node is None:
        raise NotFound("Menu node not found.")
    if node.key == "main":
        raise InvalidOperation("The root menu is protected.")
    if node.enabled != enabled:
        node.enabled = enabled
        await audit.log(
            db,
            actor=actor,
            action="menu.update",
            entity="menu_node",
            entity_id=node.id,
            before={"enabled": not enabled},
            after={"enabled": enabled},
        )


def validate_text(key: str, value: str) -> str:
    clean = value.strip()
    if key not in EDITABLE_TEXTS or not 1 <= len(clean) <= 4096 or "\0" in clean:
        raise InvalidOperation("Enter between 1 and 4096 characters.")
    return clean


async def text_value(db: AsyncSession, key: str, lang: defaults.Language) -> str:
    row = await db.get(BotText, (key, lang))
    return row.value if row is not None else default_text(key, lang)


async def set_text(
    db: AsyncSession,
    key: str,
    lang: defaults.Language,
    value: str,
    actor: audit.Actor,
) -> None:
    await admin_content.save_text(db, key, lang, validate_text(key, value), actor)
