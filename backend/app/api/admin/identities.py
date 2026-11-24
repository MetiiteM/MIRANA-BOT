from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.deps import DB, Client, require, signed_in
from app.api.admin.query import PathId, Slice, page
from app.models import Admin, Permission, Role, RolePermission
from app.schemas import admin as schema
from app.services import admin_auth, admin_identities

router = APIRouter(dependencies=[Depends(signed_in)])
AdminRead = Annotated[admin_auth.Current, Depends(require("admins.read"))]
AdminWrite = Annotated[admin_auth.Current, Depends(require("admins.write", elevated=True))]
RolesRead = Annotated[admin_auth.Current, Depends(require("roles.read"))]
RolesWrite = Annotated[admin_auth.Current, Depends(require("roles.write", elevated=True))]


@router.get("/admins", tags=["admin identities"])
async def admins(db: DB, options: Slice, _: AdminRead) -> schema.Page[schema.AdminOut]:
    return await page(db, select(Admin), Admin.id, schema.AdminOut, options)


@router.post("/admins", status_code=201, tags=["admin identities"])
async def create_admin(
    data: schema.AdminCreate, db: DB, client: Client, ctx: AdminWrite
) -> schema.ProvisionedAdmin:
    admin, secret = await admin_identities.create_admin(db, data, ctx, client.cipher)
    return schema.ProvisionedAdmin(
        **schema.AdminOut.model_validate(admin).model_dump(), totp_secret=secret
    )


@router.patch("/admins/{admin_id}", tags=["admin identities"])
async def change_admin(
    admin_id: PathId, data: schema.AdminUpdate, db: DB, ctx: AdminWrite
) -> schema.AdminOut:
    return schema.AdminOut.model_validate(
        await admin_identities.update_admin(db, admin_id, data, ctx)
    )


@router.get("/roles", tags=["admin identities"])
async def roles(db: DB, options: Slice, _: RolesRead) -> schema.Page[schema.RoleOut]:
    result = await page(db, select(Role), Role.id, schema.RoleOut, options)
    mapped = {item.id: item for item in result.items}
    if not mapped:
        return result
    grants = await db.execute(
        select(RolePermission.role_id, Permission.key)
        .where(
            RolePermission.role_id.in_(mapped),
            RolePermission.permission_id == Permission.id,
        )
        .order_by(Permission.key)
    )
    for role_id, key in grants:
        mapped[role_id].permissions.append(key)
    return result


@router.get("/permissions", tags=["admin identities"])
async def permissions(db: DB, _: RolesRead) -> list[str]:
    return list(await db.scalars(select(Permission.key).order_by(Permission.key)))


async def _with_grants(db: AsyncSession, role: Role) -> schema.RoleOut:
    result = schema.RoleOut.model_validate(role)
    result.permissions = sorted(await admin_identities.grants(db, role.id))
    return result


@router.post("/roles", status_code=201, tags=["admin identities"])
async def create_role(data: schema.RoleValue, db: DB, ctx: RolesWrite) -> schema.RoleOut:
    return await _with_grants(db, await admin_identities.save_role(db, data, ctx))


@router.put("/roles/{role_id}", tags=["admin identities"])
async def update_role(
    role_id: PathId, data: schema.RoleValue, db: DB, ctx: RolesWrite
) -> schema.RoleOut:
    return await _with_grants(db, await admin_identities.save_role(db, data, ctx, role_id=role_id))


@router.delete("/roles/{role_id}", status_code=204, tags=["admin identities"])
async def delete_role(role_id: PathId, db: DB, ctx: RolesWrite) -> None:
    await admin_identities.delete_role(db, role_id, ctx)
