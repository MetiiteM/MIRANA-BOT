import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.errors import InvalidOperation
from app.core.security import SecretBox
from app.jobs import queue
from app.models import DiscountCode, DiscountRedemption, Order, ReferralReward, Service, User
from app.services import audit, checkout, defaults, discounts, ledger, orders, referrals
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    callback_for,
    callback_payload,
    command_payload,
    feed,
    init_bot,
)
from tests.integration.test_commerce import CHAT, Sessions, configure, first_callback

pytestmark = pytest.mark.asyncio


async def test_discount_caps_concurrent_use_and_expired_quote_releases_slot(
    sessions: Sessions,
) -> None:
    _, _, settings = await init_bot(sessions)
    _, plan, location, _ = await configure(sessions, SecretBox(settings))
    async with sessions.begin() as db:
        db.add_all(
            [
                User(telegram_id=CHAT),
                User(telegram_id=CHAT + 1),
                DiscountCode(code="ONE", kind="percent", value=25, plan_id=plan, usage_limit=1),
            ]
        )
    async with sessions.begin() as db:
        quotes = [
            await orders.quote_new(db, CHAT + index, plan, location, f"coupon-order:{index}")
            for index in range(2)
        ]
        ids = [order.id for order in quotes]

    async def apply(index: int) -> int | None:
        try:
            async with sessions.begin() as db:
                user = (
                    await db.scalars(select(User).where(User.telegram_id == CHAT + index))
                ).one()
                row = await discounts.apply(db, user, ids[index], "one")
                return row.final_amount
        except InvalidOperation:
            return None

    won = await asyncio.gather(apply(0), apply(1))
    assert won.count(375_000) == 1 and won.count(None) == 1
    winner = won.index(375_000)
    assert await apply(winner) == 375_000
    async with sessions.begin() as db:
        first = await db.get_one(Order, ids[winner])
        first.expires_at = await queue.database_now(db) - timedelta(seconds=1)
    assert await apply(1 - winner) == 375_000
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(DiscountRedemption)) == 2


async def test_bot_discount_is_applied_before_checkout_and_welcome_is_automatic(
    sessions: Sessions,
) -> None:
    ticks = iter(range(100))
    from app.bot.middleware import Throttle

    runtime, telegram, settings = await init_bot(
        sessions, throttle=Throttle(lambda: float(next(ticks)))
    )
    _, _, _, _ = await configure(sessions, SecretBox(settings))
    async with sessions.begin() as db:
        db.add_all(
            [
                DiscountCode(code="NEW", kind="percent", value=10, welcome_only=True),
                DiscountCode(code="SALE", kind="fixed", value=200_000),
            ]
        )
        await SettingsStore().set(db, defaults.WELCOME_DISCOUNT, "NEW", actor=audit.SYSTEM)
    await feed(runtime, command_payload(1))
    await feed(runtime, callback_payload(2, callback_for(telegram.screens[-1], "🛒 خرید اشتراک")))
    await feed(runtime, callback_payload(3, first_callback(telegram.screens[-1])))
    await feed(runtime, callback_payload(4, first_callback(telegram.screens[-1])))
    name = command_payload(10, "Promo config")
    del name["message"]["entities"]
    await feed(runtime, name)
    assert "تخفیف" in telegram.screens[-1].text
    await feed(
        runtime, callback_payload(5, callback_for(telegram.screens[-1], "وارد کردن کد تخفیف"))
    )
    text = command_payload(6, "sale")
    del text["message"]["entities"]
    await feed(runtime, text)
    async with sessions() as db:
        (order,) = await db.scalars(select(Order))
        assert (order.amount, order.discount, order.final_amount) == (500_000, 200_000, 300_000)


async def test_referred_wallet_and_day_rewards_are_idempotent(sessions: Sessions) -> None:
    runtime, _, settings = await init_bot(sessions)
    _, plan, location, harness = await configure(sessions, SecretBox(settings))
    store = SettingsStore()
    await feed(runtime, command_payload(1))
    async with sessions.begin() as db:
        inviter, _ = await referrals.invitation(db, CHAT)
        await store.set(
            db,
            defaults.REFERRAL_PROGRAM,
            defaults.ReferralProgram(kind="wallet"),
            actor=audit.SYSTEM,
        )

    async def purchase(telegram_id: int, key: str) -> int:
        async with sessions.begin() as db:
            user = (await db.scalars(select(User).where(User.telegram_id == telegram_id))).one()
            await ledger.credit(db, user.id, 500_000, reason="test", idempotency_key=key)
            order = await orders.quote_new(db, telegram_id, plan, location, f"order:{key}")
            paid = await checkout.pay_wallet(db, telegram_id, order.id)
            assert paid.service_id is not None
            service_id = paid.service_id
        await harness.job(orders.PROVISION, harness.service.apply_order)
        return service_id

    own_service = await purchase(CHAT, "referrer-purchase")
    await harness.job(referrals.AWARD, referrals.award)
    for index, kind in enumerate(("wallet", "days"), start=1):
        newcomer = CHAT + index
        update = command_payload(index + 1, f"/start ref_{inviter}")
        update["message"]["from"] = {**update["message"]["from"], "id": newcomer}
        update["message"]["chat"] = {**update["message"]["chat"], "id": newcomer}
        async with sessions.begin() as db:
            policy = defaults.ReferralProgram(kind="wallet" if kind == "wallet" else "days")
            await store.set(db, defaults.REFERRAL_PROGRAM, policy, actor=audit.SYSTEM)
        await feed(runtime, update)
        await purchase(newcomer, f"referred-{index}")
        job_id = await harness.job(referrals.AWARD, referrals.award)
        async with sessions.begin() as db:
            from app.models import Job

            await referrals.award(db, await db.get_one(Job, job_id))
    async with sessions.begin() as db:
        assert len(list(await db.scalars(select(ReferralReward)))) == 2
        user = (await db.scalars(select(User).where(User.telegram_id == CHAT))).one()
        assert await ledger.balance(db, user.id) == 100_000
        service = await db.get_one(Service, own_service)
        expiry = service.expires_at
        claim = await referrals.claim_days(db, CHAT, own_service, "claim-once")
        assert claim == await referrals.claim_days(db, CHAT, own_service, "claim-once")
    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions() as db:
        service = await db.get_one(Service, own_service)
        assert expiry is not None and service.expires_at == expiry + timedelta(days=7)


async def test_join_campaign_checks_only_active_time_window(sessions: Sessions) -> None:
    runtime, telegram, _ = await init_bot(sessions)
    now = datetime.now(UTC)
    store = SettingsStore()
    for index, shift in enumerate((timedelta(days=1), -timedelta(hours=1))):
        async with sessions.begin() as db:
            await store.set(
                db,
                defaults.JOIN_CAMPAIGNS,
                [
                    {
                        "channel": "@campaign",
                        "starts_at": now + shift,
                        "ends_at": now + shift + timedelta(hours=2),
                    }
                ],
                actor=audit.SYSTEM,
            )
        await feed(runtime, command_payload(index + 1))
    assert (
        telegram.sends[0].text.replace("<b>", "").replace("</b>", "")
        == defaults.TEXTS["welcome"]["fa"]
    )
    assert telegram.sends[-1].text == defaults.TEXTS["join_required"]["fa"]
