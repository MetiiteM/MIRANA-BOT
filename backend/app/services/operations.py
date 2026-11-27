import asyncio
from datetime import timedelta
from time import monotonic

from pydantic import JsonValue
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Job, Location, Panel, PanelInbound, Payment, Receipt, Service, User
from app.panels.base import PanelConflict, PanelError, PanelNotFound
from app.services import audit, defaults, panels, subscription_import, subscriptions, topic_reports
from app.services.provisioning import payload_id
from app.services.settings import SettingsStore

HEALTH_WAVE = "operations.health_wave"
PROBE = "operations.panel_probe"
RECONCILE_WAVE = "operations.reconcile_wave"
RECONCILE_SERVICE = "operations.service_reconcile"
RECEIPT_RETENTION = "operations.receipt_retention"
ALERT = "operations.alert"
OUTAGE_FAILURES = 3
RECOVERY_SUCCESSES = 2


async def health_wave(db: AsyncSession, job: Job) -> None:
    for panel_id in await db.scalars(select(Panel.id).order_by(Panel.id)):
        await queue.enqueue(
            db, PROBE, {"panel_id": panel_id}, dedupe_key=f"probe:{job.id}:{panel_id}"
        )
    await refresh_maintenance(db, job)


async def probe(db: AsyncSession, job: Job, cipher: SecretBox) -> None:
    panel = await db.get(Panel, payload_id(job, "panel_id"), with_for_update=True)
    if panel is None:
        return
    # A retry of an older scheduled probe must not revert a newer observation.
    if panel.health_at is not None and panel.health_at >= job.run_at:
        return
    started = monotonic()
    healthy, version = False, None
    try:
        async with asyncio.timeout(8), panels.driver_for(panel, cipher) as driver:
            result = await driver.health()
            healthy, version = result.healthy, result.core_version
    except (PanelError, TimeoutError):
        pass
    panel.health_latency_ms = max(0, round((monotonic() - started) * 1000))
    panel.health_at = await queue.database_now(db)
    previous = panel.health_state
    if healthy:
        panel.health_failures = 0
        panel.health_successes = min(RECOVERY_SUCCESSES, panel.health_successes + 1)
        if previous != "down" or panel.health_successes == RECOVERY_SUCCESSES:
            panel.health_state = "healthy"
            panel.status = "healthy"
        if version:
            panel.version = version
    else:
        panel.health_successes = 0
        panel.health_failures = min(OUTAGE_FAILURES, panel.health_failures + 1)
        if panel.health_failures == OUTAGE_FAILURES:
            panel.health_state = "down"
            panel.status = "unavailable"
    await refresh_maintenance(db, job)
    if previous != panel.health_state:
        await audit.log(
            db,
            actor=audit.SYSTEM,
            action="panel.health",
            entity="panel",
            entity_id=panel.id,
            before={"state": previous},
            after={"state": panel.health_state, "latency_ms": panel.health_latency_ms},
        )
        if previous == "down" or panel.health_state == "down":
            await alert(
                db,
                job,
                "ops_panel_down" if panel.health_state == "down" else "ops_panel_up",
                panel.id,
            )


async def refresh_maintenance(db: AsyncSession, job: Job) -> bool:
    await lock_key(db, "operations", "automatic-maintenance")
    await db.flush()
    states = list(
        await db.scalars(
            select(Panel.health_state)
            .join(Location, Location.panel_id == Panel.id)
            .join(PanelInbound, PanelInbound.id == Location.panel_inbound_id)
            .where(Location.enabled, PanelInbound.enabled)
        )
    )
    automatic = bool(states) and all(state == "down" for state in states)
    store = SettingsStore()
    if automatic != await store.get(db, defaults.AUTO_MAINTENANCE):
        await store.set(db, defaults.AUTO_MAINTENANCE, automatic, actor=audit.SYSTEM)
        await audit.log(
            db,
            actor=audit.SYSTEM,
            action="maintenance.automatic",
            entity="operations",
            entity_id=job.id,
            after={"active": automatic},
        )
        await alert(db, job, "ops_maintenance_on" if automatic else "ops_maintenance_off", 0)
    return automatic


async def alert(db: AsyncSession, job: Job, key: str, panel_id: int) -> None:
    if await topic_reports.enqueue(db, "errors", key, f"health:{job.id}:{key}", panel=panel_id):
        return
    recipients = await SettingsStore().get(db, defaults.ALERT_CHAT_IDS)
    for chat_id in set(recipients):
        await queue.enqueue(
            db,
            ALERT,
            {"key": key, "chat_id": chat_id, "panel_id": panel_id},
            dedupe_key=f"operation-alert:{job.id}:{key}:{chat_id}",
        )


async def reconcile_wave(db: AsyncSession, job: Job) -> None:
    rows = await db.scalars(
        select(Service.id)
        .where(Service.status.in_(("active", "expired", "disabled")))
        .where(Service.client_ref_enc.is_not(None), Service.deletion_requested.is_(False))
        .order_by(Service.id)
    )
    for service_id in rows:
        await queue.enqueue(
            db,
            RECONCILE_SERVICE,
            {"service_id": service_id},
            dedupe_key=f"drift:{job.id}:{service_id}",
        )


async def reconcile_service(db: AsyncSession, job: Job, cipher: SecretBox) -> None:
    service = await db.get(Service, payload_id(job, "service_id"), with_for_update=True)
    if (
        service is None
        or service.status not in {"active", "expired", "disabled"}
        or service.deletion_requested
    ):
        return
    panel = await db.get(Panel, service.panel_id)
    if panel is None:
        return
    fields: list[JsonValue] = []
    try:
        async with asyncio.timeout(8), panels.driver_for(panel, cipher) as driver:
            remote = await driver.get_client(subscriptions.client_ref(service, cipher))
    except (PanelConflict, PanelNotFound) as error:
        if service.source == "external":
            service.status = "disabled"
            return
        fields.append("missing_remote" if isinstance(error, PanelNotFound) else "unreachable")
    except TimeoutError:
        fields.append("unreachable")
    except PanelError:
        fields.append("unreachable")
    else:
        if service.source == "external":
            owner = await db.get(User, service.user_id)
            if remote.telegram_id is not None and (
                owner is None or remote.telegram_id != owner.telegram_id
            ):
                service.status = "disabled"
            else:
                subscription_import.refresh_external(service, remote, await queue.database_now(db))
            return
        if service.traffic_total != remote.traffic_bytes:
            fields.append("traffic")
        if service.expires_at != remote.expires_at:
            fields.append("expiry")
        # Expiry can be enforced remotely without flipping its enabled flag.
        if (service.status == "active" and not remote.enabled) or (
            service.status == "disabled" and remote.enabled
        ):
            fields.append("enabled")
    if fields:
        await audit.log(
            db,
            actor=audit.SYSTEM,
            action="panel.reconcile",
            entity="service",
            entity_id=service.id,
            after={"panel_id": panel.id, "differences": fields},
        )


async def purge_receipts(db: AsyncSession, job: Job) -> None:
    days = await SettingsStore().get(db, defaults.RECEIPT_RETENTION_DAYS)
    cutoff = await queue.database_now(db) - timedelta(days=days)
    eligible = (
        select(Receipt.id)
        .join(Payment, Receipt.payment_id == Payment.id)
        .where(
            Payment.status.in_(("approved", "auto_approved", "rejected")),
            Payment.decided_at <= cutoff,
            Receipt.image_enc.is_not(None),
        )
        .order_by(Receipt.id)
        .limit(250)
        .with_for_update(of=Receipt, skip_locked=True)
    )
    purged = list(
        await db.scalars(
            update(Receipt)
            .where(Receipt.id.in_(eligible))
            .values(image_enc=None)
            .returning(Receipt.id)
        )
    )
    if purged:
        await audit.log(
            db,
            actor=audit.SYSTEM,
            action="receipt.retention",
            entity="receipt",
            entity_id=job.id,
            after={"images_removed": len(purged)},
        )
