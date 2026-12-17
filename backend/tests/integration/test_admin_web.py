import asyncio
import os
import shutil
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from itertools import count
from pathlib import Path
from secrets import token_hex

import pyotp
import pytest
import uvicorn
from aiogram.methods import SendMessage, SendPhoto
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from pydantic import SecretStr
from sqlalchemy import func, select

from app import main
from app.bot import topic_delivery
from app.bot.dispatcher import build_bot
from app.bot.middleware import Throttle
from app.bot.notifications import TelegramDelivery
from app.core.admin_credentials import hash_password
from app.core.security import SecretBox
from app.jobs import queue
from app.models import (
    Admin,
    AdminRecoveryCode,
    BankCard,
    Job,
    Location,
    Order,
    PanelInbound,
    Payment,
    Plan,
    PlanLocation,
    Role,
    Service,
    User,
    WalletEntry,
)
from app.panels.base import PanelDriver
from app.panels.xui.config import XuiCredentials, parse_credentials
from app.panels.xui.driver import open_xui
from app.payments.receipts import sanitize
from app.services import (
    admin_auth,
    audit,
    checkout,
    defaults,
    orders,
    panels,
    payment_admins,
    provisioning,
    subscriptions,
    support,
    topic_reports,
)
from app.services.bot_content import Audience, load_menu
from app.services.seed import seed
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    StubTelegram,
    callback_for,
    callback_payload,
    command_payload,
    feed,
    settings,
)
from tests.integration.test_commerce import ProvisioningHarness, Sessions, first_callback
from tests.integration.test_payments import CHAT, card_number, sample_image
from tests.panel_fake import BASE_URL, FakeXui

WEB = Path(__file__).resolve().parents[3] / "web"


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.environ.get("MIRANA_RUN_BROWSER_TESTS") != "1",
    reason="Enable MIRANA_RUN_BROWSER_TESTS after building the frontend.",
)
async def test_admin_browser(sessions: Sessions, monkeypatch: pytest.MonkeyPatch) -> None:
    node = shutil.which("node")
    cli = WEB / "node_modules" / "@playwright" / "test" / "cli.js"
    assert node and cli.is_file() and (WEB / "dist" / "index.html").is_file()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.setblocking(False)
    port = listener.getsockname()[1]
    origin = f"http://localhost:{port}"
    config = settings(
        admin_origin=origin,
        telegram_mode="polling",
        web_dist_dir=WEB / "dist",
        database_url=SecretStr("postgresql+asyncpg://localhost/test"),
        admin_ip_allowlist=[],
    )
    monkeypatch.setattr(main, "create_engine", lambda _: sessions.kw["bind"])
    monkeypatch.setattr(main, "create_session_factory", lambda _: sessions)
    cipher = SecretBox(config)
    fake = FakeXui()
    fake.inbounds[0].update(remark="مسیر اصلی", port=2053)
    fake.inbounds[1].update(remark="مسیر استفاده‌نشده", port=8443)
    untouched_inbound = fake.rows(2)[1]
    subscription = "https://subscription.example.invalid/sub"

    @asynccontextmanager
    async def panel_transport(
        kind: str, url: str, credentials: SecretStr
    ) -> AsyncIterator[PanelDriver]:
        assert kind == "xui" and url == BASE_URL
        async with open_xui(
            url, parse_credentials(credentials), transport=fake.transport()
        ) as driver:
            yield driver

    monkeypatch.setattr(panels, "open_panel", panel_transport)
    password = "isolated-browser-fixture-2026"
    secret = pyotp.random_base32()
    recovery = token_hex(10)
    number = card_number(1)
    image = await sanitize(sample_image("maroon"))
    async with sessions.begin() as db:
        await seed(db)
        await SettingsStore().set(
            db, defaults.TOPUP_PRESETS, [50_000, 100_000, 200_000], actor=audit.SYSTEM
        )
        await payment_admins.bootstrap_owner(
            db,
            username="browser-bootstrap",
            password=SecretStr(password),
            telegram_id=None,
            cipher=cipher,
        )
        role = await db.scalar(select(Role).where(Role.key == "owner"))
        assert role is not None
        owner = Admin(
            username="browser-owner",
            telegram_id=75001,
            role_id=role.id,
            password_hash=await hash_password(SecretStr(password)),
            totp_secret_enc=cipher.encrypt(SecretStr(secret)),
        )
        user = User(telegram_id=CHAT)
        card = BankCard(
            label="Fixture", number_enc=cipher.encrypt(number), holder="Fixture", bank="Fixture"
        )
        db.add_all([owner, user, card])
        await db.flush()
        panel_id = await panels.register_xui(
            db,
            name="پنل آزمایشی تهران",
            url=BASE_URL,
            credentials=XuiCredentials(
                username=SecretStr("fake-user"),
                password=SecretStr("fake-password"),
                identity_key=SecretStr("synthetic-key-" * 4),
            ),
            cipher=cipher,
            actor=audit.SYSTEM,
            is_staging=True,
        )
        await support.post(
            db,
            body="Synthetic support thread",
            request_key="fixture-thread",
            actor=audit.Actor("user", user.id),
        )
        db.add(AdminRecoveryCode(admin_id=owner.id, code_hash=admin_auth.digest(recovery)))
        now = await queue.database_now(db)
        payment = Payment(
            user_id=user.id,
            bank_card_id=card.id,
            provider="card_to_card",
            kind="wallet_topup",
            amount=500_000,
            unique_amount=500_001,
            status="pending",
            idempotency_key="browser-receipt-fixture",
            expires_at=now + timedelta(minutes=20),
        )
        db.add(payment)
        await db.flush()
        receipt = await checkout.submit_receipt(db, CHAT, payment.id, image, cipher)
        payment_id, user_id, receipt_id = payment.id, user.id, receipt.id

    server = uvicorn.Server(
        uvicorn.Config(
            main.create_app(config), log_config=None, access_log=False, timeout_graceful_shutdown=5
        )
    )
    running = asyncio.create_task(server.serve(sockets=[listener]))
    proc = None
    receipt_path = f"/api/admin/payments/{payment_id}/receipts/{receipt_id}/image"
    try:
        for _ in range(100):
            if server.started:
                break
            if running.done():
                await running
                pytest.fail("The local browser fixture exited before startup.")
            await asyncio.sleep(0.05)
        assert server.started
        proc = await asyncio.create_subprocess_exec(
            node,
            str(cli),
            "test",
            cwd=WEB,
            env={
                **os.environ,
                "MIRANA_E2E_ORIGIN": origin,
                "MIRANA_E2E_PASSWORD": password,
                "MIRANA_E2E_TOTP": secret,
                "MIRANA_E2E_RECOVERY": recovery,
                "MIRANA_E2E_CARD_LAST4": number.get_secret_value()[-4:],
                "MIRANA_E2E_NEW_CARD": card_number(2).get_secret_value(),
                "MIRANA_E2E_SUBSCRIPTION": subscription,
                "MIRANA_E2E_RECEIPT": receipt_path,
            },
        )
        assert await asyncio.wait_for(proc.wait(), timeout=200) == 0
    finally:
        if proc is not None and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
        server.should_exit = True
        try:
            await running
        finally:
            listener.close()

    async with sessions() as db:
        assert (await db.get_one(User, user_id)).balance_cached == 500_001
        assert (await db.get_one(Payment, payment_id)).status == "approved"
        assert await db.scalar(select(func.count()).select_from(WalletEntry)) == 1
        plan = await db.scalar(select(Plan).where(Plan.name == "پلن تست مرورگر"))
        assert plan is not None and plan.price == 500_000 and plan.traffic_bytes == 500_000_000
        location = await db.scalar(select(Location).where(Location.name == "ایران آزمایشی"))
        assert location is not None and location.panel_id == panel_id
        inbound = await db.get(PanelInbound, location.panel_inbound_id)
        assert inbound is not None and (inbound.inbound_ref, inbound.port) == ("1", 2053)
        assert await db.get(PlanLocation, (plan.id, location.id)) is not None
        menu = await load_menu(db)
        assert menu.root_id is not None
        first, second, *_ = menu.children(menu.root_id, Audience(0, frozenset()))
        assert first.key == "my_services"
        assert second.key == "buy" and second.label("fa") == "خرید از مرورگر آزمایشی"

    stub = StubTelegram()
    ticks = count()
    runtime = build_bot(
        config, sessions, session=stub, throttle=Throttle(lambda: float(next(ticks)))
    )
    await feed(runtime, command_payload(1))
    await feed(
        runtime, callback_payload(2, callback_for(stub.screens[-1], "🛒 خرید از مرورگر آزمایشی"))
    )
    catalog = stub.screens[-1].reply_markup
    assert isinstance(catalog, InlineKeyboardMarkup)
    assert "50,000 تومان" in catalog.inline_keyboard[0][0].text
    assert "0.5 گیگابایت · 30 روز" in catalog.inline_keyboard[0][0].text
    assert "پلن تست مرورگر" not in catalog.inline_keyboard[0][0].text
    for update_id in (3, 4):
        await feed(runtime, callback_payload(update_id, first_callback(stub.screens[-1])))
    name = command_payload(30, "Browser config")
    del name["message"]["entities"]
    await feed(runtime, name)
    assert "40,000 تومان" in stub.screens[-1].text
    assert "10,000 تومان" in stub.screens[-1].text
    await feed(runtime, callback_payload(5, callback_for(stub.screens[-1], "پرداخت از کیف پول")))
    confirmation = callback_for(stub.screens[-1], "تأیید")
    for update_id in (6, 7):
        await feed(runtime, callback_payload(update_id, confirmation))

    harness = ProvisioningHarness(sessions, fake, provisioning.Provisioning(cipher))
    await harness.job(orders.PROVISION, harness.service.apply_order)
    await harness.job(subscriptions.NOTIFY, TelegramDelivery(runtime.bot, config, cipher).send)
    assert fake.mutations["add"] == 1
    assert fake.rows(2)[1] == untouched_inbound
    photo = stub.requests[-1]
    assert isinstance(photo, SendPhoto) and isinstance(photo.photo, BufferedInputFile)
    assert photo.photo.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert photo.caption and f"{subscription}/" in photo.caption

    async with sessions() as db:
        order = (await db.scalars(select(Order))).one()
        wallet = (await db.scalars(select(Payment).where(Payment.provider == "wallet"))).one()
        service = (await db.scalars(select(Service))).one()
        assert order.amount == 500_000 and order.discount == 100_000
        assert order.final_amount == wallet.amount == 400_000
        assert order.service_id == service.id and order.status == "completed"
        assert service.status == "active" and service.panel_id == panel_id
        assert service.location_id == location.id
        ref = subscriptions.client_ref(service, cipher)
        assert ref.inbound_id == "1"
        assert any(row["email"] == ref.email for row in fake.rows(1)[1])
        assert (await db.get_one(User, user_id)).balance_cached == 100_001
        assert await db.scalar(select(func.count()).select_from(WalletEntry)) == 2
        assert await SettingsStore().get(db, defaults.TOPUP_PRESETS) == [
            500_000,
            1_000_000,
            2_000_000,
        ]

    await feed(runtime, command_payload(8))
    home = stub.screens[-1]
    await feed(runtime, callback_payload(9, callback_for(home, "💰 کیف پول")))
    await feed(runtime, callback_payload(10, callback_for(stub.screens[-1], "افزایش موجودی")))
    amounts = stub.screens[-1].reply_markup
    assert isinstance(amounts, InlineKeyboardMarkup)
    assert [row[0].text for row in amounts.inline_keyboard[:3]] == [
        "50,000 تومان",
        "100,000 تومان",
        "200,000 تومان",
    ]

    await feed(runtime, callback_payload(11, callback_for(home, "🧭 راهنمای اتصال")))
    await feed(
        runtime, callback_payload(12, callback_for(stub.screens[-1], "اندروید · Fixture Android"))
    )
    guide = stub.screens[-1]
    assert "&lt;لینک&gt;" in guide.text
    links = guide.reply_markup
    assert isinstance(links, InlineKeyboardMarkup)
    assert links.inline_keyboard[0][0].url == "https://downloads.example.invalid/android"
    assert links.inline_keyboard[1][0].url == "https://downloads.example.invalid/instructions"
    await feed(runtime, callback_payload(13, callback_for(guide, "بازگشت")))
    callback_for(stub.screens[-1], "اندروید · Fixture Android")
    async with sessions.begin() as db:
        report = await db.scalar(
            select(Job).where(
                Job.type == topic_reports.DELIVER, Job.payload["template"].astext == "topic_test"
            )
        )
        assert report is not None
        await topic_delivery.send_report(runtime.bot, db, report)
    message = stub.requests[-1]
    assert isinstance(message, SendMessage)
    assert (message.chat_id, message.message_thread_id) == (-1001234567890, 43)
