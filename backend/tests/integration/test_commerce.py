from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import pytest
from aiogram.methods import DeleteMessage, EditMessageText, SendMessage, SendPhoto
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.middleware import Throttle
from app.bot.notifications import TelegramDelivery
from app.bot.service_media import gigabytes, jalali_date
from app.core.errors import CommerceError, TrialCooldown
from app.core.security import SecretBox
from app.jobs import queue
from app.jobs.worker import Handler, execute_claim
from app.models import Job, Order, Panel, Plan, PlanLocation, Service, ServiceEvent, User
from app.panels.base import PanelDriver
from app.panels.xui.config import XuiCredentials
from app.panels.xui.driver import open_xui
from app.schemas.admin import PlanValue
from app.services import (
    admin_catalog,
    audit,
    catalog,
    connection_guide,
    defaults,
    femify,
    ledger,
    orders,
    panels,
    provisioning,
    subscriptions,
    topic_reports,
)
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    callback_for,
    callback_payload,
    command_payload,
    feed,
    init_bot,
    text_payload,
)
from tests.panel_fake import BASE_URL, FakeXui

pytestmark = pytest.mark.asyncio
Sessions = async_sessionmaker[AsyncSession]
CHAT = 75001


async def configure(
    sessions: Sessions, cipher: SecretBox, *, base: str = "https://subscription.example.invalid"
) -> tuple[int, int, int, ProvisioningHarness]:
    fake = FakeXui()
    creds = XuiCredentials(
        username=SecretStr("fake-user"),
        password=SecretStr("fake-password"),
        identity_key=SecretStr("synthetic-key-" * 4 + base),
        subscription_base_url=base,
    )
    async with sessions.begin() as session:
        panel_id = await panels.register_xui(
            session,
            name="Isolated fake",
            url=BASE_URL,
            credentials=creds,
            cipher=cipher,
            actor=audit.SYSTEM,
            is_staging=True,
        )
        panel = await session.get(Panel, panel_id)
        assert panel is not None
        plan_id, location_id = await catalog.add_demo_catalog(session, panel, "1")
        assert await catalog.add_demo_catalog(session, panel, "1") == (plan_id, location_id)

    @asynccontextmanager
    async def driver(panel: Panel, _: SecretBox) -> AsyncIterator[PanelDriver]:
        assert panel.is_staging
        async with open_xui(BASE_URL, creds, transport=fake.transport()) as handle:
            yield handle

    return (
        panel_id,
        plan_id,
        location_id,
        ProvisioningHarness(sessions, fake, provisioning.Provisioning(cipher, driver)),
    )


class ProvisioningHarness:
    def __init__(
        self, sessions: Sessions, fake: FakeXui, service: provisioning.Provisioning
    ) -> None:
        self.sessions = sessions
        self.fake = fake
        self.service = service

    async def job(self, kind: str, handler: Handler, *, succeeds: bool = True) -> int:
        async with self.sessions.begin() as session:
            claim = await queue.claim(session, "test-worker", [kind])
        assert claim is not None
        assert await execute_claim(self.sessions, claim, {kind: handler}) is succeeds
        return claim.job_id

    async def retry_after_remote_write(self, handler: Handler) -> None:
        async def interrupted(session: AsyncSession, job: Job) -> None:
            await handler(session, job)
            raise RuntimeError("Simulated interruption after remote write")

        job_id = await self.job(orders.PROVISION, interrupted, succeeds=False)
        async with self.sessions.begin() as session:
            await session.execute(update(Job).where(Job.id == job_id).values(run_at=func.now()))
        await self.job(orders.PROVISION, handler)


async def test_bot_purchase_replays_provisioning_and_delivers_qr(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert gigabytes(100_000_000) == "0.1"
    assert gigabytes(1_000_000) == "0.001"
    ticks = iter(range(100))
    runtime, stub, config = await init_bot(sessions, throttle=Throttle(lambda: float(next(ticks))))
    config = config.model_copy(
        update={"app_environment": "development", "enable_dev_payments": True}
    )
    cipher = SecretBox(config)
    _, plan_id, _, harness = await configure(sessions, cipher)
    async with sessions.begin() as session:
        plan = await session.get_one(Plan, plan_id)
        plan.name = "50 گیگ 30 روز"
        plan.traffic_bytes = 50 * 1_000_000_000
        await SettingsStore().set(
            session, defaults.CONFIG_STATS_MODE, "separate", actor=audit.SYSTEM
        )
        await SettingsStore().set(session, defaults.CONFIG_PREFIX, "Femify", actor=audit.SYSTEM)
        await SettingsStore().set(session, defaults.CONFIG_SUFFIX, "VIP", actor=audit.SYSTEM)
    await feed(runtime, command_payload(1))
    home = stub.screens[-1]
    await feed(runtime, callback_payload(2, callback_for(home, "🛒 خرید اشتراک")))
    plans = stub.screens[-1].reply_markup
    assert isinstance(plans, InlineKeyboardMarkup)
    label = plans.inline_keyboard[0][0].text
    assert label.count("روز") == 1 and label.startswith("50 گیگ 30 روز · ")
    assert "گیگابایت" not in label and "تومان" in label
    for update_id, style in ((80, "both"), (81, "details")):
        async with sessions.begin() as session:
            await SettingsStore().set(
                session, defaults.PLAN_BUTTON_STYLE, style, actor=audit.SYSTEM
            )
        await feed(runtime, callback_payload(update_id, callback_for(home, "🛒 خرید اشتراک")))
        buttons = stub.screens[-1].reply_markup
        assert isinstance(buttons, InlineKeyboardMarkup)
        label = buttons.inline_keyboard[0][0].text
        assert "50 گیگابایت" in label and "30 روز" in label and "تومان" in label
        assert ("50 گیگ 30 روز ·" in label) is (style == "both")
    await feed(runtime, callback_payload(3, first_callback(stub.screens[-1])))
    assert "50 گیگابایت" in stub.screens[-1].text
    location = first_callback(stub.screens[-1])
    await feed(runtime, callback_payload(4, location))
    await feed(runtime, callback_payload(5, location))
    assert "نام کانفیگ" in stub.screens[-1].text
    assert callback_for(stub.screens[-1], "🎲 نام تصادفی")
    await feed(runtime, text_payload(25, "bad#name"))
    assert "نویسه" in stub.screens[-1].text
    await feed(runtime, text_payload(26, "خانه ۲"))
    await feed(runtime, text_payload(26, "خانه ۲"))
    config_name = "Femify-خانه ۲-VIP"
    assert config_name in stub.screens[-1].text
    assert "در انتظار پرداخت" in stub.screens[-1].text
    quote_back = callback_for(stub.screens[-1], "بازگشت")
    await feed(runtime, callback_payload(10, quote_back))
    assert "موقعیت سرور" in stub.screens[-1].text
    await feed(runtime, callback_payload(11, quote_back))
    assert len(stub.sends) == 1
    async with sessions.begin() as session:
        (order,) = list(await session.scalars(select(Order)))
        await SettingsStore().set(session, defaults.CONFIG_SUFFIX, "NEW", actor=audit.SYSTEM)
        assert await orders.mark_dev_paid(session, order.id, config) == "paid"
        service_id = order.service_id
        assert service_id is not None
    await harness.retry_after_remote_write(harness.service.apply_order)
    assert harness.fake.mutations["add"] == 1
    async with sessions() as session:
        service = await session.get(Service, service_id)
        assert service is not None and service.status == "active"
        assert service.sub_url_token is not None and "example.invalid" not in service.sub_url_token
        assert service.client_ref_enc is not None
        assert service.config_name == config_name
        assert subscriptions.client_ref(service, cipher).email == config_name
        assert (await session.scalars(select(ServiceEvent.kind))).all() == ["new"]
    delivery = TelegramDelivery(runtime.bot, config, cipher)
    await harness.job(subscriptions.NOTIFY, delivery.send)
    photo = stub.requests[-1]
    assert isinstance(photo, SendPhoto) and isinstance(photo.photo, BufferedInputFile)
    assert photo.photo.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert photo.caption and "https://subscription.example.invalid/" in photo.caption
    assert config_name in photo.caption
    assert "باقی‌مانده: 50 GB" in photo.caption
    assert "اسکن" in photo.caption
    await feed(runtime, callback_payload(6, callback_for(home, "📦 سرویس‌های من")))
    await feed(runtime, callback_payload(7, first_callback(stub.screens[-1])))
    detail = stub.screens[-1]
    assert "حجم باقی‌مانده" in detail.text and "فعال" in detail.text
    assert config_name in detail.text
    keyboard = detail.reply_markup
    assert isinstance(keyboard, InlineKeyboardMarkup)
    copy, qr = keyboard.inline_keyboard[0]
    assert copy.copy_text is not None and copy.copy_text.text.startswith(
        "https://subscription.example.invalid/"
    )
    assert qr.callback_data is not None
    await feed(runtime, callback_payload(12, qr.callback_data))
    photo_screen = stub.requests[-1]
    assert isinstance(photo_screen, SendPhoto)
    assert isinstance(photo_screen.reply_markup, InlineKeyboardMarkup)
    close = photo_screen.reply_markup.inline_keyboard[0][0].callback_data
    assert close is not None
    await feed(runtime, callback_payload(13, close, photo=True))
    await feed(runtime, callback_payload(14, close, photo=True))
    assert isinstance(stub.requests[-1], DeleteMessage)
    assert len(stub.sends) == 1

    bare_link = "vless://fixture@example.invalid:443?security=tls"
    direct_link = f"{bare_link}#{quote(config_name, safe='')}"

    async def config_from_panel(url: str, client_id: str) -> str:
        assert url.startswith("https://subscription.example.invalid/") and client_id
        return f"{bare_link}#Example"

    monkeypatch.setattr(subscriptions, "fetch_config", config_from_panel)
    async with sessions.begin() as session:
        plan = await session.get_one(Plan, plan_id)
        service = await session.get_one(Service, service_id)
        await SettingsStore().set(session, defaults.LINK_DELIVERY, "config", actor=audit.SYSTEM)
        assert await subscriptions.link_delivery(session, service) == "config"
        plan.link_delivery = "subscription"
        assert await subscriptions.link_delivery(session, service) == "subscription"
        await subscriptions.set_link_delivery(session, service_id, "config", audit.SYSTEM)
        assert await subscriptions.link_delivery(session, service) == "config"

    await feed(runtime, callback_payload(15, callback_for(home, "📦 سرویس‌های من")))
    await feed(runtime, callback_payload(16, first_callback(stub.screens[-1])))
    direct = stub.screens[-1]
    assert direct.reply_markup is not None
    assert "https://subscription.example.invalid/" not in direct.reply_markup.model_dump_json()
    await feed(runtime, callback_payload(17, callback_for(direct, "نمایش لینک کانفیگ")))
    assert stub.screens[-1].text and direct_link in stub.screens[-1].text
    assert "https://subscription.example.invalid/" not in stub.screens[-1].text
    await feed(runtime, callback_payload(18, callback_for(direct, "کد اتصال QR")))
    config_photo = stub.requests[-1]
    assert isinstance(config_photo, SendPhoto) and config_photo.caption == direct_link
    async with sessions() as session:
        notice = (await session.scalars(select(Job).where(Job.type == subscriptions.NOTIFY))).one()
        await delivery.send(session, notice)
    config_notice = stub.requests[-1]
    assert isinstance(config_notice, SendPhoto) and config_notice.caption
    assert (
        direct_link in config_notice.caption
        and "https://subscription.example.invalid/" not in config_notice.caption
    )

    await feed(runtime, callback_payload(8, callback_for(detail, "حذف سرویس")))
    async with sessions() as session:
        service = await session.get(Service, service_id)
        assert service is not None and not service.deletion_requested
    await feed(runtime, callback_payload(9, callback_for(stub.screens[-1], "تأیید")))
    await harness.job(subscriptions.DELETE, harness.service.delete)
    assert harness.fake.mutations["delete"] == 1
    async with sessions() as session:
        service = await session.get(Service, service_id)
        assert service is not None and service.status == "deleted" and service.sub_url_token is None


async def test_femify_drafts_publish_to_their_own_family(sessions: Sessions) -> None:
    ticks = iter(range(100))
    runtime, stub, config = await init_bot(sessions, throttle=Throttle(lambda: float(next(ticks))))
    async with sessions.begin() as session:
        assert await femify.prepare(session) == 12
    async with sessions() as session:
        drafts = (await session.scalars(select(Plan).order_by(Plan.sort))).all()
        assert [(plan.tags[0], plan.duration_days, plan.traffic_bytes) for plan in drafts] == [
            (f"family:{key}", days, size * 1_000_000_000)
            for key, days, sizes in (
                ("softie", 7, (1, 2, 5, 10)),
                ("cutie-plus", 30, (5, 10, 25, 50)),
                ("princess", 45, (50, 100, 150, 200)),
            )
            for size in sizes
        ]
        assert all(not plan.enabled and not plan.is_test and plan.price == 0 for plan in drafts)

    await feed(runtime, command_payload(1))
    home = stub.screens[-1]
    assert "به دنیای فمیفای" in home.text
    buy = callback_for(home, "🛍 خرید اشتراک")
    assert isinstance(home.reply_markup, InlineKeyboardMarkup)
    assert [button.text for button in home.reply_markup.inline_keyboard[1]] == [
        "💗 سرویس‌های من",
        "💳 کیف پول",
    ]
    assert callback_for(home, "💌 پشتیبانی")
    await feed(runtime, callback_payload(2, buy))
    families = stub.screens[-1]
    assert isinstance(families.reply_markup, InlineKeyboardMarkup)
    assert [row[0].text for row in families.reply_markup.inline_keyboard] == [
        "🎀 Softie",
        "🐾 Cutie Plus",
        "👑 Princess",
        "بازگشت",
    ]
    softie = callback_for(families, "🎀 Softie")
    await feed(runtime, callback_payload(3, softie))
    assert "این خانواده هنوز برای خرید باز نشده" in stub.screens[-1].text
    await feed(runtime, callback_payload(4, callback_for(stub.screens[-1], "بازگشت")))
    assert stub.screens[-1].text == families.text

    _, _, location_id, _ = await configure(sessions, SecretBox(config))
    draft = drafts[0]
    data = PlanValue(
        name=draft.name,
        duration_days=draft.duration_days,
        traffic_bytes=draft.traffic_bytes,
        price=0,
        tags=draft.tags,
        location_ids=[location_id],
    )
    async with sessions.begin() as session:
        with pytest.raises(admin_catalog.CatalogInputError) as error:
            await admin_catalog.save_plan(session, data, audit.SYSTEM, plan_id=draft.id)
        assert error.value.code == "catalog_family_price_required"
        data.price = 500_000
        await admin_catalog.save_plan(session, data, audit.SYSTEM, plan_id=draft.id)
    async with sessions.begin() as session:
        assert await femify.prepare(session) == 0
        plan = await session.get_one(Plan, draft.id)
        assert plan.enabled and plan.price == 500_000

    await feed(runtime, callback_payload(5, softie))
    products = stub.screens[-1]
    assert "7 روز" in products.text
    assert isinstance(products.reply_markup, InlineKeyboardMarkup)
    assert [row[0].text for row in products.reply_markup.inline_keyboard] == [
        "1 گیگابایت · 50,000 تومان",
        "بازگشت",
    ]
    await feed(runtime, callback_payload(6, first_callback(products)))
    locations = stub.screens[-1]
    await feed(runtime, callback_payload(7, callback_for(locations, "بازگشت")))
    assert products.text == stub.screens[-1].text
    await feed(runtime, callback_payload(8, first_callback(products)))
    await feed(runtime, callback_payload(9, first_callback(stub.screens[-1])))
    await feed(runtime, text_payload(11, "Softie config"))
    assert "50,000 تومان" in stub.screens[-1].text
    async with sessions() as session:
        (order,) = (await session.scalars(select(Order))).all()
        intent = orders.intent_for(order)
        assert order.amount == 500_000 and intent.offer.plan_id == draft.id
        assert intent.config_name is not None
        assert intent.config_name.startswith("Femify - Softie config-")
        assert intent.config_name.removeprefix("Femify - Softie config-").isdigit()


def first_callback(message: SendMessage | EditMessageText) -> str:
    markup = message.reply_markup
    assert isinstance(markup, InlineKeyboardMarkup)
    value = markup.inline_keyboard[0][0].callback_data
    assert isinstance(value, str)
    return value


async def test_adjustments_keep_absolute_targets_and_cooldown_is_serial(sessions: Sessions) -> None:
    _, _, config = await init_bot(sessions)
    config = config.model_copy(
        update={"app_environment": "development", "enable_dev_payments": True}
    )
    cipher = SecretBox(config)
    panel_id, plan_id, location_id, harness = await configure(sessions, cipher)
    async with sessions.begin() as session:
        await SettingsStore().set(
            session,
            defaults.ADMIN_TOPICS,
            defaults.TopicRoutes(
                sales=defaults.TopicDestination(chat_id=-1001234567890, thread_id=7)
            ),
            actor=audit.SYSTEM,
        )
        session.add_all([User(telegram_id=CHAT), User(telegram_id=CHAT + 1)])
        await session.flush()
        order = await orders.quote_new(session, CHAT, plan_id, location_id, "quote")
        order_id = order.id
        new_rial = order.final_amount
        panel = await session.get(Panel, panel_id)
        assert panel is not None
        panel.is_staging = False
        await session.flush()
        with pytest.raises(CommerceError, match="staging"):
            await orders.mark_dev_paid(session, order_id, config)
        panel.is_staging = True
        await session.flush()
        with pytest.raises(CommerceError, match="development"):
            await orders.mark_dev_paid(
                session, order_id, config.model_copy(update={"app_environment": "production"})
            )
        await orders.mark_dev_paid(session, order_id, config)
        service_id = order.service_id
        assert service_id is not None
    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions.begin() as session:
        service = await session.get(Service, service_id)
        assert service is not None and service.expires_at and service.traffic_total
        expiry, quota = service.expires_at, service.traffic_total
        renew = await orders.quote_adjustment(
            session, CHAT, service.id, orders.OrderKind.RENEW, "renew"
        )
        renew_rial = renew.final_amount
        await orders.mark_dev_paid(session, renew.id, config)
        with pytest.raises(CommerceError):
            await subscriptions.request_delete(session, CHAT + 1, service.id, "foreign-delete")
        with pytest.raises(CommerceError):
            await subscriptions.request_delete(session, CHAT, service.id, "delete-during-renew")
    await harness.retry_after_remote_write(harness.service.apply_order)
    assert harness.fake.mutations["update"] == 1
    async with sessions.begin() as session:
        service = await session.get(Service, service_id)
        assert service is not None and service.expires_at == expiry + timedelta(days=30)
        assert service.traffic_total == 2 * quota
        user = await catalog.user_for(session, CHAT)
        await ledger.credit(session, user.id, 120_000, reason="topup", idempotency_key="live-topup")
        await ledger.debit(session, user.id, 1_000, reason="purchase", idempotency_key="live-debit")
        now = await queue.database_now(session)
        totals = await topic_reports.totals(session, now - timedelta(hours=1), now)
        assert totals == {
            "new_count": 1,
            "new_rial": new_rial,
            "renew_count": 1,
            "renew_rial": renew_rial,
            "topup_count": 1,
            "topup_rial": 120_000,
        }
        events = list(await session.scalars(select(Job).where(Job.type == topic_reports.DELIVER)))
        assert {job.payload["template"] for job in events} == {"topic_sale_new", "topic_sale_renew"}
        assert len(events) == 2 and all(job.payload["thread_id"] == 7 for job in events)
        assert all(
            {"customer", "plan", "specs", "config"} <= set(job.payload["values"]) for job in events
        )
        trial = Plan(
            name="Trial", duration_days=1, traffic_bytes=1_000_000_000, price=0, is_test=True
        )
        session.add(trial)
        await session.flush()
        session.add(PlanLocation(plan_id=trial.id, location_id=location_id))
        await SettingsStore().set(session, defaults.TRIAL_PLAN_ID, trial.id, actor=audit.SYSTEM)

    async def claim(key: str) -> str:
        try:
            async with sessions.begin() as session:
                return (await orders.claim_trial(session, CHAT, key, development=True)).status
        except TrialCooldown:
            return "cooldown"

    assert sorted(await asyncio.gather(claim("trial-a"), claim("trial-b"))) == ["cooldown", "paid"]


async def test_usage_warning_and_dead_order_alert_are_deduplicated(sessions: Sessions) -> None:
    _, _, config = await init_bot(sessions)
    config = config.model_copy(
        update={"app_environment": "development", "enable_dev_payments": True}
    )
    panel_id, plan_id, location_id, harness = await configure(sessions, SecretBox(config))
    async with sessions.begin() as session:
        session.add(User(telegram_id=CHAT))
        await session.flush()
        order = await orders.quote_new(session, CHAT, plan_id, location_id, "first")
        await orders.mark_dev_paid(session, order.id, config)
        service_id = order.service_id
        assert service_id is not None
    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions.begin() as session:
        service = await session.get(Service, service_id)
        assert service is not None and service.traffic_total
        service.expires_at = datetime.now(UTC) + timedelta(days=1)
        inbound, _ = harness.fake.rows(1)
        ref = subscriptions.client_ref(service, harness.service.cipher)
        stats = next(row for row in inbound["clientStats"] if row["email"] == ref.email)
        stats["up"] = service.traffic_total
        other = await orders.quote_new(session, CHAT, plan_id, location_id, "second")
        other_id = other.id
        await orders.mark_dev_paid(session, other_id, config)
        await session.execute(
            update(Job).where(Job.dedupe_key == f"order:{other.id}").values(max_attempts=1)
        )
        await SettingsStore().set(
            session, defaults.ALERT_CHAT_IDS, [CHAT + 100], actor=audit.SYSTEM
        )
        for _ in range(2):
            await queue.enqueue(session, provisioning.SYNC, {"panel_id": panel_id})
            await queue.enqueue(session, provisioning.MAINTAIN, {})

    async def no_panel(_: AsyncSession, __: Job) -> None:
        raise RuntimeError("Synthetic panel failure")

    await harness.job(orders.PROVISION, no_panel, succeeds=False)
    for _ in range(2):
        await harness.job(provisioning.SYNC, harness.service.sync)
        await harness.job(provisioning.MAINTAIN, harness.service.maintain)
    async with sessions() as session:
        other = await session.get(Order, other_id)
        assert other is not None and other.status == "failed"
        pending = await session.scalars(select(Job.payload).where(Job.type == subscriptions.NOTIFY))
        assert sorted(row["kind"] for row in pending) == [
            "admin",
            "expiry",
            "failed",
            "ready",
            "traffic",
        ]
    assert jalali_date(datetime(2026, 11, 24, 21, tzinfo=UTC)) == "1405-09-04"


async def test_random_affix_stats_modes_and_polished_delivery(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, stub, config = await init_bot(sessions)
    config = config.model_copy(
        update={"app_environment": "development", "enable_dev_payments": True}
    )
    cipher = SecretBox(config)
    _, plan_id, location_id, harness = await configure(sessions, cipher)
    await feed(runtime, command_payload(1))
    async with sessions.begin() as session:
        store = SettingsStore()
        await store.set(session, defaults.CONFIG_PREFIX, "Femify -", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_SUFFIX, "VIP", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_RANDOM_MODE, "digits", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_RANDOM_POSITION, "prefix", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_RANDOM_LENGTH, 5, actor=audit.SYSTEM)
        await store.set(session, defaults.LINK_DELIVERY, "config", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_STATS_MODE, "both", actor=audit.SYSTEM)
        user = await catalog.user_for(session, CHAT)
        order = await orders.quote_new(
            session, CHAT, plan_id, location_id, "random-affix-key", requested_name="sara"
        )
        config_name = orders.intent_for(order).config_name
        assert config_name is not None
        tag, rest = config_name.split("-", 1)
        assert len(tag) == 5 and tag.isdigit()
        assert rest == "Femify - sara-VIP"
        await orders.mark_dev_paid(session, order.id, config)

    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions() as session:
        service = await session.scalar(select(Service))
        assert service is not None
        service_id = service.id
        expected_plan = str(service.plan_snapshot.get("name"))
        expected_location = str(service.plan_snapshot.get("location"))

    bare_link = "vless://fixture@example.invalid:443?security=tls"

    async def fake_fetch(url: str, client_id: str) -> str:
        assert client_id
        return f"{bare_link}#Original"

    monkeypatch.setattr(subscriptions, "fetch_config", fake_fetch)
    delivery = TelegramDelivery(runtime.bot, config, cipher)
    await harness.job(subscriptions.NOTIFY, delivery.send)

    photo = stub.requests[-1]
    assert isinstance(photo, SendPhoto) and photo.parse_mode == "HTML" and photo.caption
    assert "اولین اشتراک" in photo.caption
    assert config_name in photo.caption
    assert expected_plan in photo.caption
    assert expected_location in photo.caption
    assert "127.0.0.1:443" in photo.caption
    assert quote(f"{config_name} · ", safe="") in photo.caption

    assert isinstance(photo.reply_markup, InlineKeyboardMarkup)
    copy_btn = photo.reply_markup.inline_keyboard[0][0]
    assert copy_btn.copy_text is not None and bare_link in copy_btn.copy_text.text
    assert [btn.text for btn in photo.reply_markup.inline_keyboard[1]] == [
        "📦 مشاهدهٔ سرویس",
        "🧭 راهنمای اتصال",
    ]
    assert user.id > 0 and service_id > 0


async def test_quick_renew_cards_and_delivery_app_guides(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, stub, config = await init_bot(sessions)
    config = config.model_copy(
        update={"app_environment": "development", "enable_dev_payments": True}
    )
    cipher = SecretBox(config)
    _, plan_id, location_id, harness = await configure(sessions, cipher)
    await feed(runtime, command_payload(1))
    async with sessions.begin() as session:
        store = SettingsStore()
        await store.set(
            session,
            connection_guide.CONNECT_APPS,
            [
                {
                    "id": "0123456789abcdef",
                    "name": "v2rayNG",
                    "platform": "android",
                    "download_url": "https://example.invalid/v2rayng",
                    "description": "Android client",
                },
                {
                    "id": "fedcba9876543210",
                    "name": "Streisand",
                    "platform": "ios",
                    "download_url": "https://example.invalid/streisand",
                    "description": "iOS client",
                },
            ],
            actor=audit.SYSTEM,
        )
        await store.set(session, defaults.LINK_DELIVERY, "config", actor=audit.SYSTEM)
        order = await orders.quote_new(
            session, CHAT, plan_id, location_id, "quick-renew-guide-key", requested_name="mahsa"
        )
        config_name = orders.intent_for(order).config_name or ""
        await orders.mark_dev_paid(session, order.id, config)

    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions() as session:
        service = await session.scalar(select(Service))
        assert service is not None
        expected_plan = str(service.plan_snapshot.get("name"))

    async def fake_fetch(url: str, client_id: str) -> str:
        assert client_id
        return "vless://fixture@example.invalid:443?security=tls#Original"

    monkeypatch.setattr(subscriptions, "fetch_config", fake_fetch)
    delivery = TelegramDelivery(runtime.bot, config, cipher)
    await harness.job(subscriptions.NOTIFY, delivery.send)

    photo = stub.requests[-1]
    assert isinstance(photo, SendPhoto) and isinstance(photo.reply_markup, InlineKeyboardMarkup)
    assert [btn.text for btn in photo.reply_markup.inline_keyboard[1]] == [
        "📦 مشاهدهٔ سرویس",
        "🧭 راهنمای اتصال",
    ]
    assert [btn.text for btn in photo.reply_markup.inline_keyboard[2]] == [
        "📲 v2rayNG",
        "📲 Streisand",
    ]
    first_guide_cb = photo.reply_markup.inline_keyboard[2][0].callback_data
    assert first_guide_cb is not None
    decoded_guide = delivery.signer.resolve(
        first_guide_cb, bot_id=runtime.bot.id, chat_id=CHAT, user_id=CHAT
    )
    assert decoded_guide is not None
    assert decoded_guide.kind == "c"
    assert decoded_guide.value == "g:0:0123456789abcdef"

    async with sessions.begin() as session:
        await queue.enqueue(
            session,
            subscriptions.NOTIFY,
            {"chat_id": CHAT, "service_id": service.id, "kind": "expiry"},
        )
        await queue.enqueue(
            session,
            subscriptions.NOTIFY,
            {"chat_id": CHAT, "service_id": service.id, "kind": "traffic"},
        )

    await harness.job(subscriptions.NOTIFY, delivery.send)
    expiry_msg = stub.requests[-1]
    await harness.job(subscriptions.NOTIFY, delivery.send)
    traffic_msg = stub.requests[-1]
    for msg, expected_word in ((expiry_msg, "تمدید اشتراک"), (traffic_msg, "مصرف حجم")):
        assert isinstance(msg, SendMessage)
        assert msg.parse_mode == "HTML"
        assert expected_word in msg.text
        assert config_name in msg.text
        assert expected_plan in msg.text
        assert isinstance(msg.reply_markup, InlineKeyboardMarkup)
        assert msg.reply_markup.inline_keyboard[0][0].text == "🔄 تمدید سریع همین اشتراک"
        assert msg.reply_markup.inline_keyboard[0][0].style == "primary"
        assert msg.reply_markup.inline_keyboard[1][0].text == "📦 مشاهدهٔ سرویس"


async def test_clean_xui_email_and_sync_panel_deletion(sessions: Sessions) -> None:
    runtime, stub, config = await init_bot(sessions)
    config = config.model_copy(
        update={"app_environment": "development", "enable_dev_payments": True}
    )
    cipher = SecretBox(config)
    panel_id, plan_id, location_id, harness = await configure(sessions, cipher)
    await feed(runtime, command_payload(1))
    async with sessions.begin() as session:
        order = await orders.quote_new(session, CHAT, plan_id, location_id, "clean-email-sync-del")
        await orders.mark_dev_paid(session, order.id, config)
        service_id = order.service_id
        assert service_id is not None

    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions.begin() as session:
        service = await session.get(Service, service_id)
        assert service is not None
        ref = subscriptions.client_ref(service, cipher)
        assert ref.email.startswith("client-") and "Femify" not in ref.email
        # Simulate direct deletion inside 3x-ui panel
        inbound, clients = harness.fake.rows(int(ref.inbound_id))
        clients[:] = [row for row in clients if row.get("email") != ref.email]
        inbound["clientStats"] = [
            row for row in inbound.get("clientStats", []) if row.get("email") != ref.email
        ]
        import json

        inbound["settings"] = json.dumps({"clients": clients})
        await queue.enqueue(session, provisioning.SYNC, {"panel_id": panel_id})

    await harness.job(provisioning.SYNC, harness.service.sync)
    async with sessions() as session:
        refreshed = await session.get(Service, service_id)
        assert refreshed is not None
        assert refreshed.status == "deleted"
        assert refreshed.client_ref_enc is None
        assert refreshed.sub_url_token is None

    delivery = TelegramDelivery(runtime.bot, config, cipher)
    await harness.job(subscriptions.NOTIFY, delivery.send)
    await harness.job(subscriptions.NOTIFY, delivery.send)
    notice = stub.requests[-1]
    assert isinstance(notice, SendMessage)
    assert f"#{service_id}" in notice.text
    assert "حذف" in notice.text


async def test_random_name_button_and_configurable_affix_modes(sessions: Sessions) -> None:
    runtime, stub, config = await init_bot(sessions)
    cipher = SecretBox(config)
    _, plan_id, location_id, _ = await configure(sessions, cipher)
    async with sessions.begin() as session:
        store = SettingsStore()
        await store.set(session, defaults.CONFIG_PREFIX_MODE, "custom", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_PREFIX, "Femify -", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_SUFFIX_MODE, "invoice", actor=audit.SYSTEM)
        await store.set(session, defaults.CONFIG_RANDOM_LENGTH, 4, actor=audit.SYSTEM)

    await feed(runtime, command_payload(1))
    await feed(runtime, callback_payload(2, callback_for(stub.screens[-1], "🛒 خرید اشتراک")))
    await feed(runtime, callback_payload(3, first_callback(stub.screens[-1])))
    await feed(runtime, callback_payload(4, first_callback(stub.screens[-1])))
    assert "نام کانفیگ" in stub.screens[-1].text
    await feed(runtime, callback_payload(5, callback_for(stub.screens[-1], "🎲 نام تصادفی")))
    assert "در انتظار پرداخت" in stub.screens[-1].text
    async with sessions() as session:
        order = await session.scalar(select(Order))
        assert order is not None
        name = orders.intent_for(order).config_name
        assert name is not None
        assert name.startswith("Femify - ") and name.endswith(f"-{order.id}")
        middle = name.removeprefix("Femify - ").removesuffix(f"-{order.id}")
        assert len(middle) == 4 and middle.isalnum()
        assert plan_id > 0 and location_id > 0
