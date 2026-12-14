import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import LinkDelivery
from app.core.errors import CommerceError, NotFound, SecretDecryptionError
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Panel, Plan, Service, ServiceEvent
from app.panels.base import ClientRef, PanelError
from app.panels.xui.share_links import fetch_config, with_display_name
from app.services import audit, catalog, defaults, orders, panels
from app.services.settings import SettingsStore

DELETE = "commerce.delete"
NOTIFY = "commerce.notify"
type Notice = Literal[
    "ready", "adjusted", "deleted", "expiry", "traffic", "failed", "delete_failed", "admin"
]


def remote_reference(ref: ClientRef) -> str:
    return hashlib.sha256(f"{ref.inbound_id}:{ref.client_id}".encode()).hexdigest()


def encrypt_client_ref(ref: ClientRef, cipher: SecretBox) -> str:
    return cipher.encrypt(SecretStr(json.dumps(asdict(ref))))


def assign_client(service: Service, ref: ClientRef, url: str, cipher: SecretBox) -> None:
    service.remote_ref = remote_reference(ref)
    service.client_ref_enc = encrypt_client_ref(ref, cipher)
    service.sub_url_token = cipher.encrypt(SecretStr(url))


def client_ref(service: Service, cipher: SecretBox) -> ClientRef:
    if not service.client_ref_enc:
        raise CommerceError("The service has no registered panel client.")
    return ClientRef(**json.loads(cipher.decrypt(service.client_ref_enc).get_secret_value()))


def subscription_url(service: Service, cipher: SecretBox) -> str | None:
    if (
        service.status != "active"
        or service.deletion_requested
        or not service.sub_url_token
        or service.expires_at is not None
        and service.expires_at <= datetime.now(UTC)
    ):
        return None
    return cipher.decrypt(service.sub_url_token).get_secret_value()


async def link_delivery(db: AsyncSession, service: Service) -> LinkDelivery:
    if service.link_delivery is not None:
        return service.link_delivery
    plan_id = service.plan_snapshot.get("plan_id")
    if type(plan_id) is int and -1 < plan_id < 2**63:
        override = await db.scalar(select(Plan.link_delivery).where(Plan.id == plan_id))
        if override is not None:
            return override
    return await SettingsStore().get(db, defaults.LINK_DELIVERY)


async def use_panel_subscription(db: AsyncSession) -> bool:
    return db.info.get("storefront") is not None and await SettingsStore().get(
        db, defaults.PANEL_SUBSCRIPTION
    )


def display_name(service: Service, cipher: SecretBox, use_panel: bool) -> str | None:
    if use_panel and service.client_ref_enc:
        return client_ref(service, cipher).email
    return service.config_name


async def delivery_url(
    db: AsyncSession, service: Service, cipher: SecretBox, use_panel: bool
) -> str | None:
    url = subscription_url(service, cipher)
    # A UUID-only import may have a client reference but no right to the subscription.
    if not url or not use_panel:
        return url
    panel = await db.get(Panel, service.panel_id)
    if panel is None or not service.client_ref_enc:
        return None
    try:
        async with panels.driver_for(panel, cipher) as driver:
            return driver.build_subscription_url(client_ref(service, cipher))
    except PanelError:
        return None


def _gibibytes(value: int) -> str:
    bytes_per_gib = 1024**3
    precision = 2
    scale = 10**precision
    scaled = (value * scale + bytes_per_gib // 2) // bytes_per_gib
    while value > 0 and not scaled:
        precision += 1
        scale *= 10
        scaled = (value * scale + bytes_per_gib // 2) // bytes_per_gib
    whole, fraction = divmod(scaled, scale)
    return f"{whole}.{fraction:0{precision}d}".rstrip("0").rstrip(".")


def format_stats_text(service: Service, language: str = "fa") -> str:
    now = datetime.now(UTC)
    if service.traffic_total is None:
        traffic = "نامحدود" if language == "fa" else "Unlimited"
    else:
        remaining = max(0, service.traffic_total - service.traffic_used_cached)
        traffic = f"{_gibibytes(remaining)} GB"
    parts = [traffic]
    if service.expires_at is not None:
        seconds = max(0, int((service.expires_at - now).total_seconds()))
        days = (seconds + 86399) // 86400 if seconds > 0 else 0
        parts.append(f"{days} روز" if language == "fa" else f"{days}d")
    elif service.plan_snapshot.get("starts_on_first_use"):
        parts.append("اولین اتصال" if language == "fa" else "First use")
    return " · ".join(parts)


def remnawave_info_line(service: Service, language: str = "fa") -> str:
    stats = format_stats_text(service, language)
    label = f"📊 {stats}"
    return (
        "vless://00000000-0000-0000-0000-000000000000@127.0.0.1:443"
        f"?encryption=none&security=none&type=tcp#{quote(label, safe='')}"
    )


def connectable_url(value: str) -> str:
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    if len(lines) <= 1:
        return value.strip()
    return next((line for line in lines if "@127.0.0.1:443" not in line), lines[-1])


async def connection_link(
    service: Service,
    cipher: SecretBox,
    mode: LinkDelivery,
    url: str | None,
    name: str | None,
    *,
    stats_mode: defaults.ConfigStatsMode = "off",
    language: str = "fa",
) -> str | None:
    if not url or mode == "subscription":
        return url
    try:
        identity = client_ref(service, cipher)
    except (CommerceError, SecretDecryptionError, TypeError, ValueError):
        return None
    config = await fetch_config(url, identity.client_id)
    if not config:
        return None
    label = name or ""
    if stats_mode in {"inline", "both"}:
        stats = format_stats_text(service, language)
        label = f"{label} · {stats}" if label else stats
    rendered = with_display_name(config, label) if label else config
    if stats_mode in {"separate", "both"}:
        return f"{remnawave_info_line(service, language)}\n{rendered}"
    return rendered


async def set_link_delivery(
    db: AsyncSession, service_id: int, mode: LinkDelivery | None, actor: audit.Actor
) -> Service:
    service = await db.get(Service, service_id, with_for_update=True)
    if service is None:
        raise NotFound("Service not found.")
    if service.link_delivery != mode:
        before = service.link_delivery
        service.link_delivery = mode
        await audit.log(
            db,
            actor=actor,
            action="service.link_delivery",
            entity="service",
            entity_id=service_id,
            before={"link_delivery": before},
            after={"link_delivery": mode},
        )
    return service


async def list_owned(
    session: AsyncSession,
    user_id: int,
    *,
    offset: int = 0,
    limit: int = 9,
) -> list[Service]:
    return list(
        await session.scalars(
            select(Service)
            .where(Service.user_id == user_id, Service.status != "deleted")
            .order_by(Service.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )


async def request_delete(
    session: AsyncSession, telegram_id: int, service_id: int, key: str
) -> None:
    user = await catalog.user_for(session, telegram_id)
    await request_delete_for_user(session, user.id, service_id, key)


async def request_delete_for_user(
    session: AsyncSession,
    user_id: int,
    service_id: int,
    key: str,
) -> bool:
    service = await orders.owned_service(
        session, user_id, service_id, lock=True, include_deleted=True
    )
    if (
        await session.scalar(
            select(ServiceEvent.id).where(
                ServiceEvent.service_id == service.id,
                ServiceEvent.idempotency_key == key,
            )
        )
        is not None
    ):
        return False
    if service.deletion_requested or service.status == "deleted":
        return False
    if (
        service.source == "external"
        or not service.client_ref_enc
        or await orders.pending_adjustment(session, service.id)
    ):
        raise CommerceError("This service cannot be deleted now.")
    service.deletion_requested = True
    await event(session, service.id, "deletion_requested", key)
    await queue.enqueue(session, DELETE, {"service_id": service.id}, dedupe_key=key)
    return True


async def event(
    session: AsyncSession,
    service_id: int,
    kind: str,
    key: str,
    *,
    order_id: int | None = None,
) -> None:
    session.add(
        ServiceEvent(service_id=service_id, order_id=order_id, kind=kind, idempotency_key=key)
    )


async def notice(
    session: AsyncSession,
    kind: Notice,
    *,
    chat_id: int,
    key: str,
    service_id: int = 0,
    order_id: int = 0,
    source_job_id: int = 0,
) -> None:
    await queue.enqueue(
        session,
        NOTIFY,
        {
            "kind": kind,
            "chat_id": chat_id,
            "service_id": service_id,
            "order_id": order_id,
            "source_job_id": source_job_id,
        },
        dedupe_key=f"notice:{kind}:{chat_id}:{key}",
    )
