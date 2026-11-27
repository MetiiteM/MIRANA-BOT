import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Literal

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import CommerceError
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Service, ServiceEvent
from app.panels.base import ClientRef
from app.services import catalog, orders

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
