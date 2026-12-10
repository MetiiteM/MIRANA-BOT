from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.admin_ui import Copy, Screen, confirmation
from app.bot.service_media import compact_id, jalali_time
from app.core.errors import AuthorizationError, NotFound
from app.models import Role
from app.models.identity import Permission
from app.services import admin_identities, defaults, telegram_admin

PAGE = 7


class AccessConsole:
    def __init__(self, db: AsyncSession, copy: Copy, access: telegram_admin.Access) -> None:
        self.db = db
        self.t = copy
        self.access = access

    def installation(self, permission: str) -> None:
        if self.db.info.get("storefront") is not None:
            raise AuthorizationError("Installation access is managed in the main bot.")
        self.access.require(permission)

    def home(self) -> Screen:
        screen = Screen(self.t("ta_access_title"))
        screen.add(self.t("ta_access_mine"), "access:mine")
        if self.db.info.get("storefront") is None:
            if self.access.allows("admins.read"):
                screen.add(self.t("ta_access_accounts"), "l:a:0")
            if self.access.allows("roles.read"):
                screen.add(self.t("ta_access_roles"), "access:roles:0")
        screen.add(self.t("ta_back"), "h")
        return screen

    def permission_label(self, key: str) -> str:
        subject, _, action = key.partition(".")
        subject_key, action_key = f"ta_perm_{subject}", f"ta_verb_{action}"
        if subject_key not in defaults.TEXTS or action_key not in defaults.TEXTS:
            return key
        return self.t("ta_permission_label", area=self.t(subject_key), action=self.t(action_key))

    def role_label(self, role: Role) -> str:
        key = f"ta_role_{role.key}"
        return self.t(key) if key in defaults.TEXTS else role.label

    def mine(self) -> Screen:
        role = f"ta_role_{self.access.role_key}"
        deadline = self.access.active_until
        screen = Screen(
            self.t("ta_access_mine"),
            [
                self.t(
                    "ta_admin_role",
                    role=self.t(role) if role in defaults.TEXTS else self.access.role_key,
                ),
                self.t("ta_expiry", time=jalali_time(deadline))
                if deadline
                else self.t("ta_owner_access_active"),
            ],
        )
        if self.db.info.get("storefront") is not None:
            screen.lines.append(self.t("ta_access_scoped"))
        screen.lines.extend(
            f"• {self.permission_label(key)}" for key in sorted(self.access.permissions)
        )
        screen.add(self.t("ta_back"), "access")
        return screen

    def pagination(self, screen: Screen, route: str, offset: int, count: int) -> None:
        if offset:
            screen.add(self.t("ta_prev"), f"{route}:{compact_id(max(0, offset - PAGE))}")
        if count > PAGE:
            screen.add(self.t("ta_next"), f"{route}:{compact_id(offset + PAGE)}")

    async def roles(self, offset: int, *, admin_id: int | None = None) -> Screen:
        self.installation("roles.read" if admin_id is None else "admins.write")
        screen = Screen(self.t("ta_access_roles" if admin_id is None else "ta_access_change_role"))
        statement = select(Role).order_by(Role.id).offset(offset).limit(PAGE + 1)
        if admin_id is not None:
            statement = statement.where(Role.key != "owner")
        roles = list(await self.db.scalars(statement))
        for role in roles[:PAGE]:
            target = (
                f"access:assign:{compact_id(admin_id)}:{compact_id(role.id)}"
                if admin_id is not None
                else f"access:role:{compact_id(role.id)}:0"
            )
            screen.add(self.role_label(role), target)
        route = "access:roles" if admin_id is None else f"access:pick:{compact_id(admin_id)}"
        self.pagination(screen, route, offset, len(roles))
        screen.add(
            self.t("ta_back"), "access" if admin_id is None else f"d:a:{compact_id(admin_id)}:0"
        )
        return screen

    async def role(self, role_id: int) -> Role:
        role = await self.db.get(Role, role_id)
        if role is None:
            raise NotFound("Role not found.")
        return role

    async def role_page(self, role_id: int, offset: int, notice: str = "") -> Screen:
        self.installation("roles.read")
        role = await self.role(role_id)
        grants = await admin_identities.grants(self.db, role_id)
        screen = Screen(self.role_label(role), [notice] if notice else [])
        editable = (
            role.key not in {"owner", "operator"}
            and self.access.allows("roles.write")
            and self.access.permissions.issuperset(grants)
        )
        if not editable:
            screen.lines.extend(f"• {self.permission_label(key)}" for key in sorted(grants))
        else:
            screen.lines.append(self.t("ta_access_toggle_hint"))
            permissions = list(
                await self.db.scalars(
                    select(Permission)
                    .where(Permission.key.in_(self.access.permissions - {"operator.scoped"}))
                    .order_by(Permission.key)
                    .offset(offset)
                    .limit(PAGE + 1)
                )
            )
            for permission in permissions[:PAGE]:
                mark = "✓ " if permission.key in grants else "＋ "
                screen.add(
                    mark + self.permission_label(permission.key),
                    f"access:perm:{compact_id(role_id)}:{compact_id(permission.id)}:{compact_id(offset)}",
                )
            self.pagination(screen, f"access:role:{compact_id(role_id)}", offset, len(permissions))
        screen.add(self.t("ta_back"), "access:roles:0")
        return screen

    async def permission_proposal(self, role_id: int, permission_id: int, offset: int) -> Screen:
        self.installation("roles.write")
        role = await self.role(role_id)
        permission = await self.db.get(Permission, permission_id)
        if permission is None or permission.key not in self.access.permissions:
            raise AuthorizationError("Permission cannot be delegated.")
        enabled = permission.key not in await admin_identities.grants(self.db, role_id)
        return confirmation(
            self.t,
            self.access,
            f"roleperm:{role_id}:{permission_id}:{int(enabled)}:{offset}",
            self.t(
                "ta_access_permission_change",
                role=self.role_label(role),
                permission=self.permission_label(permission.key),
                action=self.t("ta_enable" if enabled else "ta_disable"),
            ),
            f"access:role:{compact_id(role_id)}:{compact_id(offset)}",
        )

    async def apply_permission(self, action: str) -> Screen:
        self.installation("roles.write")
        _, role, permission, value, offset = action.split(":")
        await admin_identities.set_role_permission(
            self.db, int(role), int(permission), value == "1", self.access
        )
        return await self.role_page(int(role), int(offset), self.t("ta_saved"))
