import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from aiogram.methods import DeleteMessage, EditMessageText
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import func, select

from app.bot.middleware import Throttle
from app.core.errors import CommerceError
from app.core.security import SecretBox
from app.models import AuditLog, Service, User
from app.services import orders, panels, subscription_import, subscriptions
from tests.integration.test_bot_runtime import (
    callback_for,
    callback_payload,
    command_payload,
    feed,
    init_bot,
)
from tests.integration.test_commerce import CHAT, Sessions, configure
from tests.panel_fake import FakeXui

pytestmark = pytest.mark.asyncio
UUID = "335a20db-61aa-4332-8776-10bb125070cf"
TOKEN = "test-sub-f4Tca91Z"
URL = f"https://subscription.example.invalid/{TOKEN}"


def publish(fake: FakeXui, *, owner: int = 0, shared: bool = False) -> None:
    inbound, clients = fake.rows(1)
    client = {
        **clients[0],
        "id": UUID,
        "email": "external-fixture",
        "subId": TOKEN,
        "tgId": str(owner),
        "expiryTime": int((datetime.now(UTC) + timedelta(days=15)).timestamp() * 1000),
        "totalGB": 20 * 1024**3,
        "limitIp": 0,
        "enable": True,
    }
    if shared:
        clients.append(
            {
                **client,
                "id": "21d918a4-d4ff-4cac-9688-e1ac6bfe198e",
                "email": "different-fixture",
            }
        )
    inbound["settings"] = json.dumps({"clients": [*clients, client]})
    inbound["clientStats"].append({"email": client["email"], "up": 1024**3, "down": 2 * 1024**3})


async def test_customer_adds_existing_subscription_by_uuid_then_update_link(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticks = iter(range(100))
    runtime, stub, settings = await init_bot(
        sessions, throttle=Throttle(lambda: float(next(ticks)))
    )
    cipher = SecretBox(settings)
    _, _, _, harness = await configure(sessions, cipher)
    monkeypatch.setattr(panels, "driver_for", harness.service.driver)
    publish(harness.fake)
    await feed(runtime, command_payload(1))
    await feed(runtime, callback_payload(2, callback_for(stub.screens[-1], "📦 سرویس‌های من")))
    add = callback_for(stub.screens[-1], "🔗 افزودن اشتراک موجود")
    await feed(runtime, callback_payload(3, add))
    assert "UUID" in stub.screens[-1].text
    payload = command_payload(4, "invalid")
    payload["message"].pop("entities")
    await feed(runtime, payload)
    assert "ورودی قابل خواندن نیست" in stub.screens[-1].text
    payload["update_id"] = payload["message"]["message_id"] = 5
    payload["message"]["text"] = UUID.upper()
    await feed(runtime, payload)
    success = stub.screens[-1]
    assert isinstance(success, EditMessageText) and success.message_id == 100
    assert "اضافه شد" in success.text and UUID.upper() not in success.text
    assert len(stub.sends) == 1
    assert any(isinstance(request, DeleteMessage) for request in stub.requests)
    await feed(runtime, callback_payload(6, callback_for(success, "مشاهدهٔ اشتراک")))
    details = stub.screens[-1]
    assert "اشتراک افزوده‌شده" in details.text and "حجم باقی‌مانده" in details.text
    assert isinstance(details.reply_markup, InlineKeyboardMarkup)
    assert [button.text for row in details.reply_markup.inline_keyboard for button in row] == [
        "بازگشت"
    ]
    async with sessions.begin() as db:
        service = await db.scalar(select(Service))
        assert service is not None and service.source == "external"
        assert service.traffic_used_cached == 3 * 1024**3
        assert service.traffic_total == 20 * 1024**3
        assert service.sub_url_token is None
        result = await subscription_import.link(db, CHAT, URL + "#MyVPN", cipher)
        assert result.service_id == service.id and not result.created
        await db.refresh(service)
        assert subscriptions.subscription_url(service, cipher) == URL
        assert UUID not in (service.client_ref_enc or "")
        with pytest.raises(CommerceError):
            await subscriptions.request_delete(db, CHAT, service.id, "delete-external")
        with pytest.raises(CommerceError):
            await orders.adjustment_offer(db, CHAT, service.id, orders.OrderKind.RENEW)
        await db.flush()
        assert await db.scalar(select(func.count()).select_from(Service)) == 1
    assert not harness.fake.mutations


async def test_concurrent_claims_share_one_service_and_respect_panel_owner(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, settings = await init_bot(sessions)
    cipher = SecretBox(settings)
    _, _, _, harness = await configure(sessions, cipher)
    monkeypatch.setattr(panels, "driver_for", harness.service.driver)
    publish(harness.fake)
    async with sessions.begin() as db:
        db.add_all([User(telegram_id=CHAT), User(telegram_id=CHAT + 1)])

    async def attempt(telegram_id: int, credential: str) -> int | None:
        try:
            async with sessions.begin() as db:
                return (
                    await subscription_import.link(db, telegram_id, credential, cipher)
                ).service_id
        except subscription_import.SubscriptionNotLinkable:
            return None

    by_uuid, by_link = await asyncio.gather(attempt(CHAT, UUID), attempt(CHAT + 1, URL))
    assert (by_uuid is None) != (by_link is None)
    winner = CHAT if by_uuid else CHAT + 1
    other = CHAT + 1 if by_uuid else CHAT
    assert await attempt(other, URL) is None
    inbound, clients = harness.fake.rows(1)
    clients[-1]["tgId"] = str(other)
    inbound["settings"] = json.dumps({"clients": clients})
    assert await attempt(winner, UUID) is None
    assert await attempt(other, UUID) is None
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Service)) == 1
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "service.link_external")
            )
            == 1
        )
    assert not harness.fake.mutations


async def test_foreign_url_is_not_requested_and_shared_tokens_are_rejected(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, settings = await init_bot(sessions)
    cipher = SecretBox(settings)
    _, _, _, harness = await configure(sessions, cipher)
    monkeypatch.setattr(panels, "driver_for", harness.service.driver)
    publish(harness.fake, owner=CHAT, shared=True)
    async with sessions.begin() as db:
        db.add(User(telegram_id=CHAT))
    async with sessions.begin() as db:
        with pytest.raises(subscription_import.SubscriptionNotLinkable):
            await subscription_import.link(db, CHAT, f"http://127.0.0.1/{TOKEN}", cipher)
    assert not harness.fake.requests
    async with sessions.begin() as db:
        for credential in (UUID, URL):
            with pytest.raises(subscription_import.SubscriptionNotLinkable):
                await subscription_import.link(db, CHAT, credential, cipher)
        assert await db.scalar(select(func.count()).select_from(Service)) == 0
    assert harness.fake.requests["GET panel/api/inbounds/list"] == 2
    inbound, clients = harness.fake.rows(1)
    inbound["settings"] = json.dumps(
        {"clients": [client for client in clients if client["email"] != "different-fixture"]}
    )
    async with sessions.begin() as db:
        result = await subscription_import.link(db, CHAT, URL, cipher)
        service = await db.get_one(Service, result.service_id)
        assert result.created and subscriptions.subscription_url(service, cipher) == URL
    assert not harness.fake.mutations
