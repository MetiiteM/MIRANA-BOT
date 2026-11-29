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
    permissions: frozenset[str]
    active_until: datetime
    elevated: bool
    _row: TelegramAdminAccess = field(repr=False)
    current: admin_auth.Current = field(repr=False)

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

    def allows(self, *permissions: str, elevated: bool = False) -> bool:
        return self.permissions.issuperset(permissions) and (self.elevated or not elevated)

    def require(self, *permissions: str, elevated: bool = False) -> None:
        if not self.allows(*permissions, elevated=elevated):
            raise AuthorizationError("Administrator permission or recent confirmation required.")


@dataclass(frozen=True, slots=True)
class Grant:
    code: str = field(repr=False)
    expires_at: datetime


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


async def _web_session(
    db: AsyncSession,
    row: TelegramAdminAccess,
    admin: Admin,
    now: datetime,
) -> AdminSession | None:
    if (
        row.telegram_id != admin.telegram_id
        or row.security_version != admin.security_version
        or admin.status != "active"
    ):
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


async def status(
    db: AsyncSession,
    ctx: admin_auth.Current,
    bot_id: int | None,
) -> tuple[datetime | None, datetime | None]:
    if not eligible(ctx, bot_id):
        return None, None
    row = await db.get(TelegramAdminAccess, ctx.admin.id)
    now = await queue.database_now(db)
    if row is None or row.bot_id != bot_id:
        return None, None
    web = await _web_session(db, row, ctx.admin, now)
    if web is None:
        return None, None
    active = (
        min(row.active_until, web.expires_at, web.last_seen_at + admin_auth.IDLE)
        if row.active_until and row.active_until > now
        else None
    )
    pending = row.code_expires_at if row.code_hash and row.code_expires_at > now else None
    return active, pending


async def _find(
    db: AsyncSession,
    telegram_id: int,
    bot_id: int,
) -> tuple[admin_auth.Current, TelegramAdminAccess, datetime] | None:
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
    if role_key == "operator":
        return None
    row = await db.get(TelegramAdminAccess, admin.id, with_for_update=True, populate_existing=True)
    now = await queue.database_now(db)
    if row is None or row.bot_id != bot_id:
        return None
    web = await _web_session(db, row, admin, now)
    if web is None:
        return None
    permissions = await admin_identities.grants(db, admin.role_id)
    if not permissions & CONSOLE_PERMISSIONS:
        return None
    elevated = (
        row.confirmed_until > now and web.elevated_until is not None and web.elevated_until > now
    )
    current = admin_auth.Current(admin, web, role_key, permissions, elevated, True)
    return current, row, now


async def connect(db: AsyncSession, telegram_id: int, bot_id: int, code: str) -> bool:
    if not _CODE.fullmatch(code):
        return False
    found = await _find(db, telegram_id, bot_id)
    if found is None:
        return False
    current, row, now = found
    admin = current.admin
    if (
        row.code_hash is None
        or row.code_expires_at <= now
        or not hmac.compare_digest(row.code_hash, admin_auth.digest(code))
    ):
        return False
    row.code_hash = None
    row.active_until = now + ACCESS_TTL
    await audit.log(
        db,
        actor=audit.Actor("admin", admin.id),
        action="admin.telegram.connected",
        entity="admin",
        entity_id=admin.id,
    )
    return True


async def active(db: AsyncSession, telegram_id: int, bot_id: int) -> Access | None:
    found = await _find(db, telegram_id, bot_id)
    if found is None:
        return None
    current, row, now = found
    web = current.session
    if row.active_until is None or row.active_until <= now:
        return None
    return Access(
        current.admin.id,
        row.generation,
        current.permissions,
        min(row.active_until, web.expires_at, web.last_seen_at + admin_auth.IDLE),
        current.elevated,
        row,
        current,
    )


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
