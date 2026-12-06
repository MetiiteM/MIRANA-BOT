import asyncio
import re
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import column, select, table
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import CommerceError
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Panel, Service
from app.panels.base import Capability, ClientState, LocatedSubscription, PanelConflict, PanelError
from app.services import audit, catalog, panels, storefronts, subscriptions


class InvalidSubscriptionCredential(CommerceError):
    pass


class SubscriptionNotLinkable(CommerceError):
    pass


class SubscriptionLookupUnavailable(CommerceError):
    pass


class LinkResult(NamedTuple):
    service_id: int
    created: bool


def _credential(value: str) -> UUID | str:
    value = value.strip()
    if re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
        return UUID(value)
    if len(value) <= 2048 and re.fullmatch(r"https?://[^\s]+", value, re.IGNORECASE):
        return value
    raise InvalidSubscriptionCredential("Enter a subscription URL or one UUID.")


async def _find(
    session: AsyncSession, credential: UUID | str, cipher: SecretBox
) -> tuple[int, LocatedSubscription]:
    candidates = list(await session.scalars(select(Panel).where(Panel.type == "xui")))
    found = []
    try:
        async with asyncio.timeout(15):
            for panel in candidates:
                async with panels.driver_for(panel, cipher) as driver:
                    if Capability.LOOKUP_SUBSCRIPTION in driver.capabilities:
                        match = await driver.lookup_subscription(credential)
                        if match is not None:
                            found.append((panel.id, match))
    except PanelConflict:
        raise SubscriptionNotLinkable("The subscription cannot be linked.") from None
    except (PanelError, TimeoutError):
        raise SubscriptionLookupUnavailable("The subscription lookup is unavailable.") from None
    if len(found) != 1:
        raise SubscriptionNotLinkable("The subscription cannot be linked.")
    return found[0]


def _has_proof(match: LocatedSubscription, credential: UUID | str, telegram_id: int) -> bool:
    if match.client.telegram_id is not None:
        return match.client.telegram_id == telegram_id
    if isinstance(credential, UUID):
        return credential.version == 4 and len(set(credential.hex)) >= 8
    token = match.client.ref.subscription_id
    return len(token) >= 16 and len(set(token)) >= 8


def external_status(client: ClientState, now: datetime) -> str:
    if client.expires_at is not None and client.expires_at <= now:
        return "expired"
    return "active" if client.enabled else "disabled"


async def link(
    session: AsyncSession, telegram_id: int, value: str, cipher: SecretBox
) -> LinkResult:
    credential = _credential(value)
    user = await catalog.user_for(session, telegram_id)
    panel_id, match = await _find(session, credential, cipher)
    client = match.client
    ref = client.ref
    if not _has_proof(match, credential, telegram_id):
        raise SubscriptionNotLinkable("The subscription cannot be linked.")
    # A connection UUID does not grant access to a separate subscription secret.
    url = (
        cipher.encrypt(SecretStr(match.url))
        if match.url and (isinstance(credential, str) or client.telegram_id == telegram_id)
        else None
    )
    remote_ref = subscriptions.remote_reference(ref)
    identity = (Service.panel_id == panel_id, Service.remote_ref == remote_ref)
    if not ref.email.casefold().startswith("mirana-"):
        await lock_key(session, "external-service-owner", remote_ref)
        for schema in await storefronts.other_schemas(session):
            linked = table("services", column("remote_ref"), schema=schema)
            if (
                await session.scalar(
                    select(linked.c.remote_ref).where(linked.c.remote_ref == remote_ref).limit(1)
                )
                is not None
            ):
                raise SubscriptionNotLinkable("The subscription cannot be linked.")
        now = await queue.database_now(session)
        service_id = await session.scalar(
            insert(Service)
            .values(
                user_id=user.id,
                panel_id=panel_id,
                remote_ref=remote_ref,
                source="external",
                plan_snapshot={"starts_on_first_use": client.expires_after_first_use is not None},
                status=external_status(client, now),
                expires_at=client.expires_at,
                traffic_total=client.traffic_bytes,
                traffic_used_cached=min(match.usage.used_bytes, 2**63 - 1),
                last_synced_at=now,
                client_ref_enc=subscriptions.encrypt_client_ref(ref, cipher),
                sub_url_token=url,
            )
            .on_conflict_do_nothing(index_elements=[Service.panel_id, Service.remote_ref])
            .returning(Service.id)
        )
        if service_id is not None:
            await audit.log(
                session,
                actor=audit.Actor("user", user.id),
                action="service.link_external",
                entity="service",
                entity_id=service_id,
                after={"panel_id": panel_id},
            )
            return LinkResult(service_id, True)
    existing = await session.scalar(select(Service).where(*identity).with_for_update())
    if existing is None or existing.user_id != user.id or existing.status == "deleted":
        raise SubscriptionNotLinkable("The subscription cannot be linked.")
    if existing.source == "external":
        if not existing.client_ref_enc or subscriptions.client_ref(existing, cipher) != ref:
            existing.client_ref_enc = subscriptions.encrypt_client_ref(ref, cipher)
            existing.sub_url_token = url
        elif url and existing.sub_url_token is None:
            existing.sub_url_token = url
        now = await queue.database_now(session)
        refresh_external(existing, client, now)
        existing.traffic_used_cached = min(match.usage.used_bytes, 2**63 - 1)
        existing.last_synced_at = now
    return LinkResult(existing.id, False)


def refresh_external(service: Service, client: ClientState, now: datetime) -> None:
    service.status = external_status(client, now)
    service.expires_at = client.expires_at
    service.traffic_total = client.traffic_bytes
    service.plan_snapshot = {"starts_on_first_use": client.expires_after_first_use is not None}
