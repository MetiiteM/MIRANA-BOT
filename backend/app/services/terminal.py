"""Application operations available to the trusted server console."""

from datetime import datetime, time
from typing import Literal

from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.admin_credentials import hash_password, totp_counter
from app.core.db import lock_key
from app.core.errors import InvalidOperation, NotFound
from app.core.security import SecretBox
from app.jobs import queue
from app.models import (
    Admin,
    AdminChallenge,
    AdminPasskey,
    AdminRecoveryCode,
    AdminSession,
    Job,
    Order,
    Panel,
    Payment,
    Role,
    Service,
    User,
)
from app.schemas.admin import WalletAdjustment
from app.services import admin_data, audit, defaults, orders, payment_admins
from app.services.settings import SettingsStore
from app.services.topic_reports import TEHRAN


async def _totp(db: AsyncSession, seed: SecretStr, code: SecretStr) -> int:
    now = await queue.database_now(db)
    counter = totp_counter(seed.get_secret_value(), code.get_secret_value(), now)
    if counter is None:
        raise InvalidOperation("The authenticator code is invalid.")
    return counter


async def create_admin(
    db: AsyncSession,
    cipher: SecretBox,
    username: str,
    role_id: int,
    password: SecretStr,
    seed: SecretStr,
    code: SecretStr,
) -> int:
    payment_admins.validate_owner_identity(username, None)
    payment_admins.validate_owner_password(password)
    counter = await _totp(db, seed, code)
    await lock_key(db, "admin", "roles")
    if await db.get(Role, role_id) is None:
        raise NotFound("Administrator role not found.")
    if await db.scalar(select(Admin.id).where(Admin.username == username)) is not None:
        raise InvalidOperation("That administrator name is in use.")
    row = Admin(
        username=username,
        role_id=role_id,
        password_hash=await hash_password(password),
        totp_secret_enc=cipher.encrypt(seed),
        totp_last_counter=counter,
    )
    db.add(row)
    await db.flush()
    await audit.log(
        db,
        actor=audit.SYSTEM,
        action="admin.create",
        entity="admin",
        entity_id=row.id,
        after={"role_id": row.role_id, "entry_point": "terminal"},
    )
    return row.id


async def recover_admin(
    db: AsyncSession,
    admin_id: int,
    *,
    password: SecretStr | None = None,
    authenticator: tuple[SecretBox, SecretStr, SecretStr] | None = None,
) -> None:
    admin = await db.get(Admin, admin_id, with_for_update=True)
    if admin is None:
        raise NotFound("Administrator not found.")
    action = "admin.sessions_revoked"
    if password is not None:
        payment_admins.validate_owner_password(password)
        admin.password_hash = await hash_password(password)
        action = "admin.password_reset"
    if authenticator is not None:
        cipher, seed, code = authenticator
        counter = await _totp(db, seed, code)
        admin.totp_secret_enc = cipher.encrypt(seed)
        admin.totp_last_counter = counter
        await db.execute(delete(AdminPasskey).where(AdminPasskey.admin_id == admin_id))
        await db.execute(delete(AdminRecoveryCode).where(AdminRecoveryCode.admin_id == admin_id))
        action = "admin.two_factor_reset"
    admin.security_version += 1
    await db.execute(delete(AdminChallenge).where(AdminChallenge.admin_id == admin_id))
    await db.execute(delete(AdminSession).where(AdminSession.admin_id == admin_id))
    await audit.log(
        db,
        actor=audit.SYSTEM,
        action=action,
        entity="admin",
        entity_id=admin_id,
        after={"entry_point": "terminal"},
    )


async def maintenance(db: AsyncSession, enabled: bool) -> None:
    await SettingsStore().set(db, defaults.MAINTENANCE_MODE, enabled, actor=audit.SYSTEM)


async def credit(db: AsyncSession, user_id: int, amount: int, reason: str, key: str) -> int:
    if amount <= 0:
        raise InvalidOperation("Enter a positive Rial amount.")
    row = await admin_data.adjust_wallet(
        db, user_id, WalletAdjustment(amount=amount, reason=reason, key=key), audit.SYSTEM
    )
    return row.balance_after


async def extend(
    db: AsyncSession,
    service_id: int,
    kind: Literal[orders.OrderKind.ADD_DAYS, orders.OrderKind.ADD_TRAFFIC],
    amount: int,
    key: str,
) -> int:
    result = (
        await db.execute(
            select(Service.id, User.telegram_id)
            .join(User, Service.user_id == User.id)
            .where(Service.id == service_id)
        )
    ).one_or_none()
    if result is None:
        raise NotFound("Service not found.")
    order = await orders.gift_adjustment(db, result.telegram_id, result.id, kind, amount, key)
    return order.id


async def dashboard(db: AsyncSession) -> tuple[str, ...]:
    overview = await admin_data.dashboard(db)
    today = (await queue.database_now(db)).astimezone(TEHRAN).date()
    start = datetime.combine(today, time.min, TEHRAN)
    orders_today = await db.scalar(
        select(func.count()).select_from(Order).where(Order.created_at >= start)
    )
    revenue = await db.scalar(
        select(
            func.coalesce(func.sum(func.coalesce(Payment.unique_amount, Payment.amount)), 0)
        ).where(
            Payment.kind == "order",
            Payment.status.in_(("approved", "auto_approved")),
            Payment.captured_at >= start,
        )
    )
    jobs = await db.scalar(
        select(func.count()).select_from(Job).where(Job.status.in_(("pending", "running")))
    )
    healthy = await db.scalar(
        select(func.count()).select_from(Panel).where(Panel.health_state == "healthy")
    )
    stopped = await SettingsStore().get(db, defaults.MAINTENANCE_MODE)
    return (
        f"Today, Tehran: {orders_today or 0} orders · {int(revenue or 0):,} Rial",
        f"Users: {overview.users} · Active services: {overview.active_services}",
        f"Receipts: {overview.pending_reviews} · Queue: {jobs or 0}"
        f" · Failed: {overview.dead_letter_jobs}",
        f"Responsive panels: {healthy or 0} / {sum(overview.panels.values())}",
        f"Manual maintenance: {'on' if stopped else 'off'}",
    )
