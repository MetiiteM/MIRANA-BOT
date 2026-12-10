"""Issue and check Telegram access using existing administrator authentication."""

from __future__ import annotations

import hmac
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from secrets import token_urlsafe

from pydantic import TypeAdapter
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthorizationError
from app.jobs import queue
from app.models import Admin, AdminSession, Role, Storefront, TelegramAdminAccess
from app.services import admin_auth, admin_identities, audit, defaults
from app.services.settings import Definition, SettingsStore

CODE_TTL = timedelta(minutes=3)
ACCESS_TTL = timedelta(minutes=30)
_CODE = re.compile(r"[A-Za-z0-9_-]{32}")
SETTINGS_INPUT = ("cfginput:", "cfgroute:")
_LANGUAGE = TypeAdapter(defaults.Language | None)


def _language_key(admin_id: int) -> Definition[defaults.Language | None]:
    return Definition(f"telegram.admin.language.{admin_id}", "string", None, _LANGUAGE)


async def language(db: AsyncSession, access: Access | None = None) -> defaults.Language:
    store = SettingsStore()
    if access is not None and (chosen := await store.get(db, _language_key(access.admin_id))):
        return chosen
    return await store.get(db, defaults.DEFAULT_LANGUAGE)


async def set_language(
    db: AsyncSession,
    access: Access,
    value: defaults.Language,
) -> None:
    await SettingsStore().set(db, _language_key(access.admin_id), value, actor=access.actor)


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
        "roles.read",
        "jobs.read",
    }
)


@dataclass(frozen=True, slots=True)
class Access:
    admin: Admin
    generation: str
    role_key: str
    permissions: frozenset[str]
    active_until: datetime | None
    web_owner: bool
    _row: TelegramAdminAccess = field(repr=False)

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
    def admin_id(self) -> int:
        return self.admin.id

    def allows(self, *permissions: str) -> bool:
        return self.permissions.issuperset(permissions)

    def require(self, *permissions: str) -> None:
        if not self.allows(*permissions):
            raise AuthorizationError("Administrator permission required.")


@dataclass(frozen=True, slots=True)
class Grant:
    code: str = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Status:
    persistent_owner: bool = False
    active_until: datetime | None = None
    pending_until: datetime | None = None


async def settings_prompt(
    db: AsyncSession, telegram_id: int, bot_id: int
) -> tuple[str, int] | None:
    intent = await db.scalar(
        select(TelegramAdminAccess.intent)
        .join(Admin, Admin.id == TelegramAdminAccess.admin_id)
        .where(
            Admin.telegram_id == telegram_id,
            Admin.status == "active",
            TelegramAdminAccess.telegram_id == telegram_id,
            TelegramAdminAccess.bot_id == bot_id,
            TelegramAdminAccess.security_version == Admin.security_version,
            or_(
                TelegramAdminAccess.persistent_owner,
                TelegramAdminAccess.web_session_hash.is_not(None)
                & (TelegramAdminAccess.active_until > func.now()),
            ),
        )
    )
    if intent and intent["action"].startswith(SETTINGS_INPUT) and intent["value"].isdecimal():
        return intent["action"], int(intent["value"])
    return None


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


async def _identity(
    db: AsyncSession, telegram_id: int, *, lock: bool = False
) -> tuple[Admin, str, bool] | None:
    scope = db.info.get("storefront")
    assigned = None
    if scope is not None:
        owner = select(Storefront.owner_telegram_id).where(Storefront.bot_id == scope.bot_id)
        assigned = await db.scalar(
            owner.with_for_update(read=True, key_share=True) if lock else owner
        )
    if assigned is not None and assigned != telegram_id:
        return None
    statement = (
        select(Admin, Role.key)
        .join(Role, Role.id == Admin.role_id)
        .where(Admin.telegram_id == telegram_id, Admin.status == "active")
        .execution_options(populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update(of=Admin)
    result = (await db.execute(statement)).one_or_none()
    if result is None:
        return None
    admin, role = result
    if assigned is not None:
        return admin, "owner", role == "owner" and not admin.telegram_only
    if admin.telegram_only or role == "operator" or (scope is not None and role != "owner"):
        return None
    return admin, role, role == "owner"


async def has_linked_owner(db: AsyncSession, telegram_id: int) -> bool:
    result = await _identity(db, telegram_id)
    return result is not None and result[1] == "owner"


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


async def issue(db: AsyncSession, ctx: admin_auth.Current, bot_id: int | None) -> Grant:
    if not eligible(ctx, bot_id) or ctx.role_key == "owner":
        raise AuthorizationError("This account does not need a Telegram sign-in code.")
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
    expires = min(
        now + CODE_TTL, ctx.session.expires_at, ctx.session.last_seen_at + admin_auth.IDLE
    )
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


async def status(
    db: AsyncSession,
    ctx: admin_auth.Current,
    bot_id: int | None,
) -> Status:
    if (
        bot_id is not None
        and ctx.admin.telegram_id is not None
        and await has_linked_owner(db, ctx.admin.telegram_id)
    ):
        return Status(persistent_owner=True)
    if not eligible(ctx, bot_id):
        return Status()
    row = await db.get(TelegramAdminAccess, ctx.admin.id)
    now = await queue.database_now(db)
    if row is None or not _bound(row, ctx.admin, bot_id):
        return Status()
    web = await _web_session(db, row, ctx.admin, now)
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
    identity = await _identity(db, telegram_id, lock=True)
    if identity is None:
        return None
    admin, role_key, _ = identity
    row = await db.get(TelegramAdminAccess, admin.id, with_for_update=True, populate_existing=True)
    now = await queue.database_now(db)
    if row is None or not _bound(row, admin, bot_id):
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
    if web is None or role_key == "owner":
        return False
    row.code_hash = None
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
    identity = await _identity(db, telegram_id, lock=True)
    if identity is None:
        return None
    admin, role_key, web_owner = identity
    row = await db.get(TelegramAdminAccess, admin.id, with_for_update=True, populate_existing=True)
    now = await queue.database_now(db)
    if role_key == "owner":
        if row is None:
            row = TelegramAdminAccess(admin_id=admin.id)
            db.add(row)
        if not row.persistent_owner or not _bound(row, admin, bot_id):
            row.security_version = admin.security_version
            row.telegram_id = telegram_id
            row.bot_id = bot_id
            row.generation = token_urlsafe(8)
            row.code_expires_at = now
            row.code_hash = None
            row.web_session_hash = None
            row.active_until = None
            row.persistent_owner = True
            row.intent = None
        return Access(
            admin, row.generation, role_key, defaults.OWNER_PERMISSIONS, None, web_owner, row
        )
    if (
        row is None
        or row.persistent_owner
        or not _bound(row, admin, bot_id)
        or row.active_until is None
        or row.active_until <= now
    ):
        return None
    web = await _web_session(db, row, admin, now)
    if web is None:
        return None
    permissions = await admin_identities.grants(db, admin.role_id)
    if not permissions & CONSOLE_PERMISSIONS:
        return None
    deadline = min(row.active_until, web.expires_at, web.last_seen_at + admin_auth.IDLE)
    return Access(admin, row.generation, role_key, permissions, deadline, web_owner, row)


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
