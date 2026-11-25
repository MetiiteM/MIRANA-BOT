import re
from secrets import token_urlsafe

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.models import Job, Order, ReferralReward, User
from app.services import audit, catalog, defaults, ledger, orders
from app.services.settings import SettingsStore

AWARD = "marketing.referral_reward"


async def inviter(db: AsyncSession, telegram_id: int, payload: str) -> int | None:
    if not re.fullmatch(r"ref_[A-Za-z0-9_-]{24}", payload):
        return None
    return await db.scalar(
        select(User.id).where(
            User.invite_code == payload[4:],
            User.status == "active",
            User.telegram_id != telegram_id,
        )
    )


async def invitation(db: AsyncSession, telegram_id: int) -> tuple[str, int]:
    user = await catalog.user_for(db, telegram_id)
    user = await db.get_one(User, user.id, with_for_update=True, populate_existing=True)
    if not user.invite_code:
        user.invite_code = token_urlsafe(18)
    count = await db.scalar(
        select(func.count()).select_from(User).where(User.referred_by == user.id)
    )
    return user.invite_code, count or 0


async def award(db: AsyncSession, job: Job) -> None:
    order_id = job.payload.get("order_id")
    if type(order_id) is not int:
        raise InvalidOperation("Invalid referral purchase.")
    order = await db.get(Order, order_id)
    if (
        order is None
        or order.kind != "new"
        or order.is_trial
        or order.status != "completed"
        or orders.intent_for(order).staging_only
    ):
        return
    program = await SettingsStore().get(db, defaults.REFERRAL_PROGRAM)
    if program.kind == "off" or order.final_amount < program.minimum_rial:
        return
    buyer = await db.get_one(User, order.user_id)
    if buyer.referred_by is None or buyer.referred_by == buyer.id or buyer.status != "active":
        return
    await lock_key(db, "referral-reward", str(buyer.referred_by))
    referrer = await db.get(User, buyer.referred_by)
    if (
        referrer is None
        or referrer.status != "active"
        or await db.get(ReferralReward, buyer.id) is not None
    ):
        return
    count = await db.scalar(
        select(func.count())
        .select_from(ReferralReward)
        .where(ReferralReward.referrer_id == referrer.id)
    )
    if (count or 0) >= program.max_rewards:
        return
    reward = ReferralReward(
        referred_id=buyer.id,
        referrer_id=referrer.id,
        purchase_id=order.id,
        kind=program.kind,
        value=program.wallet_rial if program.kind == "wallet" else program.days,
    )
    db.add(reward)
    if program.kind == "wallet":
        await ledger.credit(
            db, referrer.id, reward.value, reason="referral", idempotency_key=f"referral:{buyer.id}"
        )
    await audit.log(
        db,
        actor=audit.SYSTEM,
        action="referral.award",
        entity="user",
        entity_id=referrer.id,
        after={"purchase_id": order.id, "kind": reward.kind, "value": reward.value},
    )


def day_rewards(user_id: int) -> Select[ReferralReward]:
    return (
        select(ReferralReward)
        .outerjoin(Order, Order.id == ReferralReward.claim_order_id)
        .where(
            ReferralReward.referrer_id == user_id,
            ReferralReward.kind == "days",
            (ReferralReward.claim_order_id.is_(None) | (Order.status == "failed")),
        )
        .order_by(ReferralReward.created_at, ReferralReward.referred_id)
    )


async def claim_days(db: AsyncSession, telegram_id: int, service_id: int, key: str) -> int:
    user = await catalog.user_for(db, telegram_id)
    await lock_key(db, "referral-reward", str(user.id))
    existing = await db.scalar(
        select(Order).where(Order.idempotency_key == key, Order.user_id == user.id)
    )
    if existing is not None:
        return existing.id
    reward = await db.scalar(day_rewards(user.id).limit(1).with_for_update(of=ReferralReward))
    if reward is None:
        raise InvalidOperation("There are no referral days to redeem.")
    order = await orders.gift_days(db, telegram_id, service_id, reward.value, key)
    reward.claim_order_id = order.id
    await audit.log(
        db,
        actor=audit.Actor("user", user.id),
        action="referral.claim_days",
        entity="order",
        entity_id=order.id,
        after={"days": reward.value},
    )
    return order.id
