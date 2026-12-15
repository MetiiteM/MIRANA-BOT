from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta

from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import CommerceError
from app.core.security import SecretBox
from app.jobs import queue
from app.jobs.schedules import PeriodicJob
from app.models import Job, Order, Panel, Service, User
from app.panels.base import (
    Capability,
    ClientPatch,
    CreateClient,
    PanelDriver,
    PanelLastClient,
    PanelNotFound,
)
from app.services import (
    audit,
    defaults,
    orders,
    panels,
    payment_summary,
    referrals,
    subscriptions,
    topic_reports,
)
from app.services.settings import SettingsStore
from app.services.subscriptions import Notice

MAINTAIN = "commerce.maintain"
SYNC = "commerce.sync"
SCHEDULES = (PeriodicJob("commerce-maintenance", MAINTAIN, timedelta(minutes=1)),)
type DriverFactory = Callable[[Panel, SecretBox], AbstractAsyncContextManager[PanelDriver]]


def payload_id(job: Job, key: str) -> int:
    value = job.payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value < 2**63:
        raise CommerceError("A commerce job is missing its target.")
    return value


async def _panel(session: AsyncSession, panel_id: int) -> Panel:
    panel = await session.get(Panel, panel_id)
    if panel is None:
        raise CommerceError("The service panel is unavailable.")
    return panel


async def _notify_user(
    session: AsyncSession,
    service: Service,
    kind: Notice,
    key: str,
    *,
    order_id: int = 0,
) -> None:
    user = await session.get(User, service.user_id)
    if user is not None:
        await subscriptions.notice(
            session,
            kind,
            chat_id=user.telegram_id,
            key=key,
            service_id=service.id,
            order_id=order_id,
        )


class Provisioning:
    def __init__(self, cipher: SecretBox, driver: DriverFactory = panels.driver_for) -> None:
        self.cipher = cipher
        self.driver = driver

    async def apply_order(self, session: AsyncSession, job: Job) -> None:
        order = await session.get(Order, payload_id(job, "order_id"), with_for_update=True)
        if order is None or order.status not in orders.ACTIVE_ADJUSTMENT:
            return
        if order.service_id is None:
            raise CommerceError("The paid order has no assigned service.")
        service = await orders.owned_service(session, order.user_id, order.service_id, lock=True)
        intent = orders.intent_for(order)
        offer = intent.offer
        await orders.transition(session, order, "provisioning", audit.SYSTEM)
        panel = await _panel(session, service.panel_id)
        if intent.staging_only and not panel.is_staging:
            raise CommerceError("This order requires a staging panel.")
        await lock_key(session, "panel-inbound", f"{panel.id}:{offer.inbound}")
        async with self.driver(panel, self.cipher) as driver:
            if order.kind == orders.OrderKind.NEW:
                if Capability.SUB_URL not in driver.capabilities:
                    raise CommerceError("The panel has no configured subscription base URL.")
                ref = await driver.create_client(
                    CreateClient(
                        service.id,
                        offer.inbound,
                        intent.target_expiry,
                        intent.target_traffic,
                        offer.device_limit,
                        config_name=service.config_name,
                    )
                )
                subscriptions.assign_client(
                    service, ref, driver.build_subscription_url(ref), self.cipher
                )
            else:
                ref = subscriptions.client_ref(service, self.cipher)
                await driver.update_client(
                    ref,
                    ClientPatch(
                        expires_at=intent.target_expiry,
                        traffic_bytes=intent.target_traffic,
                        enabled=True,
                    ),
                )
        now = await queue.database_now(session)
        service.status = (
            "expired" if intent.target_expiry and intent.target_expiry <= now else "active"
        )
        service.expires_at = intent.target_expiry
        service.traffic_total = intent.target_traffic
        await orders.transition(session, order, "completed", audit.SYSTEM)
        key = f"order:{order.id}"
        await subscriptions.event(session, service.id, order.kind, key, order_id=order.id)
        if (
            order.kind == orders.OrderKind.NEW
            and not order.is_trial
            and order.final_amount > 0
            and not intent.staging_only
        ):
            await queue.enqueue(
                session,
                referrals.AWARD,
                {"order_id": order.id},
                dedupe_key=f"referral-award:{order.id}",
            )
        if not order.is_trial and order.kind in {
            orders.OrderKind.NEW,
            orders.OrderKind.RENEW,
            orders.OrderKind.ADD_DAYS,
            orders.OrderKind.ADD_TRAFFIC,
        }:
            language = await SettingsStore().get(session, defaults.DEFAULT_LANGUAGE)
            summary = await payment_summary.describe(session, order=order)
            fields = await payment_summary.format_fields(session, summary, language)
            await topic_reports.enqueue(
                session,
                "sales",
                f"topic_sale_{order.kind}",
                key,
                order=order.id,
                service=service.id,
                amount_rial=order.final_amount,
                customer=fields["customer"],
                plan=fields["plan"],
                specs=fields["specs"],
                config=fields["config"],
            )
        await _notify_user(
            session,
            service,
            "ready" if order.kind == orders.OrderKind.NEW else "adjusted",
            key,
            order_id=order.id,
        )

    async def delete(self, session: AsyncSession, job: Job) -> None:
        service = await session.get(Service, payload_id(job, "service_id"), with_for_update=True)
        if service is None or service.status == "deleted" or not service.deletion_requested:
            return
        panel = await _panel(session, service.panel_id)
        ref = subscriptions.client_ref(service, self.cipher)
        await lock_key(session, "panel-inbound", f"{panel.id}:{ref.inbound_id}")
        async with self.driver(panel, self.cipher) as driver:
            try:
                await driver.delete_client(ref)
            except PanelLastClient:
                await driver.update_client(ref, ClientPatch(enabled=False))
        await self._sync_deleted(session, service, f"deleted:{job.id}")

    async def _sync_deleted(self, session: AsyncSession, service: Service, key: str) -> None:
        service.status = "deleted"
        service.deletion_requested = False
        service.sub_url_token = None
        service.client_ref_enc = None
        await subscriptions.event(session, service.id, "deleted", key)
        await _notify_user(session, service, "deleted", key)

    async def sync(self, session: AsyncSession, job: Job) -> None:
        panel = await _panel(session, payload_id(job, "panel_id"))
        services = list(
            await session.scalars(
                select(Service)
                .where(
                    Service.panel_id == panel.id,
                    Service.status.in_(("active", "expired")),
                    Service.client_ref_enc.is_not(None),
                    ~Service.deletion_requested,
                )
                .order_by(Service.id)
                .with_for_update(skip_locked=True)
            )
        )
        if not services:
            return
        refs = {subscriptions.client_ref(service, self.cipher): service for service in services}
        async with self.driver(panel, self.cipher) as driver:
            usage = await driver.get_usage_bulk(list(refs))
            missing: list[Service] = []
            for ref, service in refs.items():
                if ref not in usage:
                    try:
                        await driver.get_client(ref)
                    except PanelNotFound:
                        missing.append(service)
        for service in missing:
            await self._sync_deleted(session, service, f"panel-deleted:{service.id}")
        missing_ids = {service.id for service in missing}
        now = await queue.database_now(session)
        store = SettingsStore()
        days = await store.get(session, defaults.EXPIRY_WARNING_DAYS)
        percent = await store.get(session, defaults.TRAFFIC_WARNING_PERCENT)
        for ref, service in refs.items():
            if service.id in missing_ids:
                continue
            expired = service.expires_at is not None and service.expires_at <= now
            if expired:
                service.status = "expired"
            elif (
                service.expires_at is not None
                and days
                and service.expires_at <= now + timedelta(days=days)
            ):
                await _notify_user(
                    session, service, "expiry", f"{service.id}:{service.expires_at.isoformat()}"
                )
            if ref in usage:
                service.traffic_used_cached = min(usage[ref].used_bytes, 2**63 - 1)
                service.last_synced_at = now
                if (
                    not expired
                    and service.traffic_total
                    and service.traffic_used_cached * 100 >= service.traffic_total * percent
                ):
                    await _notify_user(
                        session, service, "traffic", f"{service.id}:{service.traffic_total}"
                    )

    async def maintain(self, session: AsyncSession, job: Job) -> None:
        now = await queue.database_now(session)
        stale = await session.scalars(
            select(Order)
            .where(
                Order.status == "awaiting_payment",
                Order.expires_at <= now,
                ~orders.review_pending(Order.id),
            )
            .with_for_update(skip_locked=True)
            .limit(100)
        )
        for order in stale:
            if not await session.scalar(select(orders.review_pending(order.id))):
                await orders.transition(session, order, "expired", audit.SYSTEM)
        slot = int(now.timestamp()) // 300
        panel_ids = await session.scalars(
            select(Service.panel_id)
            .where(
                Service.status.in_(("active", "expired")),
                Service.client_ref_enc.is_not(None),
            )
            .distinct()
        )
        for panel_id in panel_ids:
            await queue.enqueue(
                session,
                SYNC,
                {"panel_id": panel_id},
                dedupe_key=f"sync:{panel_id}:{slot}",
                max_attempts=2,
            )
        await self._failed_orders(session)
        await self._failed_deletions(session)

    async def _failed_orders(self, session: AsyncSession) -> None:
        rows = await session.execute(
            select(Order, Job)
            .join(
                Job,
                Job.payload["order_id"].as_string() == cast(Order.id, String),
            )
            .where(
                Job.type == orders.PROVISION,
                Job.status == "dead_letter",
                Order.status.in_(orders.ACTIVE_ADJUSTMENT),
            )
            .with_for_update(of=Order, skip_locked=True)
            .limit(100)
        )
        for order, job in rows:
            await orders.transition(session, order, "failed", audit.SYSTEM)
            if order.service_id is not None:
                service = await orders.owned_service(
                    session, order.user_id, order.service_id, lock=True
                )
                if order.kind == orders.OrderKind.NEW:
                    service.status = "failed"
                await _notify_user(
                    session, service, "failed", f"order:{order.id}", order_id=order.id
                )
            await self._alert(session, job, order_id=order.id)

    async def _failed_deletions(self, session: AsyncSession) -> None:
        rows = await session.execute(
            select(Service, Job)
            .join(
                Job,
                Job.payload["service_id"].as_string() == cast(Service.id, String),
            )
            .where(
                Job.type == subscriptions.DELETE,
                Job.status == "dead_letter",
                Service.deletion_requested,
            )
            .order_by(Job.id.desc())
            .with_for_update(of=Service, skip_locked=True)
            .limit(100)
        )
        for service, failed in rows:
            newest = await session.scalar(
                select(Job.id)
                .where(
                    Job.type == subscriptions.DELETE,
                    Job.payload["service_id"].as_string() == str(service.id),
                )
                .order_by(Job.id.desc())
                .limit(1)
            )
            if failed.id == newest and service.deletion_requested:
                service.deletion_requested = False
                await _notify_user(session, service, "delete_failed", f"job:{failed.id}")
                await self._alert(session, failed)

    async def _alert(self, session: AsyncSession, job: Job, *, order_id: int = 0) -> None:
        if await topic_reports.enqueue(
            session,
            "errors",
            "notice_admin" if order_id else "topic_delete_failed",
            f"provisioning:{job.id}",
            order=order_id,
            job=job.id,
        ):
            return
        chat_ids = await SettingsStore().get(session, defaults.ALERT_CHAT_IDS)
        for chat_id in set(chat_ids):
            await subscriptions.notice(
                session,
                "admin",
                chat_id=chat_id,
                key=f"job:{job.id}",
                order_id=order_id,
                source_job_id=job.id,
            )
