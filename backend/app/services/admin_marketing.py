from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import AuthorizationError, InvalidOperation, NotFound
from app.models import Admin, DiscountCode, OperatorScope, Plan, Role, User
from app.schemas import marketing as schema
from app.services import admin_auth, audit, defaults, discounts
from app.services.settings import SettingsStore


async def save_discount(
    db: AsyncSession,
    data: schema.DiscountValue,
    ctx: admin_auth.Current,
    *,
    coupon_id: int | None = None,
) -> DiscountCode:
    code = discounts.normalized(data.code)
    operator = ctx.admin.id if ctx.role_key == "operator" else None
    coupon = await db.get(DiscountCode, coupon_id, with_for_update=True) if coupon_id else None
    if coupon_id is not None and (
        coupon is None or operator is not None and coupon.operator_id != operator
    ):
        raise NotFound("Discount not found.")
    if (
        data.kind == "percent"
        and data.value > 100
        or data.usage_limit is not None
        and data.per_user > data.usage_limit
    ):
        raise InvalidOperation("Check the discount amount and usage limits.")
    if operator is not None and data.welcome_only:
        raise AuthorizationError("Only marketing administrators can configure welcome offers.")
    if data.plan_id is not None and await db.get(Plan, data.plan_id) is None:
        raise InvalidOperation("Choose an existing plan.")
    fields = data.model_dump(exclude={"code"})
    if coupon is None:
        coupon = DiscountCode(code=code, operator_id=operator, **fields)
        db.add(coupon)
    else:
        if coupon.code != code:
            raise InvalidOperation("Create a new code to use a different name.")
        for field, value in fields.items():
            setattr(coupon, field, value)
    await db.flush()
    await audit.log(
        db,
        actor=ctx.actor,
        action="discount.save",
        entity="discount",
        entity_id=coupon.id,
        after={"kind": coupon.kind, "enabled": coupon.enabled, "value": coupon.value},
    )
    return coupon


async def policy(db: AsyncSession) -> schema.Policy:
    store = SettingsStore()
    return schema.Policy(
        referrals=await store.get(db, defaults.REFERRAL_PROGRAM),
        welcome_code=await store.get(db, defaults.WELCOME_DISCOUNT),
        campaigns=await store.get(db, defaults.JOIN_CAMPAIGNS),
    )


async def validate_welcome_code(db: AsyncSession, value: str) -> str:
    if value:
        value = discounts.normalized(value)
        code = await db.scalar(
            select(DiscountCode.id).where(
                DiscountCode.code == value,
                DiscountCode.welcome_only,
                DiscountCode.operator_id.is_(None),
            )
        )
        if code is None:
            raise InvalidOperation("Select a global first-purchase discount.")
    return value


async def save_policy(db: AsyncSession, data: schema.Policy, actor: audit.Actor) -> schema.Policy:
    data.welcome_code = await validate_welcome_code(db, data.welcome_code)
    store = SettingsStore()
    await store.set(db, defaults.REFERRAL_PROGRAM, data.referrals, actor=actor)
    await store.set(db, defaults.WELCOME_DISCOUNT, data.welcome_code, actor=actor)
    await store.set(db, defaults.JOIN_CAMPAIGNS, data.campaigns, actor=actor)
    return data


async def require_operator(db: AsyncSession, admin_id: int) -> None:
    row = await db.scalar(
        select(Admin.id).join(Role).where(Admin.id == admin_id, Role.key == "operator")
    )
    if row is None:
        raise NotFound("Operator not found.")


async def set_limits(
    db: AsyncSession, admin_id: int, data: schema.OperatorLimits, actor: audit.Actor
) -> None:
    await require_operator(db, admin_id)
    await lock_key(db, "operator-discount", str(admin_id))
    await db.merge(OperatorScope(admin_id=admin_id, **data.model_dump()))
    await audit.log(
        db,
        actor=actor,
        action="operator.limits",
        entity="admin",
        entity_id=admin_id,
        after=data.model_dump(mode="json"),
    )


async def assign(
    db: AsyncSession, user_id: int, operator_id: int | None, actor: audit.Actor
) -> None:
    if operator_id is not None:
        await require_operator(db, operator_id)
    user = await db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise NotFound("User not found.")
    previous, user.operator_id = user.operator_id, operator_id
    await audit.log(
        db,
        actor=actor,
        action="operator.assign",
        entity="user",
        entity_id=user.id,
        before={"operator_id": previous},
        after={"operator_id": operator_id},
    )
