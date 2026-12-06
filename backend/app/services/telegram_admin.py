"""Issue and check Telegram access using existing administrator authentication."""

import hmac
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from secrets import token_urlsafe

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthorizationError
from app.jobs import queue
from app.models import Admin, AdminSession, Role, TelegramAdminAccess
from app.services import admin_auth, admin_identities, audit

CODE_TTL = timedelta(minutes=3)
ACCESS_TTL = timedelta(minutes=30)
_CODE = re.compile(r"[A-Za-z0-9_-]{32}")
CONSOLE_PERMISSIONS = frozenset(
    {
        "dashboard.read",
        "catalog.read",
        "catalog.write",
        "panels.read",
        "panels.write",
        "menus.read",
        "users.read",
        "services.read",
        "orders.read",
        "payments.read",
        "settings.read",
        "admins.read",
        "jobs.read",
    }
)


@dataclass(frozen=True, slots=True)
class Access:
    admin_id: int
    generation: str
    role_key: str
    permissions: frozenset[str]
    active_until: datetime | None
    _row: TelegramAdminAccess = field(repr=False)
    _web_identity: admin_auth.Current | None = field(repr=False)

    def stage(self, action: str, *, value: str = "") -> str:
        nonce = token_urlsafe(8)
        self._row.intent = {"nonce": nonce, "action": action, "value": value}
        return nonce

    def discard(self) -> None:
        self._row.intent = None

    def pending(self) -> tuple[str, str] | None:
        if intent := self._row.intent:
            return intent["action"], intent["value"]
        return None

    def consume(self, nonce: str) -> tuple[str, str] | None:
        if (intent := self._row.intent) and intent["nonce"] == nonce:
            self.discard()
            return intent["action"], intent["value"]
        return None

    @property
    def actor(self) -> audit.Actor:
        return audit.Actor("admin", self.admin_id)

    @property
    def elevated(self) -> bool:
        return self._web_identity is not None and self._web_identity.elevated

    def web_identity(self) -> admin_auth.Current:
        if self._web_identity is None or not self._web_identity.elevated:
            raise AuthorizationError("Recent administrator confirmation is required.")
        return self._web_identity

    def allows(self, *permissions: str, elevated: bool = False) -> bool:
        return self.permissions.issuperset(permissions) and (self.elevated or not elevated)

    def require(self, *permissions: str, elevated: bool = False) -> None:
        if not self.allows(*permissions, elevated=elevated):
            raise AuthorizationError("Administrator permission or recent confirmation required.")


@dataclass(frozen=True, slots=True)
class Grant:
    code: str = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Status:
    persistent_owner: bool = False
    active_until: datetime | None = None
    pending_until: datetime | None = None
    elevated_until: datetime | None = None


def configured_bot(settings: Settings) -> int | None:
    if settings.telegram_bot_token is None:
        return None
    return int(settings.telegram_bot_token.get_secret_value().partition(":")[0])


def eligible(ctx: admin_auth.Current, bot_id: int | None) -> bool:
    return (
        bot_id is not None
        and ctx.admin.telegram_id is not None
        and ctx.second_factor_enabled
        and ctx.role_key != "operator"
        and bool(ctx.permissions & CONSOLE_PERMISSIONS)
    )


async def has_linked_owner(db: AsyncSession, telegram_id: int) -> bool:
    owner = await db.scalar(
        select(Admin.id)
        .join(Role, Role.id == Admin.role_id)
        .where(
            Admin.telegram_id == telegram_id,
            Admin.status == "active",
            Role.key == "owner",
        )
        .limit(1)
    )
    return owner is not None


def _bound(row: TelegramAdminAccess, admin: Admin, bot_id: int | None) -> bool:
    return (
        row.telegram_id == admin.telegram_id
        and row.security_version == admin.security_version
        and row.bot_id == bot_id
        and admin.status == "active"
    )


async def _web_session(
    db: AsyncSession,
    row: TelegramAdminAccess,
    admin: Admin,
    now: datetime,
) -> AdminSession | None:
    if row.web_session_hash is None:
        return None
    web = await db.get(AdminSession, row.web_session_hash, populate_existing=True)
    if (
        web is None
        or web.admin_id != admin.id
        or web.security_version != admin.security_version
        or min(web.expires_at, web.last_seen_at + admin_auth.IDLE) <= now
    ):
        return None
    return web


def _elevated_until(
    row: TelegramAdminAccess, web: AdminSession | None, now: datetime
) -> datetime | None:
    if web is None or web.elevated_until is None:
        return None
    deadline = min(
        row.confirmed_until, web.elevated_until, web.expires_at, web.last_seen_at + admin_auth.IDLE
    )
    return deadline if deadline > now else None


async def issue(db: AsyncSession, ctx: admin_auth.Current, bot_id: int | None) -> Grant:
    if not eligible(ctx, bot_id) or not ctx.elevated or ctx.session.elevated_until is None:
        raise AuthorizationError("Link your Telegram account and confirm your identity first.")
    telegram_id = ctx.admin.telegram_id
    admin = await db.get_one(Admin, ctx.admin.id, with_for_update=True, populate_existing=True)
    if (
        admin.status != "active"
        or admin.telegram_id != telegram_id
        or admin.security_version != ctx.session.security_version
    ):
        raise AuthorizationError("The administrator account changed.")
    existing = await db.get(
        TelegramAdminAccess, admin.id, with_for_update=True, populate_existing=True
    )
    if existing is not None and existing.persistent_owner and _bound(existing, admin, bot_id):
        raise AuthorizationError("The owner already has Telegram access.")
    now = await queue.database_now(db)
    confirmed = ctx.session.elevated_until
    expires = min(now + CODE_TTL, confirmed)
    if expires <= now:
        raise AuthorizationError("Recent administrator authentication is required.")
    code = token_urlsafe(24)
    values = {
        "web_session_hash": ctx.session.token_hash,
        "security_version": admin.security_version,
        "telegram_id": admin.telegram_id,
        "bot_id": bot_id,
        "generation": token_urlsafe(8),
        "code_hash": admin_auth.digest(code),
        "code_expires_at": expires,
        "active_until": None,
        "confirmed_until": confirmed,
        "intent": None,
        "persistent_owner": False,
    }
    statement = insert(TelegramAdminAccess).values(admin_id=admin.id, **values)
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[TelegramAdminAccess.admin_id],
            set_=values,
        )
    )
    await audit.log(
        db,
        actor=ctx.actor,
        action="admin.telegram.issued",
        entity="admin",
        entity_id=admin.id,
    )
    return Grant(code, expires)


async def confirm_sensitive(db: AsyncSession, ctx: admin_auth.Current, bot_id: int | None) -> None:
    if (
        not eligible(ctx, bot_id)
        or ctx.role_key != "owner"
        or not ctx.elevated
        or ctx.session.elevated_until is None
    ):
        raise AuthorizationError("Confirm the owner's identity first.")
    admin = await db.get_one(Admin, ctx.admin.id, with_for_update=True, populate_existing=True)
    row = await db.get(TelegramAdminAccess, admin.id, with_for_update=True, populate_existing=True)
    if (
        row is None
        or not row.persistent_owner
        or not _bound(row, admin, bot_id)
        or ctx.session.security_version != admin.security_version
    ):
        raise AuthorizationError("An active owner Telegram grant is required.")
    row.web_session_hash = ctx.session.token_hash
    row.confirmed_until = ctx.session.elevated_until
    row.intent = None
    await audit.log(
        db, actor=ctx.actor, action="admin.telegram.confirmed", entity="admin", entity_id=admin.id
    )


async def status(
    db: AsyncSession,
    ctx: admin_auth.Current,
    bot_id: int | None,
) -> Status:
    if not eligible(ctx, bot_id):
        return Status()
    row = await db.get(TelegramAdminAccess, ctx.admin.id)
    now = await queue.database_now(db)
    if row is None or not _bound(row, ctx.admin, bot_id):
        return Status()
    web = await _web_session(db, row, ctx.admin, now)
    if row.persistent_owner:
        if ctx.role_key != "owner":
            return Status()
        return Status(persistent_owner=True, elevated_until=_elevated_until(row, web, now))
    if web is None:
        return Status()
    active = (
        min(row.active_until, web.expires_at, web.last_seen_at + admin_auth.IDLE)
        if row.active_until and row.active_until > now
        else None
    )
    pending = row.code_expires_at if row.code_hash and row.code_expires_at > now else None
    return Status(active_until=active, pending_until=pending)


async def _find(
    db: AsyncSession,
    telegram_id: int,
    bot_id: int,
) -> tuple[Admin, str, TelegramAdminAccess, datetime] | None:
    result = (
        await db.execute(
            select(Admin, Role.key)
            .join(Role, Role.id == Admin.role_id)
            .where(Admin.telegram_id == telegram_id, Admin.status == "active")
            .with_for_update(of=Admin)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if result is None:
        return None
    admin, role_key = result
    if role_key == "operator" or (db.info.get("storefront") is not None and role_key != "owner"):
        return None
    row = await db.get(TelegramAdminAccess, admin.id, with_for_update=True, populate_existing=True)
    now = await queue.database_now(db)
    if row is None or not _bound(row, admin, bot_id):
        return None
    if row.persistent_owner and (
        role_key != "owner" or not await admin_auth.has_second_factor(db, admin)
    ):
        return None
    return admin, role_key, row, now


async def connect(db: AsyncSession, telegram_id: int, bot_id: int, code: str) -> bool:
    if not _CODE.fullmatch(code):
        return False
    found = await _find(db, telegram_id, bot_id)
    if found is None:
        return False
    admin, role_key, row, now = found
    if (
        row.code_hash is None
        or row.code_expires_at <= now
        or not hmac.compare_digest(row.code_hash, admin_auth.digest(code))
    ):
        return False
    web = await _web_session(db, row, admin, now)
    if _elevated_until(row, web, now) is None:
        return False
    row.code_hash = None
    if role_key == "owner":
        row.persistent_owner = True
        row.web_session_hash = None
        row.confirmed_until = now
    else:
        row.active_until = now + ACCESS_TTL
    await audit.log(
        db,
        actor=audit.Actor("admin", admin.id),
        action="admin.telegram.connected",
        entity="admin",
        entity_id=admin.id,
        after={"persistent": row.persistent_owner},
    )
    return True


async def active(db: AsyncSession, telegram_id: int, bot_id: int) -> Access | None:
    found = await _find(db, telegram_id, bot_id)
    if found is None:
        return None
    admin, role_key, row, now = found
    web = await _web_session(db, row, admin, now)
    deadline = None
    if not row.persistent_owner:
        if web is None or row.active_until is None or row.active_until <= now:
            return None
        deadline = min(row.active_until, web.expires_at, web.last_seen_at + admin_auth.IDLE)
    permissions = await admin_identities.grants(db, admin.role_id)
    if not permissions & CONSOLE_PERMISSIONS:
        return None
    current = (
        admin_auth.Current(admin, web, role_key, permissions, True, True)
        if web is not None and _elevated_until(row, web, now) is not None
        else None
    )
    return Access(admin.id, row.generation, role_key, permissions, deadline, row, current)


async def revoke(db: AsyncSession, admin_id: int) -> None:
    await db.get(Admin, admin_id, with_for_update=True)
    row = await db.get(TelegramAdminAccess, admin_id, with_for_update=True)
    if row is not None:
        await db.delete(row)
        await audit.log(
            db,
            actor=audit.Actor("admin", admin_id),
            action="admin.telegram.revoked",
            entity="admin",
            entity_id=admin_id,
        )
