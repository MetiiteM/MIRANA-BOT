from collections import defaultdict
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.deps import DB, require, signed_in
from app.api.admin.query import PathId, Slice, page
from app.api.admin.storefront_scope import current_settings
from app.jobs import queue
from app.models import BotText, MenuLabel, MenuNode
from app.schemas import admin as schema
from app.services import admin_auth, admin_content, audit, connection_guide, defaults, topic_reports
from app.services.settings import SettingsStore

router = APIRouter(dependencies=[Depends(signed_in)])
SettingsRead = Annotated[admin_auth.Current, Depends(require("settings.read"))]
SettingsWrite = Annotated[admin_auth.Current, Depends(require("settings.write"))]
MenuRead = Annotated[admin_auth.Current, Depends(require("menus.read", "menus.write", any_of=True))]
MenuWrite = Annotated[admin_auth.Current, Depends(require("menus.write"))]
KeyPath = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")]


@router.get("/settings", tags=["admin settings"])
async def settings(db: DB, _: SettingsRead) -> list[schema.SettingOut]:
    return await admin_content.list_settings(db)


@router.put("/settings/{key}", tags=["admin settings"])
async def set_setting(
    key: KeyPath, data: schema.SettingValue, db: DB, ctx: SettingsWrite
) -> schema.SettingOut:
    if admin_content.requires_setting_step_up(key) and not ctx.elevated:
        raise HTTPException(403, "Recent administrator authentication required.")
    return await admin_content.set_setting(db, key, data.value, ctx.actor)


@router.post("/settings/telegram-topics/{topic}/test", status_code=204, tags=["admin settings"])
async def test_telegram_topic(
    request: Request, topic: defaults.TopicKind, db: DB, ctx: SettingsWrite
) -> None:
    if current_settings(request).telegram_bot_token is None:
        raise HTTPException(503, "topic_bot_not_configured")
    now = await queue.database_now(db)
    slot = int(now.timestamp()) // 60
    if not await topic_reports.enqueue(db, topic, "topic_test", f"test:{slot}"):
        raise HTTPException(422, "topic_not_configured")
    await audit.log(
        db, actor=ctx.actor, action="topic.test", entity="telegram_topic", entity_id=topic
    )


@router.get("/connection-guide", tags=["admin bot content"])
async def guide_apps(db: DB, _: MenuRead) -> connection_guide.GuideApps:
    return await connection_guide.apps(db)


@router.put("/connection-guide", tags=["admin bot content"])
async def save_guide_apps(
    data: connection_guide.GuideUpdate, db: DB, ctx: MenuWrite
) -> connection_guide.GuideApps:
    return await connection_guide.save(db, data, ctx.actor)


@router.get("/texts", tags=["admin bot content"])
async def texts(
    db: DB, options: Slice, _: MenuRead, lang: schema.Language | None = None
) -> schema.Page[schema.TextOut]:
    query = select(BotText).order_by(BotText.lang)
    if lang is not None:
        query = query.where(BotText.lang == lang)
    return await page(db, query, BotText.key, schema.TextOut, options)


@router.put("/texts/{key}/{lang}", tags=["admin bot content"])
async def save_text(
    key: KeyPath,
    lang: schema.Language,
    data: schema.TextValue,
    db: DB,
    ctx: MenuWrite,
) -> schema.TextOut:
    return schema.TextOut.model_validate(
        await admin_content.save_text(db, key, lang, data.value, ctx.actor)
    )


@router.delete("/texts/{key}/{lang}", status_code=204, tags=["admin bot content"])
async def reset_text(key: KeyPath, lang: schema.Language, db: DB, ctx: MenuWrite) -> None:
    await admin_content.reset_text(db, key, lang, ctx.actor)


async def _with_labels(db: AsyncSession, nodes: Sequence[MenuNode]) -> list[schema.MenuOut]:
    ids = [node.id for node in nodes]
    all_labels: dict[int, dict[str, str]] = defaultdict(dict)
    for label in await db.scalars(select(MenuLabel).where(MenuLabel.node_id.in_(ids))):
        all_labels[label.node_id][label.lang] = label.label
    trial_available = any(node.action_ref == "trial" for node in nodes) and (
        await SettingsStore().get(db, defaults.TRIAL_PLAN_ID) is not None
    )
    referral_available = (
        any(node.action_ref == "referral" for node in nodes)
        and (await SettingsStore().get(db, defaults.REFERRAL_PROGRAM)).kind != "off"
    )
    return [
        schema.MenuOut.model_validate(node).model_copy(
            update={
                "labels": all_labels[node.id],
                "available": (node.action_ref != "trial" or trial_available)
                and (node.action_ref != "referral" or referral_available),
            }
        )
        for node in nodes
    ]


@router.get("/menus", tags=["admin bot content"])
async def menus(db: DB, _: MenuRead) -> list[schema.MenuOut]:
    nodes = (await db.scalars(select(MenuNode).order_by(MenuNode.sort, MenuNode.id))).all()
    return await _with_labels(db, nodes)


@router.post("/menus", status_code=201, tags=["admin bot content"])
async def menu_create(data: schema.MenuValue, db: DB, ctx: MenuWrite) -> schema.MenuOut:
    node = await admin_content.save_menu(db, data, ctx.actor)
    return (await _with_labels(db, [node]))[0]


@router.post("/menus/reorder", status_code=204, tags=["admin bot content"])
async def menu_reorder(data: schema.MenuReorder, db: DB, ctx: MenuWrite) -> None:
    await admin_content.reorder_menu(db, data, ctx.actor)


@router.put("/menus/{node_id}", tags=["admin bot content"])
async def menu_update(
    node_id: PathId, data: schema.MenuValue, db: DB, ctx: MenuWrite
) -> schema.MenuOut:
    node = await admin_content.save_menu(db, data, ctx.actor, node_id=node_id)
    return (await _with_labels(db, [node]))[0]


@router.delete("/menus/{node_id}", status_code=204, tags=["admin bot content"])
async def menu_delete(node_id: PathId, db: DB, ctx: MenuWrite) -> None:
    await admin_content.delete_menu(db, node_id, ctx.actor)
