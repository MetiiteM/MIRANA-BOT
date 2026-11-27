from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.models import BotText, MenuLabel, MenuNode, Permission, Role, RolePermission
from app.services import audit, defaults
from app.services.settings import seed_setting


async def seed(session: AsyncSession) -> bool:
    """Install missing defaults once and preserve existing edits."""
    await lock_key(session, "seed", "defaults")
    changed = False
    for definition in defaults.SETTINGS:
        changed |= await seed_setting(
            session, definition.key, definition.type_name, definition.encode(definition.default)
        )
    for key, languages in defaults.TEXTS.items():
        for lang, value in languages.items():
            statement = insert(BotText).values(key=key, lang=lang, value=value)
            changed |= (
                await session.scalar(statement.on_conflict_do_nothing().returning(BotText.key))
                is not None
            )
    changed |= await _seed_roles(session)
    changed |= await _seed_menu(session)
    if changed:
        await audit.log(session, actor=audit.SYSTEM, action="defaults.seed", entity="bootstrap")
    return changed


async def _seed_roles(session: AsyncSession) -> bool:
    changed = False
    permission_ids: dict[str, int] = {}
    new_permissions: set[str] = set()
    for key in sorted(defaults.OWNER_PERMISSIONS):
        statement = (
            insert(Permission).values(key=key).on_conflict_do_nothing().returning(Permission.id)
        )
        created = await session.scalar(statement)
        if created is not None:
            new_permissions.add(key)
        changed |= created is not None
        permission_ids[key] = (
            created
            if created is not None
            else (
                await session.execute(select(Permission.id).where(Permission.key == key))
            ).scalar_one()
        )

    grants = {**defaults.ROLE_GRANTS, "owner": tuple(sorted(defaults.OWNER_PERMISSIONS))}
    for key, permissions in grants.items():
        statement = (
            insert(Role)
            .values(key=key, label=key.title())
            .on_conflict_do_nothing()
            .returning(Role.id)
        )
        role_id = await session.scalar(statement)
        if role_id is not None:
            selected = permissions
            changed = True
        else:
            selected = tuple(
                permission for permission in permissions if permission in new_permissions
            )
            if not selected:
                continue
            role_id = await session.scalar(select(Role.id).where(Role.key == key))
        if role_id is not None and selected:
            await session.execute(
                insert(RolePermission).on_conflict_do_nothing(),
                [
                    {"role_id": role_id, "permission_id": permission_ids[permission]}
                    for permission in selected
                ],
            )
    return changed


async def _seed_menu(session: AsyncSession) -> bool:
    changed = False
    items = (("main", "submenu", "منوی اصلی", "Main menu"), *defaults.MENU)
    root_id: int | None = None
    for position, (key, kind, fa, en) in enumerate(items):
        statement = (
            insert(MenuNode)
            .values(
                key=key,
                type=kind,
                parent_id=root_id,
                sort=position,
                same_row=key in defaults.MENU_PAIRED,
                icon=defaults.MENU_ICONS.get(key),
                action_ref=key if kind == "action" else None,
                payload_json={"text_key": key} if kind == "page" else {},
            )
            .on_conflict_do_nothing()
            .returning(MenuNode.id)
        )
        created = await session.scalar(statement)
        changed |= created is not None
        node_id = (
            created
            if created is not None
            else (
                await session.execute(select(MenuNode.id).where(MenuNode.key == key))
            ).scalar_one()
        )
        if key == "main":
            root_id = node_id
        for lang, text in (("fa", fa), ("en", en)):
            label = insert(MenuLabel).values(node_id=node_id, lang=lang, label=text)
            changed |= (
                await session.scalar(label.on_conflict_do_nothing().returning(MenuLabel.node_id))
                is not None
            )
    return changed
