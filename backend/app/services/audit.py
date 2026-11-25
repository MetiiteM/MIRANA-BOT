import re
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.core.logging import correlation_id, redact_text
from app.models import AuditLog

_SENSITIVE = re.compile(
    r"password|passwd|secret|token|credential|authorization|cookie|private.?key|encryption.?key|"
    r"api.?key|card.?number|number_enc|receipt.?image|file.?path|database.?url|proxy.?url",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Actor:
    kind: Literal["admin", "user", "system"]
    id: int | None = None

    def __post_init__(self) -> None:
        if (self.kind == "system") != (self.id is None):
            raise InvalidOperation("An audit actor ID is required for a user or admin.")


SYSTEM = Actor("system")


def sanitize(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {
            redact_text(key): "[REDACTED]" if _SENSITIVE.search(key) else sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    if type(value) is int and 10**15 <= abs(value) < 10**16:
        return "[REDACTED]"
    return value


async def log(
    session: AsyncSession,
    *,
    actor: Actor,
    action: str,
    entity: str,
    entity_id: str | int | None = None,
    before: JsonValue = None,
    after: JsonValue = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> AuditLog:
    state = after.get("status") if isinstance(after, dict) else None
    if (
        action == "wallet.reconcile"
        or action in {"panel.health", "panel.reconcile", "maintenance.automatic"}
        or (action == "payment.transition" and state == "receipt_submitted")
        or (action == "order.transition" and state == "failed")
    ):
        await lock_key(session, "admin", "realtime-audit")
    entry = AuditLog(
        actor_type=actor.kind,
        actor_id=actor.id,
        action=redact_text(action),
        entity=redact_text(entity),
        entity_id=redact_text(str(entity_id)) if entity_id is not None else None,
        before=sanitize(before),
        after=sanitize(after),
        ip=ip,
        user_agent=redact_text(user_agent)[:512] if user_agent else None,
        correlation_id=correlation_id.get(),
    )
    session.add(entry)
    await session.flush()
    return entry
