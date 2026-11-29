import asyncio
import os
import shutil
import socket
from contextlib import suppress
from datetime import timedelta
from pathlib import Path
from secrets import token_hex

import pyotp
import pytest
import uvicorn
from pydantic import SecretStr
from sqlalchemy import func, select

from app import main
from app.core.admin_credentials import hash_password
from app.core.security import SecretBox
from app.jobs import queue
from app.models import (
    Admin,
    AdminRecoveryCode,
    BankCard,
    Location,
    Panel,
    PanelInbound,
    Payment,
    Plan,
    PlanLocation,
    Role,
    User,
    WalletEntry,
)
from app.payments.receipts import sanitize
from app.services import admin_auth, audit, checkout, payment_admins, support
from app.services.bot_content import Audience, load_menu
from app.services.seed import seed
from tests.integration.test_bot_runtime import settings
from tests.integration.test_commerce import Sessions
from tests.integration.test_payments import CHAT, card_number, sample_image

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
    password = "isolated-browser-fixture-2026"
    secret = pyotp.random_base32()
    recovery = token_hex(10)
    number = card_number(1)
    image = await sanitize(sample_image("maroon"))
    async with sessions.begin() as db:
        await seed(db)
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
        panel = Panel(
            name="پنل آزمایشی تهران",
            type="xui",
            base_url="https://panel.example.invalid",
            auth_mode="cookie_login",
            credentials_enc=cipher.encrypt(SecretStr("fixture-only")),
            is_staging=True,
            capabilities_json=["sub_url"],
        )
        db.add(panel)
        await db.flush()
        inbound = PanelInbound(
            panel_id=panel.id, inbound_ref="1", label="مسیر اصلی", port=2053, protocol_notes="vless"
        )
        db.add(inbound)
        await db.flush()
        location = Location(name="ایران آزمایشی", panel_id=panel.id, panel_inbound_id=inbound.id)
        db.add(location)
        await db.flush()
        catalog_location_id = location.id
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
                "MIRANA_E2E_RECEIPT": receipt_path,
            },
        )
        assert await asyncio.wait_for(proc.wait(), timeout=165) == 0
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
        assert plan is not None and plan.price == 500_000 and plan.traffic_bytes == 536_870_912
        assert await db.get(PlanLocation, (plan.id, catalog_location_id)) is not None
        menu = await load_menu(db)
        assert menu.root_id is not None
        first, second, *_ = menu.children(menu.root_id, Audience(0, frozenset()))
        assert first.key == "my_services"
        assert second.key == "buy" and second.label("fa") == "خرید از مرورگر آزمایشی"
