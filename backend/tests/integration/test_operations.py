import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from aiogram.methods import SendMessage
from pydantic import SecretStr
from sqlalchemy import func, select

from app.bot import topic_delivery
from app.bot.service_media import jalali_date
from app.core.admin_credentials import hash_password
from app.core.errors import InvalidOperation, NotFound
from app.core.security import SecretBox
from app.jobs import queue, schedules
from app.models import (
    Admin,
    AuditLog,
    Broadcast,
    BroadcastTarget,
    Job,
    Location,
    Order,
    Panel,
    PanelInbound,
    Payment,
    Plan,
    Receipt,
    Role,
    Service,
    Ticket,
    TicketMessage,
    User,
)
from app.panels.base import ClientRef, ClientState, PanelHealth, PanelUnavailable
from app.services import (
    admin_content,
    admin_data,
    audit,
    broadcast,
    defaults,
    operations,
    panels,
    subscriptions,
    support,
    topic_reports,
)
from app.services.seed import seed
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    callback_for,
    callback_payload,
    command_payload,
    feed,
    init_bot,
    settings,
)
from tests.integration.test_commerce import Sessions
from tests.integration.test_payments import CHAT

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("code", "body", "expected"),
    [
        (200, '{"status":"synced"}', "healthy"),
        (200, '{"status":"down"}', "down"),
        (200, '{"status":"stale"}', "degraded"),
        (200, '{"status":"other"}', "degraded"),
        (200, "{}", "degraded"),
        (200, "[]", "degraded"),
        (200, "<html>Login</html>", "degraded"),
        (302, '{"status":"ok"}', "degraded"),
        (502, "error", "down"),
        (200, " " * 65537 + '{"status":"ok"}', "degraded"),
    ],
    ids=["ok", "down", "stale", "unknown", "missing", "list", "html", "redirect", "502", "large"],
)
async def test_dashboard_status_contract(
    monkeypatch: pytest.MonkeyPatch, code: int, body: str, expected: str
) -> None:
    async def respond(self: httpx.AsyncClient, request: httpx.Request) -> httpx.Response:
        return httpx.Response(code, text=body, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "_send_single_request", respond)
    for kind in ("subscription", "tunnel"):
        state, _, _ = await admin_data._probe_status("https://status.invalid/", kind=kind)
        assert state == expected


async def owner(db) -> audit.Actor:
    await seed(db)
    role = await db.scalar(select(Role).where(Role.key == "owner"))
    assert role is not None
    admin = Admin(
        username="ops-fixture",
        role_id=role.id,
        password_hash=await hash_password(SecretStr("synthetic-operations-password")),
    )
    db.add(admin)
    await db.flush()
    return audit.Actor("admin", admin.id)


async def make_panel(db) -> Panel:
    panel = Panel(
        name="Fixture",
        type="xui",
        base_url="http://127.0.0.1",
        auth_mode="fixture",
        credentials_enc="fixture",
    )
    db.add(panel)
    await db.flush()
    inbound = PanelInbound(panel_id=panel.id, inbound_ref="1", label="Fixture")
    db.add(inbound)
    await db.flush()
    db.add(Location(name="Fixture", panel_id=panel.id, panel_inbound_id=inbound.id))
    return panel


async def test_automatic_maintenance_outage_and_recovery(sessions: Sessions, monkeypatch) -> None:
    available = True

    class Driver:
        async def health(self) -> PanelHealth:
            if not available:
                raise PanelUnavailable("fixture outage")
            return PanelHealth(True, "running", "fixture")

    @asynccontextmanager
    async def fake(panel, cipher):
        yield Driver()

    monkeypatch.setattr(panels, "driver_for", fake)
    runtime, telegram, config = await init_bot(sessions)
    store, cipher = SettingsStore(), SecretBox(config)
    async with sessions.begin() as db:
        panel_id = (await make_panel(db)).id
        await store.set(db, defaults.ALERT_CHAT_IDS, [CHAT + 1], actor=audit.SYSTEM)

    async def probe() -> bool:
        async with sessions.begin() as db:
            job = await queue.enqueue(db, operations.PROBE, {"panel_id": panel_id})
            await operations.probe(db, job, cipher)
            return await store.get(db, defaults.AUTO_MAINTENANCE)

    assert not await probe()
    available = False
    assert not await probe()
    assert not await probe()
    assert await probe()
    await feed(runtime, command_payload(11))
    assert telegram.screens[-1].text == defaults.TEXTS["ops_maintenance_user"]["fa"]
    await feed(runtime, command_payload(12, "/support"))
    rendered = telegram.screens[-1].text.replace("<b>", "").replace("</b>", "")
    assert rendered == defaults.TEXTS["support_home"]["fa"]
    async with sessions.begin() as db:
        await store.set(db, defaults.MAINTENANCE_MODE, True, actor=audit.SYSTEM)
    available = True
    assert await probe()
    assert not await probe()
    async with sessions() as db:
        assert await store.get(db, defaults.MAINTENANCE_MODE) is True
        alert_keys = await db.scalars(
            select(Job.payload["key"].as_string()).where(Job.type == operations.ALERT)
        )
        assert set(alert_keys) == {
            "ops_panel_down",
            "ops_panel_up",
            "ops_maintenance_on",
            "ops_maintenance_off",
        }
        assert (await db.get_one(Panel, panel_id)).health_state == "healthy"


async def test_topic_routes_and_daily_midnight_cutoff(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, telegram, _ = await init_bot(sessions)
    store = SettingsStore()
    errors = defaults.TopicDestination(chat_id=-1001234567890, thread_id=11)
    daily = defaults.TopicDestination(chat_id=errors.chat_id, thread_id=22)
    route = defaults.TopicRoutes(errors=errors, daily=daily)
    with pytest.raises(InvalidOperation, match="Invalid value"):
        defaults.ADMIN_TOPICS.validate({"receipts": {"chat_id": CHAT, "thread_id": 0}})
    boundary = datetime(2026, 11, 24, 20, 30, tzinfo=UTC)

    async def midnight(_db) -> datetime:
        return boundary

    monkeypatch.setattr(schedules, "database_now", midnight)
    schedule = schedules.PeriodicJob(
        "daily-test",
        topic_reports.DAILY,
        timedelta(days=1),
        daily_timezone=topic_reports.TEHRAN,
        delay=timedelta(minutes=1),
    )
    async with sessions.begin() as db:
        await store.set(db, defaults.ADMIN_TOPICS, route, actor=audit.SYSTEM)
        await store.set(db, defaults.ALERT_CHAT_IDS, [CHAT], actor=audit.SYSTEM)
        failure = await queue.enqueue(db, operations.PROBE, {"panel_id": 6})
        await operations.alert(db, failure, "ops_panel_down", 6)
        await operations.alert(db, failure, "ops_panel_down", 6)
        assert not list(await db.scalars(select(Job).where(Job.type == operations.ALERT)))
        (event,) = await db.scalars(select(Job).where(Job.type == topic_reports.DELIVER))
        await topic_delivery.send_report(runtime.bot, db, event)
        assert isinstance(telegram.requests[-1], SendMessage)
        assert telegram.sends[-1].chat_id == errors.chat_id
        assert telegram.sends[-1].message_thread_id == errors.thread_id
        await store.set(
            db, defaults.ADMIN_TOPICS, defaults.TopicRoutes(daily=daily), actor=audit.SYSTEM
        )
        await topic_delivery.send_report(runtime.bot, db, event)
        assert len(telegram.sends) == 1
        await schedules.schedule_due(db, [schedule])
        await schedules.schedule_due(db, [schedule])
        (summary,) = await db.scalars(select(Job).where(Job.type == topic_reports.DAILY))
        assert summary.run_at == boundary + timedelta(minutes=1)
        summary.run_at += timedelta(days=1)
        await topic_delivery.send_daily(runtime.bot, db, summary)
        message = telegram.sends[-1]
        assert message.chat_id == daily.chat_id and message.message_thread_id == daily.thread_id
        assert jalali_date(boundary - timedelta(days=1)) in message.text
        assert "شارژ کیف پول" in message.text
        general = defaults.TopicDestination(chat_id=errors.chat_id, thread_id=1)
        await store.set(
            db, defaults.ADMIN_TOPICS, defaults.TopicRoutes(backups=general), actor=audit.SYSTEM
        )
        assert await topic_reports.enqueue(db, "backups", "topic_test", "general")
        check = await db.scalar(select(Job).where(Job.payload["template"].astext == "topic_test"))
        assert check is not None
        await topic_delivery.send_report(runtime.bot, db, check)
        message = telegram.sends[-1]
        assert message.chat_id == general.chat_id and message.message_thread_id is None
        assert "پیام آزمایشی" in message.text


async def test_reconciliation_reports_and_retention_preserves_evidence(
    sessions: Sessions, monkeypatch
) -> None:
    cipher = SecretBox(settings())
    now = datetime.now(UTC)
    ref = ClientRef("1", "fixture-client", "fixture-email", "fixture-subscription")

    class Driver:
        async def get_client(self, reference: ClientRef) -> ClientState:
            assert reference == ref
            return ClientState(ref, now + timedelta(days=5), None, 4000, None, True)

    @asynccontextmanager
    async def fake(panel, key):
        yield Driver()

    monkeypatch.setattr(panels, "driver_for", fake)
    async with sessions.begin() as db:
        panel = await make_panel(db)
        user = User(telegram_id=CHAT)
        db.add(user)
        await db.flush()
        service = Service(
            user_id=user.id,
            panel_id=panel.id,
            remote_ref="fixture",
            status="active",
            plan_snapshot={},
            expires_at=now,
            traffic_total=9000,
        )
        subscriptions.assign_client(service, ref, "https://example.invalid/", cipher)
        db.add(service)
        receipts = []
        for index, status, days in (
            (1, "approved", 8),
            (2, "rejected", 6),
            (3, "needs_review", 10),
        ):
            payment = Payment(
                user_id=user.id,
                kind="wallet_topup",
                provider="card_to_card",
                amount=10,
                status=status,
                idempotency_key=f"retention-{index}",
                decided_at=now - timedelta(days=days),
            )
            db.add(payment)
            await db.flush()
            receipt = Receipt(
                payment_id=payment.id,
                file_path="private",
                image_enc=cipher.seal(b"fixture"),
                sha256=str(index) * 64,
                risk_flags=["fixture"],
            )
            db.add(receipt)
            receipts.append(receipt)
        await db.flush()
        ids = [receipt.id for receipt in receipts]
        job = await queue.enqueue(db, operations.RECONCILE_SERVICE, {"service_id": service.id})
        await operations.reconcile_service(db, job, cipher)
        cleanup = await queue.enqueue(db, operations.RECEIPT_RETENTION, {})
        await operations.purge_receipts(db, cleanup)
        await operations.purge_receipts(db, cleanup)
    async with sessions() as db:
        for index, id in enumerate(ids):
            image, digest, flags = (
                await db.execute(
                    select(Receipt.image_enc, Receipt.sha256, Receipt.risk_flags).where(
                        Receipt.id == id
                    )
                )
            ).one()
            assert (image is None) == (index == 0)
            assert digest == str(index + 1) * 64 and flags == ["fixture"]
        report = await db.scalar(select(AuditLog).where(AuditLog.action == "panel.reconcile"))
        assert report is not None and report.after == {
            "panel_id": panel.id,
            "differences": ["traffic", "expiry"],
        }
        assert (
            await db.scalar(
                select(func.count(AuditLog.id)).where(AuditLog.action == "receipt.retention")
            )
            == 1
        )


async def test_ticket_reply_ownership_and_replay(sessions: Sessions) -> None:
    async with sessions.begin() as db:
        staff = await owner(db)
        first, second = User(telegram_id=CHAT), User(telegram_id=CHAT + 1)
        db.add_all([first, second])
        await db.flush()
        actor = audit.Actor("user", first.id)
        message = await support.post(
            db, body="Fixture question", request_key="message-123", actor=actor
        )
        repeated = await support.post(
            db, body="Fixture question", request_key="message-123", actor=actor
        )
        assert message.id == repeated.id
        ticket_id = message.ticket_id
        with pytest.raises(NotFound):
            await support.get_ticket(db, ticket_id, second.id)
        result = await support.post(
            db, ticket_id=ticket_id, body="Fixture answer", request_key="reply-123", actor=staff
        )
        assert result.admin_id == staff.id
        await support.set_status(db, ticket_id, "closed", staff)
        with pytest.raises(InvalidOperation):
            await support.post(
                db, ticket_id=ticket_id, body="Later", request_key="message-124", actor=actor
            )
    async with sessions() as db:
        assert await db.scalar(select(func.count(Ticket.id))) == 1
        assert await db.scalar(select(func.count(TicketMessage.id))) == 2
        assert await db.scalar(select(func.count(Job.id)).where(Job.type == support.NOTICE)) == 1


async def test_telegram_can_open_and_read_a_ticket(sessions: Sessions) -> None:
    runtime, telegram, _ = await init_bot(sessions)
    await feed(runtime, command_payload(1, "/support"))
    button = callback_for(telegram.screens[-1], defaults.TEXTS["support_new"]["fa"])
    await feed(runtime, callback_payload(2, button))
    await feed(runtime, command_payload(3, "Fixture question <markup>"))
    async with sessions() as db:
        ticket = await db.scalar(select(Ticket))
        record = await db.scalar(select(TicketMessage))
        assert ticket is not None and record is not None and record.ticket_id == ticket.id
    assert "ثبت شد" in telegram.screens[-1].text
    latest = callback_for(telegram.screens[-1], defaults.TEXTS["support_latest"]["fa"])
    await feed(runtime, callback_payload(4, latest))
    assert "Fixture question &lt;markup&gt;" in telegram.screens[-1].text


async def test_broadcast_concurrent_rate_limits_and_uncertain_delivery(
    sessions: Sessions, monkeypatch
) -> None:
    now = datetime(2026, 11, 25, 12, tzinfo=UTC)

    async def clock(db):
        return now

    monkeypatch.setattr(
        broadcast,
        "queue",
        SimpleNamespace(
            database_now=clock,
            enqueue=queue.enqueue,
        ),
    )
    async with sessions.begin() as db:
        actor = await owner(db)
        db.add_all(
            [
                User(telegram_id=CHAT),
                User(telegram_id=CHAT + 1),
                User(telegram_id=CHAT + 2, status="blocked"),
            ]
        )
        await db.flush()
        ids = []
        for index in range(2):
            campaign = await broadcast.schedule(
                db,
                segment="all",
                value=None,
                run_at=now,
                body="Fixture broadcast",
                request_key=f"campaign-{index}",
                actor=actor,
            )
            ids.append(campaign.id)
            await broadcast.prepare(db, Job(payload={"broadcast_id": campaign.id}))

    async def claim():
        async with sessions.begin() as db:
            return await broadcast.reserve(db)

    deliveries = await asyncio.gather(claim(), claim(), claim())
    first = next(item for item in deliveries if item is not None)
    assert sum(item is not None for item in deliveries) == 1
    assert first.campaign_id == ids[0]
    async with sessions.begin() as db:
        await broadcast.complete(db, first, "sent")

    now += broadcast.GLOBAL_INTERVAL
    second = await claim()
    assert second is not None and second.user_id != first.user_id
    now += broadcast.GLOBAL_INTERVAL
    assert await claim() is None
    async with sessions.begin() as db:
        await broadcast.complete(db, second, "retry", retry_after=3)
        await broadcast.cancel(db, ids[1], actor)
    now += timedelta(seconds=2)
    assert await claim() is None
    now += timedelta(seconds=2)
    retry = await claim()
    assert retry is not None and retry.user_id == second.user_id and retry.attempt == 2
    now += broadcast.LEASE + timedelta(seconds=1)
    assert await claim() is None
    async with sessions() as db:
        stalled = await db.get_one(BroadcastTarget, (first.campaign_id, second.user_id))
        assert stalled.status == "uncertain"
        assert await db.scalar(select(func.count(BroadcastTarget.user_id))) == 4
        assert (await db.get_one(Broadcast, ids[0])).status == "completed"
        assert (await db.get_one(Broadcast, ids[1])).status == "cancelled"


async def test_dashboard_overview_and_smart_alerts(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions.begin() as db:
        await owner(db)
        panel = await make_panel(db)
        panel.health_state = "healthy"
        user = User(telegram_id=CHAT + 50)
        plan = Plan(
            name="Overview Plan", duration_days=30, traffic_bytes=10 * 1024**3, price=100_000
        )
        db.add_all([user, plan])
        await db.flush()
        db.add(
            Service(
                user_id=user.id,
                panel_id=panel.id,
                remote_ref="overview-ref",
                plan_snapshot={"name": "Overview Plan"},
                status="active",
            )
        )

    async with sessions() as db:
        clean = await admin_data.dashboard(db)
    assert clean.active_services == 1
    assert clean.attention_needed == 0
    assert clean.alerts == []
    assert {item.key: item.state for item in clean.services_status} == {
        "bot": "healthy",
        "panel": "healthy",
        "subscription": "unconfigured",
        "tunnel": "unconfigured",
    }

    async def fake_probe(url: str, *, kind: str) -> tuple[str, str, str | None]:
        if kind == "tunnel":
            return "healthy", "پایدار", f"url={url}"
        return "down", "قطع", "subscription: HTTP 503"

    monkeypatch.setattr(admin_data, "_probe_status", fake_probe)

    async with sessions.begin() as db:
        actor = audit.Actor("admin", 1)
        await admin_content.set_setting(
            db, defaults.TUNNEL_STATUS_URL.key, "http://127.0.0.1:37434/api/v1/status", actor
        )
        await admin_content.set_setting(
            db, defaults.SUBSCRIPTION_STATUS_URL.key, "https://sub.example.invalid/status", actor
        )
        panel = (await db.scalars(select(Panel))).one()
        panel.health_state = "down"
        user = (await db.scalars(select(User))).one()
        plan = (await db.scalars(select(Plan))).one()
        order = Order(
            user_id=user.id,
            plan_id=plan.id,
            kind="new",
            amount=100_000,
            final_amount=100_000,
            status="paid",
            idempotency_key="overview-paid-1",
        )
        db.add(order)
        await db.flush()
        db.add(
            Payment(
                user_id=user.id,
                kind="order",
                order_id=order.id,
                provider="card_to_card",
                amount=100_000,
                status="needs_review",
                idempotency_key="overview-pay-1",
            )
        )
        db.add(Job(type="provision.new", payload={}, status="dead_letter"))

    async with sessions() as db:
        faulted = await admin_data.dashboard(db)

    assert faulted.paid_today == 1
    assert faulted.pending_provisioning == 1
    assert faulted.pending_reviews == 1
    assert faulted.dead_letter_jobs == 1
    assert {item.key: item.state for item in faulted.services_status} == {
        "bot": "degraded",
        "panel": "down",
        "subscription": "down",
        "tunnel": "healthy",
    }
    codes = {alert.code for alert in faulted.alerts}
    assert {
        "panel_down",
        "dead_letter_jobs",
        "pending_reviews",
        "pending_provisioning",
        "subscription_down",
    } <= codes
    assert "tunnel_down" not in codes
    assert faulted.attention_needed == len(faulted.alerts)


async def test_status_url_setting_validation(sessions: Sessions) -> None:
    async with sessions.begin() as db:
        actor = await owner(db)
        with pytest.raises(InvalidOperation):
            await admin_content.set_setting(
                db, defaults.TUNNEL_STATUS_URL.key, "http://192.0.2.10/status", actor
            )
        with pytest.raises(InvalidOperation):
            await admin_content.set_setting(
                db,
                defaults.SUBSCRIPTION_STATUS_URL.key,
                "https://user:pass@status.example.invalid/s",
                actor,
            )
        saved_tunnel = await admin_content.set_setting(
            db, defaults.TUNNEL_STATUS_URL.key, "http://127.0.0.1:37434/api/v1/status", actor
        )
        saved_sub = await admin_content.set_setting(
            db, defaults.SUBSCRIPTION_STATUS_URL.key, "https://status.example.invalid/health", actor
        )
        assert saved_tunnel.value == "http://127.0.0.1:37434/api/v1/status"
        assert saved_sub.value == "https://status.example.invalid/health"


async def test_stale_callback_and_uneditable_media_fallback(sessions: Sessions) -> None:
    from aiogram import Bot
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup
    from aiogram.methods.base import TelegramMethod

    from app.bot.dispatcher import build_bot
    from tests.integration.test_bot_runtime import (
        StubTelegram,
        callback_payload,
        command_payload,
        feed,
    )

    class StaleMediaTelegram(StubTelegram):
        async def make_request(
            self, bot: Bot, method: TelegramMethod[object], timeout: int | None = None
        ) -> object:
            if isinstance(method, AnswerCallbackQuery):
                raise TelegramBadRequest(method, "Bad Request: query is too old")
            if isinstance(method, EditMessageReplyMarkup):
                raise TelegramBadRequest(method, "Bad Request: message can't be edited")
            return await super().make_request(bot, method, timeout)

    async with sessions.begin() as db:
        await seed(db)
    stub = StaleMediaTelegram()
    runtime = build_bot(settings(), sessions, session=stub)
    await feed(runtime, command_payload(1))
    markup = stub.screens[-1].reply_markup
    assert markup is not None
    callback_data = markup.inline_keyboard[0][0].callback_data
    assert callback_data is not None
    payload = callback_payload(2, callback_data, photo=True)
    await feed(runtime, payload)
    assert "در حال تعمیر" not in stub.screens[-1].text
    assert stub.sends[-1].reply_markup is not None


async def test_dashboard_multi_tunnel_bundle(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions.begin() as db:
        await seed(db)
        actor = await owner(db)
        await admin_content.set_setting(
            db, defaults.TUNNEL_STATUS_URL.key, "https://status.example.invalid/tunnels", actor
        )
        await admin_content.set_setting(
            db, defaults.SUBSCRIPTION_STATUS_URL.key, "https://status.example.invalid/sub", actor
        )

    async def fake_fetch(
        url: str, *, kind: str
    ) -> tuple[dict[str, object] | None, tuple[str, str, str | None]]:
        if kind == "subscription":
            return {"status": "healthy"}, ("healthy", "هماهنگ", "status=healthy")
        return (
            {
                "status": "degraded",
                "tunnels": [
                    {
                        "key": "femitun",
                        "name": "تونل فمیفای (آمریکا)",
                        "status": "up",
                        "summary": "۴/۴ مسیر · امتیاز ۷۶",
                        "detail": "score=76",
                    },
                    {
                        "key": "backpack",
                        "name": "تونل بک‌پک (اکو)",
                        "status": "degraded",
                        "summary": "تأخیر بالا",
                        "detail": "rtt=420ms",
                    },
                ],
            },
            ("degraded", "تأخیر", "status=degraded"),
        )

    monkeypatch.setattr(admin_data, "_fetch_status_json", fake_fetch)

    async with sessions() as db:
        board = await admin_data.dashboard(db)

    by_key = {item.key: item for item in board.services_status}
    assert {"bot", "panel", "subscription", "tunnel:femitun", "tunnel:backpack"} == set(by_key)
    assert by_key["tunnel:femitun"].label == "تونل فمیفای (آمریکا)"
    assert by_key["tunnel:femitun"].state == "healthy"
    assert by_key["tunnel:backpack"].state == "degraded"
    tunnel_alerts = [alert for alert in board.alerts if alert.code == "tunnel_degraded"]
    assert len(tunnel_alerts) == 1
    assert "تونل بک‌پک (اکو)" in tunnel_alerts[0].cause


async def test_admin_assign_vless_config_to_user(sessions: Sessions) -> None:
    from uuid import uuid4

    from app.panels.base import ClientRef, ClientState, LocatedSubscription, Usage
    from app.services import subscription_import, subscriptions

    target_uuid = uuid4()
    found_ref = ClientRef("1", str(target_uuid), "CustomPanelUser", "subsecret1234567890")

    class FakeLookupDriver:
        capabilities = frozenset({"lookup_subscription"})

        async def __aenter__(self) -> "FakeLookupDriver":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def lookup_subscription(self, credential: object) -> LocatedSubscription | None:
            if str(credential) == str(target_uuid):
                return LocatedSubscription(
                    ClientState(found_ref, None, None, 10 * 1024**3, 0, True),
                    Usage(100, 200),
                    "https://sub.example.invalid/sub/subsecret1234567890",
                )
            return None

    async with sessions.begin() as db:
        await seed(db)
        actor = await owner(db)
        user = User(telegram_id=987654)
        db.add(user)
        await db.flush()
        panel = await make_panel(db)
        panel.type = "xui"

    from app.services import panels

    orig = panels.driver_for
    try:
        panels.driver_for = lambda *_: FakeLookupDriver()  # type: ignore[assignment]
        async with sessions.begin() as db:
            result = await subscription_import.admin_assign(
                db,
                user.telegram_id,
                f"vless://{target_uuid}@example.invalid:443?type=tcp#PanelLabel",
                SecretBox(settings()),
                actor,
            )
    finally:
        panels.driver_for = orig

    assert result.created is True
    async with sessions() as db:
        assigned = await db.get(Service, result.service_id)
        assert assigned is not None
        assert assigned.user_id == user.id
        assert assigned.config_name == "CustomPanelUser"
        notify = (await db.scalars(select(Job).where(Job.type == subscriptions.NOTIFY))).all()
        assert any(j.payload.get("service_id") == result.service_id for j in notify)


async def test_admin_adjust_service_updates_panel_and_db(sessions: Sessions) -> None:
    from uuid import uuid4

    from app.panels.base import ClientRef
    from app.schemas.admin import ServiceAdjustIn
    from app.services import panels, subscriptions

    ref = ClientRef("1", str(uuid4()), "Femify-User-1", "subtoken1234567890")
    calls: list[str] = []

    class FakeAdjustDriver:
        async def __aenter__(self) -> "FakeAdjustDriver":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def reset_traffic(self, target: ClientRef) -> None:
            assert target == ref
            calls.append("reset")

        async def update_client(self, target: ClientRef, patch: object) -> None:
            assert target == ref
            calls.append("update")

    cipher = SecretBox(settings())
    async with sessions.begin() as db:
        await seed(db)
        actor = await owner(db)
        user = User(telegram_id=555666)
        db.add(user)
        await db.flush()
        panel = await make_panel(db)
        svc = Service(
            user_id=user.id,
            panel_id=panel.id,
            remote_ref=subscriptions.remote_reference(ref),
            status="active",
            config_name="Femify-User-1",
            plan_snapshot={"name": "VIP"},
            traffic_total=10 * 1024**3,
            traffic_used_cached=5 * 1024**3,
            client_ref_enc=subscriptions.encrypt_client_ref(ref, cipher),
        )
        db.add(svc)
        await db.flush()
        svc_id = svc.id

    orig = panels.driver_for
    try:
        panels.driver_for = lambda *_: FakeAdjustDriver()  # type: ignore[assignment]
        async with sessions.begin() as db:
            for delta in (-11, 0.0000000001):
                with pytest.raises(InvalidOperation, match="positive limit"):
                    await admin_data.adjust_service(
                        db, svc_id, ServiceAdjustIn(add_traffic_gb=delta), cipher, actor
                    )
            assert not calls
        async with sessions.begin() as db:
            updated = await admin_data.adjust_service(
                db,
                svc_id,
                ServiceAdjustIn(
                    add_days=15,
                    add_traffic_gb=10,
                    enabled=True,
                    reset_traffic=True,
                    config_name="Femify-Renamed",
                ),
                cipher,
                actor,
            )
    finally:
        panels.driver_for = orig

    assert calls == ["reset", "update"]
    assert updated.traffic_used_cached == 0
    assert updated.traffic_total == 10 * 1024**3 + 10_000_000_000
    assert updated.config_name == "Femify-Renamed"
    assert updated.expires_at is not None


async def test_bot_views_replaces_stale_menu_on_new_send(sessions: Sessions) -> None:
    from aiogram.methods import DeleteMessage

    from app.bot.dispatcher import build_bot
    from tests.integration.test_bot_runtime import StubTelegram, command_payload, feed

    async with sessions.begin() as db:
        await seed(db)
    stub = StubTelegram()
    runtime = build_bot(settings(), sessions, session=stub)
    await feed(runtime, command_payload(1))
    first_menu_id = stub.sends[-1].message_id if hasattr(stub.sends[-1], "message_id") else None
    await feed(runtime, command_payload(2))
    deletes = [req for req in stub.requests if isinstance(req, DeleteMessage)]
    assert len(deletes) >= 1
    assert first_menu_id is None or any(d.message_id == 1 for d in deletes)
