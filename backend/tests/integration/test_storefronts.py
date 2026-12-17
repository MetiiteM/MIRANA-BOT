import asyncio
from datetime import timedelta
from pathlib import Path
from secrets import randbelow, token_urlsafe
from typing import Any

import pytest
from aiogram import Bot
from aiogram.methods import DeleteWebhook, GetMe, GetWebhookInfo, SendPhoto, SetMyName, SetWebhook
from aiogram.methods.base import TelegramMethod
from aiogram.types import InlineKeyboardMarkup, WebhookInfo
from aiogram.types import User as TelegramUser
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.schema import DropSchema

from app import main
from app.api.admin import storefronts as storefront_api
from app.bot import storefronts as storefront_bots
from app.bot.dispatcher import build_bot
from app.bot.notifications import TelegramDelivery
from app.core.db import create_engine
from app.core.errors import ConfigNameTaken, InvalidOperation, PaymentError, ReceiptError
from app.core.security import SecretBox
from app.core.storefront import StorefrontScope
from app.core.storefront_runtime import Storefronts
from app.jobs import queue
from app.models import (
    Admin,
    AdminSession,
    BotText,
    Job,
    Order,
    Panel,
    Plan,
    PlanLocation,
    Role,
    Service,
    Ticket,
    User,
)
from app.panels.base import ClientRef
from app.payments.base import Checkout, ReceiptImage
from app.payments.card_to_card import CardToCard
from app.services import (
    admin_auth,
    admin_catalog,
    audit,
    catalog,
    checkout,
    defaults,
    femify,
    ledger,
    orders,
    panels,
    storefronts,
    subscription_import,
    subscriptions,
    support,
    telegram_admin,
)
from app.services.seed import seed
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    Sessions,
    StubTelegram,
    callback_for,
    callback_payload,
    command_payload,
    feed,
    settings,
)
from tests.integration.test_commerce import CHAT, configure, first_callback
from tests.integration.test_payments import card_number

pytestmark = pytest.mark.asyncio
ROOT = Path(__file__).resolve().parents[3]


async def test_existing_installation_and_femify_storefront(sessions: Sessions) -> None:
    bot_id = 10_100_000_000 + randbelow(800_000_000)
    config = settings(database_url=sessions.kw["bind"].url.render_as_string(hide_password=False))
    registry = Storefronts(config, sessions)
    token = SecretStr(f"{bot_id}:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef")
    schema = StorefrontScope(bot_id, "unused").schema
    backup_engine = create_engine(config, pooled=False)

    def migrate(
        connection: Connection, *, existing: bool = False, installation: bool = False
    ) -> None:
        alembic = Config(
            str(ROOT / "alembic.ini"),
            attributes={"connection": connection, "upgrade_installation": installation},
        )
        if existing:
            command.downgrade(alembic, "0017_owner_telegram_grant")
        else:
            command.upgrade(alembic, "head")

    try:
        async with sessions.begin() as db:
            connection = await db.connection()
            await connection.run_sync(migrate, existing=True)
            await seed(db)
            owner_role = (await db.scalars(select(Role).where(Role.key == "owner"))).one()
            owner_id = await db.scalar(
                text(
                    "INSERT INTO admins (username, password_hash, role_id) "
                    "VALUES ('local-owner', 'fixture', :role) RETURNING id"
                ),
                {"role": owner_role.id},
            )
            assert owner_id is not None
            (await db.get_one(BotText, ("welcome", "fa"))).value = "متن ربات اصلی"
            await db.flush()
            await connection.run_sync(migrate)

        async with sessions.begin() as db:
            created = await storefronts.create(
                db,
                config,
                actor=audit.Actor("admin", owner_id),
                token=token,
                username="femify_fixture_bot",
                label="Femify",
                preset="femify",
            )
            assert not created.enabled and token.get_secret_value() not in created.token_enc

        assert not await registry.enabled(bot_id)
        scope = await registry.resolve(bot_id)
        assert scope is not None
        assert scope.settings.telegram_bot_token == token
        assert scope.settings.telegram_webhook_secret != config.telegram_webhook_secret
        async with scope.sessions.begin() as db:
            connection = await db.connection()
            await connection.run_sync(migrate, existing=True)
        async with sessions.begin() as db:
            connection = await db.connection()
            await connection.run_sync(migrate, installation=True)
        async with scope.sessions.begin() as db:
            assert (
                await db.scalar(text("SELECT version_num FROM alembic_version"))
                == "0023_config_name_limit"
            )
            assert (await db.get_one(Admin, owner_id)).username == "local-owner"
            store = SettingsStore()
            await store.set(db, defaults.PANEL_SUBSCRIPTION, False, actor=audit.SYSTEM)
            assert await femify.prepare(db) == 0
            assert await subscriptions.use_panel_subscription(db)
            assert await store.get(db, defaults.CONFIG_STATS_MODE) == "separate"
            owner_actor = audit.Actor("admin", owner_id)
            await store.set(db, defaults.PANEL_SUBSCRIPTION, False, actor=owner_actor)
            assert await femify.prepare(db) == 0
            assert not await subscriptions.use_panel_subscription(db)
            await store.set(db, defaults.PANEL_SUBSCRIPTION, True, actor=owner_actor)
            rows = list(await db.scalars(select(Plan)))
            assert sorted(
                (plan.duration_days, plan.traffic_bytes // 1_000_000_000) for plan in rows
            ) == [
                (7, 1),
                (7, 2),
                (7, 5),
                (7, 10),
                (30, 5),
                (30, 10),
                (30, 25),
                (30, 50),
                (45, 50),
                (45, 100),
                (45, 150),
                (45, 200),
            ]
            assert all(not plan.enabled and not plan.price for plan in rows)
            assert await db.scalar(select(func.count()).select_from(PlanLocation)) == 0
            assert "فمیفای" in (await db.get_one(BotText, ("welcome", "fa"))).value
            await queue.enqueue(db, "test.storefront", {"bot": "femify"}, dedupe_key="isolation")

        async with sessions.begin() as db:
            assert (await db.get_one(BotText, ("welcome", "fa"))).value == "متن ربات اصلی"
            assert await db.scalar(select(func.count()).select_from(Plan)) == 0
            assert await db.scalar(select(func.count()).select_from(Job)) == 0
            await storefronts.configure(db, bot_id, actor=audit.SYSTEM, enabled=True)

        assert await registry.enabled_ids() == {bot_id}
        stub_main, stub_extra = StubTelegram(), StubTelegram()
        primary = build_bot(config, sessions, session=stub_main)
        extra = build_bot(scope.settings, scope.sessions, session=stub_extra)
        await feed(primary, command_payload(10))
        await feed(extra, command_payload(10))
        assert any("متن ربات اصلی" in str(message.text) for message in stub_main.screens)
        assert any("فمیفای" in str(message.text) for message in stub_extra.screens)
        async with sessions.begin() as main_db, scope.sessions.begin() as other_db:
            assert not await subscriptions.use_panel_subscription(main_db)
            assert await subscriptions.use_panel_subscription(other_db)
            primary_user = (await main_db.scalars(select(User))).one()
            extra_user = (await other_db.scalars(select(User))).one()
            assert primary_user.telegram_id == extra_user.telegram_id
            extra_user.name = "changed in Femify"
            for database, account, amount in (
                (main_db, primary_user, 500_000),
                (other_db, extra_user, 1_000_000),
            ):
                await ledger.credit(
                    database, account.id, amount, reason="fixture", idempotency_key="same-payment"
                )
            await support.post(
                other_db,
                body="Femify support fixture",
                request_key="local-ticket",
                actor=audit.Actor("user", extra_user.id),
            )
            await storefronts.configure(main_db, bot_id, actor=audit.SYSTEM, enabled=False)

        assert not await registry.enabled_ids()
        async with sessions.begin() as db:
            main_user = (await db.scalars(select(User))).one()
            assert main_user.name != "changed in Femify"
            assert await ledger.balance(db, main_user.id) == 500_000
            assert await db.scalar(select(func.count()).select_from(Ticket)) == 0
            default = await db.get_one(BotText, ("welcome", "fa"))
            assert default.value != defaults.TEXTS["welcome"]["fa"]
            await storefronts.configure(db, bot_id, actor=audit.SYSTEM, enabled=True)
        assert await registry.enabled_ids() == {bot_id}
        async with scope.sessions() as db:
            user = (await db.scalars(select(User))).one()
            assert user.name == "changed in Femify"
            assert await ledger.balance(db, user.id) == 1_000_000
            assert await db.scalar(select(func.count()).select_from(Ticket)) == 1
            assert (
                await db.scalars(select(Job).where(Job.type == "test.storefront"))
            ).one().payload == {"bot": "femify"}

        cipher = SecretBox(scope.settings)
        panel_id, _, _, _ = await configure(scope.sessions, cipher)
        ref = ClientRef("1", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "MiXeD-Vip", "AbC_123")
        async with scope.sessions.begin() as db:
            await admin_catalog.set_subscription_base(
                db, panel_id, SecretStr("https://uwu.femify.shop/sub/"), cipher, audit.SYSTEM
            )
            service = Service(
                user_id=user.id,
                panel_id=panel_id,
                plan_snapshot={},
                status="active",
                config_name="old display name",
            )
            subscriptions.assign_client(service, ref, "https://old.invalid/sub/AbC_123", cipher)
            db.add(service)
        home = stub_extra.screens[-1]
        await feed(extra, callback_payload(11, callback_for(home, "💗 سرویس‌های من")))
        await feed(extra, callback_payload(12, first_callback(stub_extra.screens[-1])))
        detail = stub_extra.screens[-1]
        assert ref.email in detail.text
        assert isinstance(detail.reply_markup, InlineKeyboardMarkup)
        copy, qr = detail.reply_markup.inline_keyboard[0]
        expected = "https://uwu.femify.shop/sub/AbC_123"
        assert copy.copy_text and copy.copy_text.text == expected
        assert qr.callback_data
        await feed(extra, callback_payload(13, qr.callback_data))
        assert getattr(stub_extra.requests[-1], "caption", None) == expected
        async with scope.sessions() as db:
            service.sub_url_token = None
            assert await subscriptions.delivery_url(db, service, cipher, True) is None
    finally:
        await registry.close()
        async with backup_engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        await backup_engine.dispose()


async def test_checkout_delivery_renewal_across_stores(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same Telegram user and order keys, independent money, names, links and quotas."""
    config = settings(database_url=sessions.kw["bind"].url.render_as_string(hide_password=False))
    registry = Storefronts(config, sessions)
    bot_id = 10_100_000_000 + randbelow(800_000_000)
    schema = StorefrontScope(bot_id, "unused").schema
    try:
        async with sessions.begin() as db:
            await seed(db)
            await storefronts.create(
                db,
                config,
                actor=audit.SYSTEM,
                token=SecretStr(f"{bot_id}:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef"),
                username="femify_fixture_bot",
                label="Femify",
                preset="femify",
            )
            await storefronts.configure(db, bot_id, actor=audit.SYSTEM, enabled=True)
        scope = await registry.resolve(bot_id)
        assert scope is not None
        links = set()
        primary = None
        for database, cfg, brand, volume in (
            (sessions, config, "Mirana", 10),
            (scope.sessions, scope.settings, "Femify", 25),
        ):
            stub = StubTelegram()
            runtime = build_bot(cfg, database, session=stub)
            cipher = SecretBox(cfg)
            base = f"https://{brand.lower()}.invalid/sub"
            _, plan_id, location_id, harness = await configure(database, cipher, base=base)
            quota = volume * 1_000_000_000
            async with database.begin() as db:
                db.add(User(telegram_id=CHAT))
                await db.flush()
                user = await catalog.user_for(db, CHAT)
                plan = await db.get_one(Plan, plan_id)
                plan.traffic_bytes = quota
                await ledger.credit(db, user.id, 2_000_000, reason="topup", idempotency_key="same")
                await SettingsStore().set(db, defaults.CONFIG_PREFIX, brand, actor=audit.SYSTEM)
                await SettingsStore().set(
                    db, defaults.LINK_DELIVERY, "subscription", actor=audit.SYSTEM
                )
                await db.flush()
                order = await orders.quote_new(
                    db, CHAT, plan_id, location_id, "same", requested_name="MaFem"
                )
                if brand == "Mirana":
                    with pytest.raises(ConfigNameTaken):
                        await orders.quote_new(
                            db, CHAT, plan_id, location_id, "retry", requested_name="mafem"
                        )
                    assert await db.scalar(select(func.count()).select_from(Order)) == 1
                await checkout.pay_wallet(db, CHAT, order.id)
                await checkout.pay_wallet(db, CHAT, order.id)
                service_id = order.service_id
                assert service_id is not None
                assert await ledger.balance(db, user.id) == 2_000_000 - order.final_amount
            await harness.retry_after_remote_write(harness.service.apply_order)
            delivery = TelegramDelivery(runtime.bot, cfg, cipher)
            await harness.job(subscriptions.NOTIFY, delivery.send)
            message = stub.requests[-1]
            assert isinstance(message, SendPhoto) and message.caption
            async with database.begin() as db:
                svc = await db.get_one(Service, service_id)
                assert svc.status == "active" and svc.traffic_total == quota and svc.expires_at
                expiry = svc.expires_at
                ref = subscriptions.client_ref(svc, cipher)
                assert brand in ref.email and "MaFem" in ref.email
                url = f"{base}/{ref.subscription_id}"
                assert url in message.caption and ref.email in message.caption
                assert str(volume) in message.caption
                links.add(url)
                if primary is None:
                    primary = (ref, harness)
                    with pytest.raises(ConfigNameTaken):
                        await orders.quote_new(
                            db, CHAT, plan_id, location_id, "retry", requested_name="MAFEM"
                        )
                    replacement = await orders.quote_new(
                        db, CHAT, plan_id, location_id, "retry", requested_name="Another"
                    )
                    assert orders.intent_for(replacement).config_name == "Mirana-Another"
                else:
                    other_ref, other_harness = primary
                    assert other_ref.client_id != ref.client_id
                    assert other_ref.subscription_id != ref.subscription_id
                    with monkeypatch.context() as patch:
                        patch.setattr(panels, "driver_for", other_harness.service.driver)
                        with pytest.raises(InvalidOperation, match="another storefront"):
                            await subscription_import.admin_assign(
                                db, CHAT, other_ref.client_id, cipher, audit.SYSTEM
                            )
                renewal = await orders.quote_adjustment(
                    db, CHAT, svc.id, orders.OrderKind.RENEW, "renew"
                )
                await checkout.pay_wallet(db, CHAT, renewal.id)
                await checkout.pay_wallet(db, CHAT, renewal.id)
                assert (
                    await ledger.balance(db, svc.user_id)
                    == 2_000_000 - order.final_amount - renewal.final_amount
                )
            await harness.retry_after_remote_write(harness.service.apply_order)
            await harness.job(subscriptions.NOTIFY, delivery.send)
            async with database.begin() as db:
                svc = await db.get_one(Service, service_id)
                assert svc.traffic_total == 2 * quota and svc.expires_at == expiry + timedelta(
                    days=30
                )
                assert subscriptions.client_ref(svc, cipher) == ref
                assert subscriptions.subscription_url(svc, cipher) == url
                assert await db.scalar(select(func.count()).select_from(Service)) == 1
            _, rows = harness.fake.rows(1)
            assert [c["totalGB"] for c in rows if c["email"] == ref.email] == [2 * quota]
            assert harness.fake.mutations["add"] == harness.fake.mutations["update"] == 1
        assert len(links) == 2
    finally:
        await registry.close()
        async with sessions.begin() as db:
            await db.execute(DropSchema(schema, cascade=True, if_exists=True))


class MockBotAPI(StubTelegram):
    def __init__(self) -> None:
        super().__init__()
        self.webhook = ""
        self.live = asyncio.Event()
        self.name = "Test bot"
        self.webhook_tokens: list[str] = []

    async def make_request(
        self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        if isinstance(method, GetMe):
            return TelegramUser(
                id=bot.id, is_bot=True, first_name=self.name, username=f"fixture_{bot.id}_bot"
            )
        if isinstance(method, SetMyName):
            assert method.name is not None
            self.name = method.name
            return True
        if isinstance(method, GetWebhookInfo):
            return WebhookInfo(
                url=self.webhook, has_custom_certificate=False, pending_update_count=0
            )
        if isinstance(method, SetWebhook):
            self.webhook = method.url
            self.webhook_tokens.append(bot.token)
            self.live.set()
            return True
        if isinstance(method, DeleteWebhook):
            self.webhook = ""
            self.live.clear()
            return True
        return await super().make_request(bot, method, timeout)


class BotAPIRouter(StubTelegram):
    def __init__(self, bots: dict[int, MockBotAPI]) -> None:
        super().__init__()
        self.bots = bots

    async def make_request(
        self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        return await self.bots[bot.id].make_request(bot, method, timeout)


async def test_owner_can_switch_and_only_enabled_bot_delivers_its_webhook(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    bot_id = 10_900_000_000 + randbelow(800_000_000)
    origin = "https://mirana.example.test"
    root_engine = sessions.kw["bind"]
    config = settings(
        database_url=root_engine.url.render_as_string(hide_password=False),
        admin_origin=origin,
        telegram_mode="webhook",
        telegram_webhook_secret="primary-test",
    )
    extra_token = f"{bot_id}:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef"
    main_api, extra_api = MockBotAPI(), MockBotAPI()
    monkeypatch.setattr(main, "create_engine", lambda _: root_engine)
    monkeypatch.setattr(main, "build_bot", lambda cfg, db: build_bot(cfg, db, session=main_api))
    monkeypatch.setattr(
        storefront_bots, "build_bot", lambda cfg, db: build_bot(cfg, db, session=extra_api)
    )
    monkeypatch.setattr(
        storefront_api,
        "make_session",
        lambda _: BotAPIRouter({123456: main_api, bot_id: extra_api}),
    )

    async with sessions.begin() as db:
        await seed(db)
        now = await queue.database_now(db)
        cookies = {}
        for key in ("owner", "operator"):
            role_id = await db.scalar(select(Role.id).where(Role.key == key))
            assert role_id is not None
            admin = Admin(
                username=key, password_hash="fixture", role_id=role_id, totp_secret_enc="test"
            )
            if key == "owner":
                admin.telegram_id = 75001
            db.add(admin)
            await db.flush()
            raw = token_urlsafe(32)
            cookies[key] = raw
            db.add(
                AdminSession(
                    token_hash=admin_auth.digest(raw),
                    admin_id=admin.id,
                    security_version=1,
                    expires_at=now + timedelta(hours=1),
                    last_seen_at=now,
                    request_window_at=now,
                )
            )
            if key == "owner":
                raw = token_urlsafe(32)
                cookies["owner-extra"] = raw
                db.add(
                    AdminSession(
                        token_hash=admin_auth.digest(raw),
                        admin_id=admin.id,
                        security_version=1,
                        expires_at=now + timedelta(hours=1),
                        last_seen_at=now,
                        request_window_at=now,
                    )
                )

    app = main.create_app(config)
    cleanup = create_engine(config, pooled=False)
    schema = StorefrontScope(bot_id, "unused").schema
    try:
        async with (
            app.router.lifespan_context(app),
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url=origin,
                headers={"Origin": origin},
            ) as client,
        ):
            client.cookies.set(admin_auth.COOKIE, cookies["owner"])
            csrf = {"X-CSRF-Token": admin_auth.csrf_token(cookies["owner"])}
            body = {"label": "Femify", "token": extra_token, "preset": "femify"}
            path = f"/api/admin/bots/{bot_id}"
            create = await client.post("/api/admin/storefronts", json=body, headers=csrf)
            assert create.status_code == 201, create.json()
            assert create.json()["enabled"] is False and extra_token not in create.text
            assert (await client.get(path + "/auth/session")).status_code == 200
            assert (await client.get(path + "/plans")).json()["total"] == 12
            assert (await client.get("/api/admin/plans")).json()["total"] == 0
            assert (await client.get(path + "/auth/telegram")).json()["persistent_owner"]
            assert (await client.get("/api/admin/auth/telegram")).json()["persistent_owner"]

            card = {
                "number": card_number(7).get_secret_value(),
                "label": "Fixture",
                "holder": "Fixture",
                "bank": "Fixture",
            }
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url=origin,
                headers={"Origin": origin},
            ) as extra_client:
                extra_client.cookies.set(admin_auth.COOKIE, cookies["owner-extra"])
                extra_csrf = {"X-CSRF-Token": admin_auth.csrf_token(cookies["owner-extra"])}
                attempts = await asyncio.gather(
                    client.post("/api/admin/cards", json=card, headers=csrf),
                    extra_client.post(path + "/cards", json=card, headers=extra_csrf),
                )
                assert [response.status_code for response in attempts] == [201, 201]
                duplicate = await extra_client.post(path + "/cards", json=card, headers=extra_csrf)
                assert (
                    duplicate.status_code == 400 and duplicate.json()["detail"] == "card_duplicate"
                )
                invalid = await extra_client.post(
                    path + "/cards", json={**card, "number": "0" * 16}, headers=extra_csrf
                )
                assert (
                    invalid.status_code == 400 and invalid.json()["detail"] == "card_invalid_number"
                )

            scoped = await app.state.storefronts.resolve(bot_id)
            async with scoped.sessions.begin() as db:
                extra_owner = await telegram_admin.active(db, 75001, bot_id)
                assert extra_owner is not None
                await telegram_admin.set_language(db, extra_owner, "en")
                assert await telegram_admin.language(db, extra_owner) == "en"
            async with sessions.begin() as db:
                main_owner = await telegram_admin.active(db, 75001, 123456)
                assert main_owner is not None
                assert await telegram_admin.language(db, main_owner) == "fa"
            assert scoped is not None
            provider = CardToCard(SecretBox(config))

            async def reserve(factory: Sessions) -> tuple[int, int, int | None]:
                async with factory.begin() as db:
                    customer = User(telegram_id=87654)
                    db.add(customer)
                    await db.flush()
                    payment = await provider.create(db, Checkout(customer.id, 100_000, "fixture"))
                    return customer.id, payment.id, payment.unique_amount

            main_payment, extra_payment = await asyncio.gather(
                reserve(sessions), reserve(scoped.sessions)
            )
            assert main_payment[2] != extra_payment[2]
            image = ReceiptImage("4" * 64, b"synthetic receipt")
            async with sessions.begin() as db:
                payment, _ = await checkout.locked_payment(db, main_payment[1])
                receipt = await provider.handle_user_submission(db, payment, image)
                receipt.tracking_digest = "3" * 64
                await checkout.review_as(db, payment.id, audit.SYSTEM, None)
            with pytest.raises(ReceiptError, match="already been used"):
                async with scoped.sessions.begin() as db:
                    payment, _ = await checkout.locked_payment(db, extra_payment[1])
                    await provider.handle_user_submission(db, payment, image)
            async with scoped.sessions.begin() as db:
                payment, _ = await checkout.locked_payment(db, extra_payment[1])
                receipt = await provider.handle_user_submission(
                    db, payment, ReceiptImage("5" * 64, b"edited receipt")
                )
                receipt.tracking_digest = "3" * 64
            with pytest.raises(PaymentError, match="already been credited"):
                async with scoped.sessions.begin() as db:
                    await checkout.review_as(db, extra_payment[1], audit.SYSTEM, None)
            async with scoped.sessions() as db:
                assert await ledger.balance(db, extra_payment[0]) == 0

            client.cookies.set(admin_auth.COOKIE, cookies["operator"])
            assert (await client.get(path + "/plans")).status_code == 403
            assert (await client.get("/api/admin/storefronts")).status_code == 403
            assert (await client.get("/api/admin/storefronts/health")).status_code == 403
            client.cookies.set(admin_auth.COOKIE, cookies["owner"])

            def hook(secret: str) -> dict[str, str]:
                return {"X-Telegram-Bot-Api-Secret-Token": secret}

            target = f"/tg/webhook/{bot_id}"
            assert (await client.post(target, json=command_payload(20))).status_code == 404
            enabled = await client.patch(
                f"/api/admin/storefronts/{bot_id}",
                json={"enabled": True},
                headers=csrf,
            )
            assert enabled.status_code == 200 and enabled.json()["enabled"]
            await asyncio.wait_for(extra_api.live.wait(), timeout=14)
            assert extra_api.webhook == origin + target and main_api.webhook == ""
            scope = await app.state.storefronts.resolve(bot_id)
            async with scope.sessions.begin() as db:
                now = await queue.database_now(db)
                await queue.enqueue(
                    db,
                    "fixture.health",
                    {},
                    dedupe_key="fixture.health",
                    run_at=now - timedelta(hours=1),
                )
                db.add(
                    Panel(
                        name="Scoped panel",
                        type="xui",
                        base_url="https://panel.example.invalid",
                        auth_mode="cookie",
                        credentials_enc="fixture",
                        health_state="healthy",
                        health_at=now,
                        health_latency_ms=22,
                    )
                )
            response = await client.get("/api/admin/storefronts/health")
            assert response.status_code == 200
            primary, additional = response.json()
            assert primary["transport"] == "missing"
            assert additional["bot_id"] == bot_id and additional["transport"] == "healthy"
            assert additional["queue"]["due"] >= 1
            assert additional["queue"]["oldest_due_seconds"] >= 3600
            assert (primary["queue"]["oldest_due_seconds"] or 0) < 3600
            assert not primary["panels"]
            assert [
                (panel["name"], panel["state"], panel["latency_ms"])
                for panel in additional["panels"]
            ] == [("Scoped panel", "healthy", 22)]
            assert extra_token not in response.text and origin not in response.text
            assert scope.settings.telegram_webhook_secret is not None
            secret = hook(scope.settings.telegram_webhook_secret.get_secret_value())
            wrong = await client.post(
                target, json=command_payload(20), headers=hook("primary-test")
            )
            assert wrong.status_code == 403
            accepted = await client.post(target, json=command_payload(20), headers=secret)
            assert accepted.status_code == 200 and len(extra_api.screens) == 1
            assert not main_api.screens

            identity_url = f"/api/admin/storefronts/{bot_id}/identity"
            replacement = f"{bot_id}:zyxwvutsrqponmlkjihgfedcba123456"
            profile = {
                "label": "Femify Plus",
                "telegram_name": "Femify test",
                "owner_telegram_id": 75002,
            }
            bad_token = await client.put(
                identity_url, json={**profile, "token": "123456:" + "A" * 32}, headers=csrf
            )
            assert bad_token.status_code == 400
            updated = await client.put(
                identity_url, json={**profile, "token": replacement}, headers=csrf
            )
            assert updated.status_code == 200 and updated.json()["owner_telegram_id"] == 75002
            assert updated.json()["telegram_name"] == extra_api.name == "Femify test"
            assert replacement not in updated.text
            async with scoped.sessions.begin() as db:
                assert await telegram_admin.active(db, 75001, bot_id) is None
                assigned = await telegram_admin.active(db, 75002, bot_id)
                assert assigned is not None and assigned.admin.telegram_only
                assert assigned.active_until is None and assigned.allows(
                    "cards.write", "settings.write"
                )
            async with sessions.begin() as db:
                assert await telegram_admin.active(db, 75002, 123456) is None
            async with asyncio.timeout(18):
                while replacement not in extra_api.webhook_tokens:
                    await asyncio.sleep(0.1)
            assert extra_api.webhook_tokens == [extra_token, replacement]
            assert (
                await client.post(target, json=command_payload(21), headers=secret)
            ).status_code == 403
            rotated = await app.state.storefronts.resolve(bot_id)
            assert rotated.settings.telegram_webhook_secret is not None
            new_secret = hook(rotated.settings.telegram_webhook_secret.get_secret_value())
            assert (
                await client.post(target, json=command_payload(21), headers=new_secret)
            ).status_code == 200

            paused = await client.patch(
                f"/api/admin/storefronts/{bot_id}",
                json={"enabled": False},
                headers=csrf,
            )
            assert paused.status_code == 200 and not paused.json()["enabled"]
            assert (
                await client.post(target, json=command_payload(21), headers=secret)
            ).status_code == 404
            assert len(extra_api.screens) == 2
    finally:
        async with cleanup.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        await cleanup.dispose()
