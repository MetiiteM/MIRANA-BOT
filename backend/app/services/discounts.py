import re
from datetime import datetime

from sqlalchemy import ColumnElement, Exists, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.jobs import queue
from app.models import (
    Admin,
    DiscountCode,
    DiscountRedemption,
    OperatorScope,
    Order,
    Payment,
    Role,
    User,
)
from app.payments.card_to_card import REVIEW_STATES
from app.services import audit

FUNDED = ("paid", "provisioning", "completed", "failed")


def normalized(raw: str) -> str:
    value = raw.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", value, flags=re.ASCII):
        raise InvalidOperation("Invalid discount code.")
    return value.upper()


def active_payment(order_id: int, now: datetime) -> Exists:
    return exists().where(
        Payment.order_id == order_id,
        or_(
            Payment.status.in_(REVIEW_STATES),
            and_(Payment.status == "pending", Payment.expires_at > now),
        ),
    )


def _reserved(now: datetime) -> ColumnElement[bool]:
    return or_(
        Order.status.in_(FUNDED),
        and_(
            Order.status == "awaiting_payment",
            or_(
                Order.expires_at > now,
                exists().where(Payment.order_id == Order.id, Payment.status.in_(REVIEW_STATES)),
            ),
        ),
    )


async def _operator_cap(
    db: AsyncSession, code: DiscountCode, buyer: User, order: Order, amount: int, now: datetime
) -> int:
    if code.operator_id is None:
        return amount
    if buyer.operator_id != code.operator_id:
        raise InvalidOperation("This discount is not available for this order.")
    await lock_key(db, "operator-discount", str(code.operator_id))
    active = await db.scalar(
        select(Admin.id)
        .join(Role)
        .where(Admin.id == code.operator_id, Admin.status == "active", Role.key == "operator")
    )
    if active is None:
        raise InvalidOperation("This discount is not available for this order.")
    scope = await db.get(OperatorScope, active)
    if scope is not None:
        if scope.max_discount_rial is not None:
            amount = min(amount, scope.max_discount_rial)
        if scope.min_price_rial is not None:
            amount = min(amount, max(0, order.amount - scope.min_price_rial))
        if scope.budget_rial is not None:
            spent = await db.scalar(
                select(func.sum(DiscountRedemption.amount))
                .join(Order, Order.id == DiscountRedemption.order_id)
                .join(DiscountCode, DiscountCode.id == DiscountRedemption.code_id)
                .where(
                    DiscountCode.operator_id == code.operator_id,
                    Order.id != order.id,
                    _reserved(now),
                )
            )
            amount = min(amount, max(0, scope.budget_rial - int(spent or 0)))
    return amount


async def apply(
    db: AsyncSession, user: User, order_id: int, raw: str, *, welcome_required: bool = False
) -> Order:
    await lock_key(db, "discount-user", str(user.id))
    order = await db.get(Order, order_id, with_for_update=True, populate_existing=True)
    if order is None or order.user_id != user.id or order.is_trial:
        raise InvalidOperation("This order cannot use a discount.")
    code = await db.scalar(
        select(DiscountCode).where(DiscountCode.code == normalized(raw)).with_for_update()
    )
    if code is None:
        raise InvalidOperation("The discount code is unavailable.")
    previous = await db.get(DiscountRedemption, order_id)
    now = await queue.database_now(db)
    if (
        order.status != "awaiting_payment"
        or order.expires_at is not None
        and order.expires_at <= now
        or await db.scalar(select(active_payment(order_id, now)))
    ):
        raise InvalidOperation("This order cannot change its discount.")
    if previous is not None and previous.code_id == code.id:
        return order
    if (
        not code.enabled
        or welcome_required
        and (not code.welcome_only or code.operator_id is not None)
        or code.expires_at is not None
        and code.expires_at <= now
        or code.plan_id is not None
        and code.plan_id != order.plan_id
    ):
        raise InvalidOperation("The discount code is unavailable.")
    live = _reserved(now)
    usage = (
        select(func.count())
        .select_from(DiscountRedemption)
        .join(Order, Order.id == DiscountRedemption.order_id)
        .where(DiscountRedemption.code_id == code.id, Order.id != order.id, live)
    )
    used = await db.scalar(usage.where(Order.user_id == user.id))
    if (used or 0) >= code.per_user or (
        code.usage_limit is not None and (await db.scalar(usage) or 0) >= code.usage_limit
    ):
        raise InvalidOperation("The discount usage limit was reached.")
    if code.welcome_only:
        bought = select(Order.id).where(
            Order.user_id == user.id,
            Order.kind == "new",
            Order.is_trial.is_(False),
            Order.id != order.id,
            Order.status.in_(FUNDED),
        )
        other_welcome = (
            select(Order.id)
            .join(DiscountRedemption, DiscountRedemption.order_id == Order.id)
            .join(DiscountCode, DiscountCode.id == DiscountRedemption.code_id)
            .where(Order.user_id == user.id, Order.id != order.id, DiscountCode.welcome_only, live)
        )
        if (
            order.kind != "new"
            or await db.scalar(bought.limit(1))
            or await db.scalar(other_welcome.limit(1))
        ):
            raise InvalidOperation("This offer is reserved for a first purchase.")
    discount = order.amount * code.value // 100 if code.kind == "percent" else code.value
    discount = min(order.amount, await _operator_cap(db, code, user, order, discount, now))
    if discount <= 0:
        raise InvalidOperation("The discount does not apply to this offer.")
    if previous is None:
        db.add(DiscountRedemption(order_id=order.id, code_id=code.id, amount=discount))
    else:
        previous.code_id, previous.amount = code.id, discount
    order.discount, order.final_amount = discount, order.amount - discount
    await audit.log(
        db,
        actor=audit.Actor("user", user.id),
        action="discount.apply",
        entity="order",
        entity_id=order.id,
        after={"code_id": code.id, "discount": discount},
    )
    return order
