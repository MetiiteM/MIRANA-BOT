import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from pydantic import SecretStr
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction

from app.core.db import lock_key
from app.core.errors import AuthorizationError, InvalidOperation
from app.core.security import SecretBox
from app.models import Admin, Permission, Role, RolePermission
from app.services import audit

_PASSWORDS = PasswordHasher()
REVIEW = "payments.review"
CARDS = "cards.write"
REFUND = "payments.refund"


@dataclass(frozen=True, slots=True)
class StepUp:
    admin_id: int
    transaction: AsyncSessionTransaction = field(repr=False)


def _authorized(permission: str) -> Select[Admin]:
    return (
        select(Admin)
        .join(RolePermission, RolePermission.role_id == Admin.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(Admin.status == "active", Permission.key == permission)
    )


async def reviewers(session: AsyncSession) -> list[Admin]:
    return list(await session.scalars(_authorized(REVIEW).where(Admin.telegram_id.is_not(None))))


async def reviewer(session: AsyncSession, telegram_id: int) -> Admin:
    result = await session.scalar(_authorized(REVIEW).where(Admin.telegram_id == telegram_id))
    if result is None:
        raise AuthorizationError("This Telegram account cannot review payments.")
    return result


async def authorize_step_up(session: AsyncSession, proof: StepUp, permission: str) -> audit.Actor:
    if session.get_transaction() is not proof.transaction or not proof.transaction.is_active:
        raise AuthorizationError("A fresh administrator authentication is required.")
    admin = await session.scalar(_authorized(permission).where(Admin.id == proof.admin_id))
    if admin is None:
        raise AuthorizationError("The administrator cannot perform this action.")
    return audit.Actor("admin", admin.id)


def _counter(seed: str, code: str, now: datetime) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    totp = pyotp.TOTP(seed)
    try:
        if totp.verify(code, for_time=now, valid_window=0):
            return int(now.timestamp()) // totp.interval
    except (ValueError, TypeError):
        return None
    return None


async def bootstrap_owner(
    session: AsyncSession,
    *,
    username: str,
    password: SecretStr,
    telegram_id: int,
    seed: SecretStr,
    code: SecretStr,
    cipher: SecretBox,
) -> int:
    if (
        not username
        or len(username) > 64
        or not 1 <= telegram_id < 2**63
        or not 12 <= len(password.get_secret_value()) <= 128
    ):
        raise InvalidOperation(
            "Use an administrator name, private Telegram ID and password of 12–128 characters."
        )
    counter = _counter(seed.get_secret_value(), code.get_secret_value(), datetime.now(UTC))
    if counter is None:
        raise AuthorizationError("Enter a valid authenticator code.")
    await lock_key(session, "admin", "bootstrap")
    if await session.scalar(select(Admin.id).limit(1)) is not None:
        raise AuthorizationError("An administrator account already exists.")
    role = await session.scalar(select(Role).where(Role.key == "owner"))
    if role is None:
        raise InvalidOperation("Seed the default roles first.")
    admin = Admin(
        username=username,
        password_hash=await asyncio.to_thread(_PASSWORDS.hash, password.get_secret_value()),
        role_id=role.id,
        telegram_id=telegram_id,
        totp_secret_enc=cipher.encrypt(seed),
        totp_last_counter=counter,
    )
    session.add(admin)
    await session.flush()
    await audit.log(
        session, actor=audit.SYSTEM, action="admin.bootstrap", entity="admin", entity_id=admin.id
    )
    return admin.id


async def authenticate(
    session: AsyncSession,
    username: str,
    password: SecretStr,
    code: SecretStr,
    cipher: SecretBox,
) -> StepUp:
    await lock_key(session, "admin", "step-up")
    admin = await session.scalar(select(Admin).where(Admin.username == username).with_for_update())
    if admin is None or admin.status != "active" or not admin.totp_secret_enc:
        raise AuthorizationError("Administrator authentication failed.")
    try:
        await asyncio.to_thread(_PASSWORDS.verify, admin.password_hash, password.get_secret_value())
    except VerificationError:
        raise AuthorizationError("Administrator authentication failed.") from None
    seed = cipher.decrypt(admin.totp_secret_enc)
    counter = _counter(seed.get_secret_value(), code.get_secret_value(), datetime.now(UTC))
    if (
        counter is None
        or admin.totp_last_counter is not None
        and counter <= admin.totp_last_counter
    ):
        raise AuthorizationError("Enter a fresh authenticator code.")
    admin.totp_last_counter = counter
    transaction = session.get_transaction()
    if transaction is None:
        raise AuthorizationError("Administrator authentication requires a transaction.")
    return StepUp(admin.id, transaction)


async def bind_reviewer(
    session: AsyncSession,
    proof: StepUp,
    admin_id: int,
    telegram_id: int | None,
) -> None:
    actor = await authorize_step_up(session, proof, "admins.write")
    await lock_key(session, "admin", "telegram")
    admin = await session.get(Admin, admin_id, with_for_update=True)
    if admin is None or telegram_id is not None and not 1 <= telegram_id < 2**63:
        raise InvalidOperation("Select an administrator and a private Telegram ID.")
    if telegram_id is not None:
        other = await session.scalar(
            select(Admin.id).where(Admin.telegram_id == telegram_id, Admin.id != admin.id)
        )
        if other is not None:
            raise InvalidOperation("That Telegram account already belongs to an administrator.")
    before = admin.telegram_id
    admin.telegram_id = telegram_id
    await audit.log(
        session,
        actor=actor,
        action="admin.telegram",
        entity="admin",
        entity_id=admin.id,
        before={"bound": before is not None},
        after={"bound": telegram_id is not None},
    )
