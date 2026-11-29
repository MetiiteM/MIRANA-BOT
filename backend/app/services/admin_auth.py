import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from secrets import token_bytes, token_hex, token_urlsafe
from typing import Literal

import pyotp
from pydantic import JsonValue, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.admin_credentials import hash_password, totp_counter, verify_password
from app.core.errors import AuthorizationError, InvalidOperation
from app.core.security import SecretBox
from app.jobs import queue
from app.models import (
    Admin,
    AdminChallenge,
    AdminPasskey,
    AdminRateLimit,
    AdminRecoveryCode,
    AdminSession,
    Job,
    Permission,
    Role,
    RolePermission,
    TelegramAdminAccess,
)
from app.services import admin_passkeys, audit, payment_admins

COOKIE = "__Host-mirana_admin"
ABSOLUTE = timedelta(hours=12)
IDLE = timedelta(minutes=30)
_STEP_UP = timedelta(minutes=5)
_CHALLENGE = timedelta(minutes=3)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_RECOVERY = re.compile(r"[0-9a-f]{20}")
type Factor = Literal["totp", "passkey", "recovery"]


class Limited(AuthorizationError):
    pass


class InvalidTotpCode(AuthorizationError):
    pass


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token(token: str) -> str:
    return digest("mirana:csrf:v1:" + token)


@dataclass(frozen=True, slots=True)
class Current:
    admin: Admin
    session: AdminSession
    role_key: str
    permissions: frozenset[str]
    elevated: bool
    second_factor_enabled: bool

    @property
    def actor(self) -> audit.Actor:
        return audit.Actor("admin", self.admin.id)

    def proof(self, db: AsyncSession) -> payment_admins.StepUp:
        transaction = db.get_transaction()
        if not self.elevated or transaction is None:
            raise AuthorizationError("Recent administrator authentication is required.")
        return payment_admins.StepUp(self.admin.id, transaction)


@dataclass(frozen=True, slots=True)
class Challenge:
    token: str = field(repr=False)
    factors: tuple[Factor, ...]
    public_key: dict[str, JsonValue] | None = None


@dataclass(frozen=True, slots=True)
class SignIn:
    token: str = field(repr=False)
    admin_id: int


async def has_second_factor(db: AsyncSession, admin: Admin) -> bool:
    return admin.totp_secret_enc is not None or (
        await db.scalar(
            select(AdminPasskey.credential_id).where(AdminPasskey.admin_id == admin.id).limit(1)
        )
        is not None
    )


async def current(
    db: AsyncSession,
    token: str | None,
    *,
    touch: bool = True,
    allow_local_owner_password: bool = False,
) -> Current:
    if token is None or not _TOKEN.fullmatch(token):
        raise AuthorizationError("An administrator session is required.")
    key = digest(token)
    now = await queue.database_now(db)
    active = await db.get(AdminSession, key, with_for_update=touch, populate_existing=True)
    if active is None or active.expires_at <= now or active.last_seen_at + IDLE <= now:
        raise AuthorizationError("The administrator session has expired.")
    row = (
        await db.execute(
            select(Admin, Role.key)
            .join(Role, Role.id == Admin.role_id)
            .where(Admin.id == active.admin_id, Admin.status == "active")
        )
    ).one_or_none()
    if row is None:
        raise AuthorizationError("The administrator account is unavailable.")
    admin, role_key = row
    if admin.security_version != active.security_version:
        raise AuthorizationError("The administrator session has been revoked.")
    second_factor_enabled = await has_second_factor(db, admin)
    if not second_factor_enabled and not (allow_local_owner_password and role_key == "owner"):
        raise AuthorizationError("A second factor is required.")
    permissions = await db.scalars(
        select(Permission.key)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == admin.role_id)
    )
    if touch:
        if active.request_window_at + timedelta(minutes=1) <= now:
            active.request_window_at, active.request_count = now, 0
        if active.request_count >= 120:
            raise Limited("Too many administrator requests.")
        active.request_count += 1
        active.last_seen_at = now
    return Current(
        admin,
        active,
        role_key,
        frozenset(permissions).intersection({"operator.scoped"})
        if role_key == "operator"
        else frozenset(permissions),
        active.elevated_until is not None and active.elevated_until > now,
        second_factor_enabled,
    )


async def _take(db: AsyncSession, bucket: str, *, limit: int, window: timedelta) -> None:
    key = digest(bucket)
    now = await queue.database_now(db)
    statement = insert(AdminRateLimit).values(key=key, resets_at=now + window)
    await db.execute(statement.on_conflict_do_nothing())
    row = await db.get_one(AdminRateLimit, key, with_for_update=True, populate_existing=True)
    if row.resets_at <= now:
        row.resets_at, row.attempts = now + window, 0
    if row.attempts >= limit:
        raise Limited("Too many authentication attempts.")
    row.attempts += 1


async def issue(
    db: AsyncSession,
    admin: Admin,
    client_ip: str,
    purpose: str,
    *,
    session_hash: str | None = None,
    setup_secret_enc: str | None = None,
) -> tuple[str, AdminChallenge]:
    token = token_urlsafe(32)
    row = AdminChallenge(
        token_hash=digest(token),
        admin_id=admin.id,
        security_version=admin.security_version,
        client_ip=client_ip,
        purpose=purpose,
        session_hash=session_hash,
        expires_at=await queue.database_now(db) + _CHALLENGE,
        challenge=token_bytes(32),
        setup_secret_enc=setup_secret_enc,
    )
    db.add(row)
    return token, row


async def _find_challenge(
    db: AsyncSession,
    token: str,
    client_ip: str,
    purpose: str,
    *,
    session_hash: str | None = None,
    admin_id: int | None = None,
) -> AdminChallenge:
    if not _TOKEN.fullmatch(token):
        raise AuthorizationError("The authentication challenge is invalid.")
    row = await db.get(AdminChallenge, digest(token), with_for_update=True, populate_existing=True)
    if (
        row is None
        or row.purpose != purpose
        or row.session_hash != session_hash
        or row.client_ip != client_ip
        or row.expires_at <= await queue.database_now(db)
        or (admin_id is not None and row.admin_id != admin_id)
    ):
        raise AuthorizationError("The authentication challenge is invalid or expired.")
    return row


async def consume(
    db: AsyncSession,
    token: str,
    client_ip: str,
    purpose: str,
    *,
    session_hash: str | None = None,
    admin_id: int | None = None,
) -> AdminChallenge:
    row = await _find_challenge(
        db, token, client_ip, purpose, session_hash=session_hash, admin_id=admin_id
    )
    await db.delete(row)
    await db.flush()
    return row


async def begin(
    db: AsyncSession,
    username: str,
    password: SecretStr,
    client_ip: str,
    rp_id: str,
    *,
    active: Current | None = None,
    allow_local_owner_password: bool = False,
) -> Challenge | SignIn | None:
    purpose = "step_up" if active is not None else "login"
    await _take(db, f"{purpose}:ip:{client_ip}", limit=35, window=timedelta(minutes=5))
    await _take(
        db, f"{purpose}:account:{username.casefold()}", limit=8, window=timedelta(minutes=15)
    )
    admin = (
        active.admin
        if active is not None
        else await db.scalar(
            select(Admin).where(Admin.username == username, Admin.status == "active")
        )
    )
    valid = await verify_password(password, admin.password_hash if admin is not None else None)
    if admin is None or not valid:
        raise AuthorizationError("Invalid credentials.")
    factors: list[Factor] = []
    if admin.totp_secret_enc is not None:
        factors.append("totp")
    keys = await admin_passkeys.descriptors(db, admin.id)
    if keys:
        factors.append("passkey")
    if not factors:
        if not allow_local_owner_password:
            raise AuthorizationError("Invalid credentials.")
        # Recheck under a lock before opening a session or granting step-up. An
        # authenticator or a passkey may have been registered in another session.
        password_hash, security_version = admin.password_hash, admin.security_version
        admin = await db.get(Admin, admin.id, with_for_update=True, populate_existing=True)
        if (
            admin is None
            or admin.status != "active"
            or admin.password_hash != password_hash
            or admin.security_version != security_version
            or await has_second_factor(db, admin)
            or await db.scalar(select(Role.key).where(Role.id == admin.role_id)) != "owner"
        ):
            raise AuthorizationError("Invalid credentials.")
        return await _complete(
            db, admin, client_ip, "password", await queue.database_now(db), active
        )
    codes = await db.scalar(
        select(AdminRecoveryCode.code_hash).where(AdminRecoveryCode.admin_id == admin.id).limit(1)
    )
    if codes is not None:
        factors.append("recovery")
    token, attempt = await issue(
        db,
        admin,
        client_ip,
        purpose,
        session_hash=active.session.token_hash if active else None,
    )
    public_key = (
        admin_passkeys.authentication_options(rp_id, attempt.challenge, keys) if keys else None
    )
    return Challenge(token, tuple(factors), public_key)


async def _factor(
    db: AsyncSession,
    admin: Admin,
    challenge: AdminChallenge,
    method: Factor,
    *,
    code: SecretStr | None,
    credential: dict[str, JsonValue] | None,
    now: datetime,
    cipher: SecretBox,
    origin: str,
    rp_id: str,
) -> bool:
    if method == "passkey" and credential is not None:
        return await admin_passkeys.verify(
            db,
            admin.id,
            credential,
            origin=origin,
            rp_id=rp_id,
            challenge=challenge.challenge,
        )
    if code is None:
        return False
    value = code.get_secret_value()
    if method == "totp" and admin.totp_secret_enc is not None:
        counter = totp_counter(cipher.decrypt(admin.totp_secret_enc).get_secret_value(), value, now)
        if counter is None or (
            admin.totp_last_counter is not None and counter <= admin.totp_last_counter
        ):
            return False
        admin.totp_last_counter = counter
        return True
    if method == "recovery" and _RECOVERY.fullmatch(value):
        claimed = await db.scalar(
            delete(AdminRecoveryCode)
            .where(
                AdminRecoveryCode.admin_id == admin.id,
                AdminRecoveryCode.code_hash == digest(value),
            )
            .returning(AdminRecoveryCode.code_hash)
        )
        return claimed is not None
    return False


async def finish(
    db: AsyncSession,
    token: str,
    client_ip: str,
    method: Factor,
    *,
    code: SecretStr | None,
    credential: dict[str, JsonValue] | None,
    cipher: SecretBox,
    origin: str,
    rp_id: str,
    active: Current | None = None,
) -> SignIn | None:
    purpose = "step_up" if active is not None else "login"
    await _take(db, f"{purpose}:factor-ip:{client_ip}", limit=50, window=timedelta(minutes=5))
    challenge = await consume(
        db,
        token,
        client_ip,
        purpose,
        session_hash=active.session.token_hash if active else None,
        admin_id=active.admin.id if active else None,
    )
    admin = await db.get(Admin, challenge.admin_id, with_for_update=True, populate_existing=True)
    now = await queue.database_now(db)
    if (
        admin is None
        or admin.status != "active"
        or admin.security_version != challenge.security_version
        or not await _factor(
            db,
            admin,
            challenge,
            method,
            code=code,
            credential=credential,
            now=now,
            cipher=cipher,
            origin=origin,
            rp_id=rp_id,
        )
    ):
        raise AuthorizationError("Invalid authentication response.")
    return await _complete(db, admin, client_ip, method, now, active)


async def _complete(
    db: AsyncSession,
    admin: Admin,
    client_ip: str,
    method: Factor | Literal["password"],
    now: datetime,
    active: Current | None,
) -> SignIn | None:
    purpose = "step_up" if active is not None else "login"
    await audit.log(
        db,
        actor=audit.Actor("admin", admin.id),
        action=f"admin.{purpose}",
        entity="admin",
        entity_id=admin.id,
        after={"factor": method},
        ip=client_ip or None,
    )
    if active is not None:
        active.session.elevated_until = now + _STEP_UP
        return None
    raw = token_urlsafe(32)
    admin.last_login = now
    db.add(
        AdminSession(
            token_hash=digest(raw),
            admin_id=admin.id,
            security_version=admin.security_version,
            expires_at=now + ABSOLUTE,
            last_seen_at=now,
            request_window_at=now,
        )
    )
    return SignIn(raw, admin.id)


async def change_password(db: AsyncSession, active: Current, password: SecretStr) -> None:
    payment_admins.validate_owner_password(password)
    admin = await db.get_one(Admin, active.admin.id, with_for_update=True, populate_existing=True)
    if admin.status != "active" or admin.security_version != active.session.security_version:
        raise AuthorizationError("Administrator authentication is no longer valid.")
    if await verify_password(password, admin.password_hash):
        raise InvalidOperation("The new password must differ from the existing password.")
    admin.password_hash = await hash_password(password)
    # The security version invalidates sessions and challenges without
    # acquiring other session locks while this request holds its own.
    admin.security_version += 1
    await audit.log(
        db, actor=active.actor, action="admin.password_changed", entity="admin", entity_id=admin.id
    )


async def rotate_recovery(db: AsyncSession, active: Current) -> list[str]:
    if not active.second_factor_enabled:
        raise AuthorizationError("Enroll a second factor before generating recovery codes.")
    await db.get_one(Admin, active.admin.id, with_for_update=True)
    await db.execute(delete(AdminRecoveryCode).where(AdminRecoveryCode.admin_id == active.admin.id))
    codes = [token_hex(10) for _ in range(10)]
    db.add_all(
        AdminRecoveryCode(admin_id=active.admin.id, code_hash=digest(code)) for code in codes
    )
    await audit.log(
        db,
        actor=active.actor,
        action="admin.recovery_rotated",
        entity="admin",
        entity_id=active.admin.id,
    )
    return codes


async def begin_totp(
    db: AsyncSession,
    active: Current,
    client_ip: str,
    cipher: SecretBox,
) -> tuple[str, str]:
    await db.execute(
        delete(AdminChallenge).where(
            AdminChallenge.session_hash == active.session.token_hash,
            AdminChallenge.purpose == "totp_setup",
        )
    )
    secret = pyotp.random_base32()
    token, _ = await issue(
        db,
        active.admin,
        client_ip,
        "totp_setup",
        session_hash=active.session.token_hash,
        setup_secret_enc=cipher.encrypt(SecretStr(secret)),
    )
    return token, secret


async def finish_totp(
    db: AsyncSession,
    active: Current,
    client_ip: str,
    token: str,
    code: SecretStr,
    cipher: SecretBox,
) -> None:
    await _take(db, f"totp-setup:{active.admin.id}", limit=8, window=timedelta(minutes=3))
    row = await _find_challenge(
        db,
        token,
        client_ip,
        "totp_setup",
        admin_id=active.admin.id,
        session_hash=active.session.token_hash,
    )
    if row.setup_secret_enc is None:
        raise AuthorizationError("Invalid enrollment challenge.")
    seed = cipher.decrypt(row.setup_secret_enc)
    counter = totp_counter(
        seed.get_secret_value(), code.get_secret_value(), await queue.database_now(db)
    )
    if counter is None:
        raise InvalidTotpCode("Invalid authenticator code.")
    admin = await db.get_one(Admin, active.admin.id, with_for_update=True, populate_existing=True)
    if admin.security_version != row.security_version:
        raise AuthorizationError("The enrollment challenge has expired.")
    first_factor = not await has_second_factor(db, admin)
    admin.totp_secret_enc, admin.totp_last_counter = row.setup_secret_enc, counter
    admin.security_version += 1
    if not first_factor:
        active.session.security_version = admin.security_version
    active.session.elevated_until = None
    await db.delete(row)
    await audit.log(
        db, actor=active.actor, action="admin.totp_enrolled", entity="admin", entity_id=admin.id
    )


PRUNE = "admin.prune_auth"


async def prune_expired(db: AsyncSession, job: Job) -> None:
    now = await queue.database_now(db)
    await db.execute(delete(AdminSession).where(AdminSession.expires_at <= now))
    await db.execute(
        delete(TelegramAdminAccess).where(
            TelegramAdminAccess.web_session_hash.is_(None), ~TelegramAdminAccess.persistent_owner
        )
    )
    await db.execute(delete(AdminChallenge).where(AdminChallenge.expires_at <= now))
    await db.execute(delete(AdminRateLimit).where(AdminRateLimit.resets_at <= now))
