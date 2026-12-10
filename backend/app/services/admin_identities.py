from typing import Protocol

import pyotp
from pydantic import JsonValue, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.admin_credentials import hash_password
from app.core.db import lock_key
from app.core.errors import AuthorizationError, InvalidOperation, NotFound
from app.core.security import SecretBox
from app.models import Admin, Permission, Role, RolePermission
from app.schemas.admin import AdminCreate, AdminUpdate, RoleValue
from app.services import audit
from app.services.admin_auth import Current


class Administrator(Protocol):
    @property
    def admin(self) -> Admin: ...

    @property
    def role_key(self) -> str: ...

    @property
    def permissions(self) -> frozenset[str]: ...

    @property
    def actor(self) -> audit.Actor: ...


async def grants(db: AsyncSession, role_id: int) -> frozenset[str]:
    return frozenset(
        await db.scalars(
            select(Permission.key)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role_id)
        )
    )


async def _delegable(db: AsyncSession, role_id: int, ctx: Administrator) -> Role:
    role = await db.get(Role, role_id)
    if role is None:
        raise NotFound("Role not found.")
    if (role.key == "owner" and ctx.role_key != "owner") or not ctx.permissions.issuperset(
        await grants(db, role_id)
    ):
        raise AuthorizationError("This role exceeds your delegation permissions.")
    return role


async def create_admin(
    db: AsyncSession,
    data: AdminCreate,
    ctx: Current,
    cipher: SecretBox,
) -> tuple[Admin, str]:
    await lock_key(db, "admin", "roles")
    await _delegable(db, data.role_id, ctx)
    secret = pyotp.random_base32()
    row = Admin(
        username=data.username,
        role_id=data.role_id,
        telegram_id=data.telegram_id,
        password_hash=await hash_password(data.password),
        totp_secret_enc=cipher.encrypt(SecretStr(secret)),
    )
    db.add(row)
    await db.flush()
    await audit.log(
        db,
        actor=ctx.actor,
        action="admin.create",
        entity="admin",
        entity_id=row.id,
        after={"role_id": row.role_id, "has_telegram": row.telegram_id is not None},
    )
    return row, secret


async def update_admin(
    db: AsyncSession, admin_id: int, data: AdminUpdate, ctx: Administrator
) -> Admin:
    await lock_key(db, "admin", "roles")
    row = await db.get(Admin, admin_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise NotFound("Administrator not found.")
    if row.telegram_only:
        raise InvalidOperation("Manage this Telegram identity from the bot owner settings.")
    old_role = await _delegable(db, row.role_id, ctx)
    role = await _delegable(db, data.role_id, ctx) if data.role_id is not None else old_role
    status = data.status or row.status
    if row.id == ctx.admin.id and (status != "active" or role.id != row.role_id):
        raise InvalidOperation("Use a different owner account to change your role or status.")
    if old_role.key == "owner" and (status != "active" or role.key != "owner"):
        owners = await db.scalar(
            select(func.count())
            .select_from(Admin)
            .where(
                Admin.role_id == old_role.id,
                Admin.status == "active",
                Admin.id != row.id,
            )
        )
        if not owners:
            raise InvalidOperation("Keep at least one active owner.")
    before: dict[str, JsonValue] = {
        "role_id": row.role_id,
        "status": row.status,
        "telegram_bound": row.telegram_id is not None,
    }
    old_telegram = row.telegram_id
    row.role_id, row.status = role.id, status
    if "telegram_id" in data.model_fields_set:
        row.telegram_id = data.telegram_id
    after: dict[str, JsonValue] = {
        "role_id": row.role_id,
        "status": row.status,
        "telegram_bound": row.telegram_id is not None,
    }
    if before != after or old_telegram != row.telegram_id:
        row.security_version += 1
        await audit.log(
            db,
            actor=ctx.actor,
            action="admin.update",
            entity="admin",
            entity_id=row.id,
            before=before,
            after=after,
        )
    return row


async def save_role(
    db: AsyncSession,
    data: RoleValue,
    ctx: Current,
    *,
    role_id: int | None = None,
) -> Role:
    requested = frozenset(data.permissions)
    if "owner" == data.key or not ctx.permissions.issuperset(requested):
        raise AuthorizationError("This role exceeds your delegation permissions.")
    await lock_key(db, "admin", "roles")
    ids = list(await db.scalars(select(Permission.id).where(Permission.key.in_(requested))))
    if len(ids) != len(requested):
        raise InvalidOperation("An unknown permission was selected.")
    role = await _delegable(db, role_id, ctx) if role_id else Role(key=data.key, label=data.label)
    if role.key == "owner":
        raise InvalidOperation("The owner role is protected.")
    if role.key == "operator" or data.key == "operator":
        raise InvalidOperation("The scoped operator role is protected.")
    if role_id is None:
        db.add(role)
        await db.flush()
    else:
        role.key, role.label = data.key, data.label
        await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    db.add_all(
        RolePermission(role_id=role.id, permission_id=permission_id) for permission_id in ids
    )
    await audit.log(
        db,
        actor=ctx.actor,
        action="role.update" if role_id else "role.create",
        entity="role",
        entity_id=role.id,
        after={"permissions": list(sorted(requested))},
    )
    return role


async def set_role_permission(
    db: AsyncSession,
    role_id: int,
    permission_id: int,
    enabled: bool,
    ctx: Administrator,
) -> None:
    if "roles.write" not in ctx.permissions:
        raise AuthorizationError("Role write access required.")
    await lock_key(db, "admin", "roles")
    role = await _delegable(db, role_id, ctx)
    permission = await db.get(Permission, permission_id)
    if (
        role.key in {"owner", "operator"}
        or permission is None
        or permission.key == "operator.scoped"
    ):
        raise AuthorizationError("This permission or role is protected.")
    if permission.key not in ctx.permissions:
        raise AuthorizationError("This permission exceeds your delegation permissions.")
    assignment = await db.get(RolePermission, (role_id, permission_id))
    if enabled == (assignment is not None):
        return
    if assignment is None:
        db.add(RolePermission(role_id=role_id, permission_id=permission_id))
    else:
        await db.delete(assignment)
    await audit.log(
        db,
        actor=ctx.actor,
        action="role.permission",
        entity="role",
        entity_id=role_id,
        after={"permission": permission.key, "enabled": enabled},
    )


async def delete_role(db: AsyncSession, role_id: int, ctx: Current) -> None:
    await lock_key(db, "admin", "roles")
    role = await _delegable(db, role_id, ctx)
    if (
        role.key in {"owner", "operator"}
        or await db.scalar(select(Admin.id).where(Admin.role_id == role.id).limit(1)) is not None
    ):
        raise InvalidOperation("The owner role and assigned roles cannot be removed.")
    await db.delete(role)
    await audit.log(db, actor=ctx.actor, action="role.delete", entity="role", entity_id=role_id)
