from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.core.money import MAX_RIAL
from app.schemas.admin import AuditOut, Input, Record
from app.services.broadcast import Segment

RequestKey = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")]


class TicketOut(Record):
    id: int
    user_id: int
    status: str
    created_at: datetime
    updated_at: datetime


class TicketMessageOut(Record):
    id: int
    ticket_id: int
    admin_id: int | None
    body: str
    created_at: datetime


class TicketReply(Input):
    body: Annotated[str, Field(min_length=1, max_length=2000)]
    key: RequestKey


class TicketStatus(Input):
    status: Literal["open", "closed"]


class BroadcastInput(Input):
    body: Annotated[str, Field(min_length=1, max_length=3500)]
    segment: Segment
    filter_value: Annotated[int, Field(ge=1, le=MAX_RIAL)] | None = None
    run_at: datetime
    key: RequestKey


class BroadcastOut(Record):
    id: int
    body: str
    segment: Segment
    filter_value: int | None
    run_at: datetime
    status: str
    created_at: datetime
    counts: dict[str, int] = Field(default_factory=dict)


class DeliveryOut(Record):
    user_id: int
    status: str
    attempts: int
    failure: str | None
    attempted_at: datetime | None


class BackupRequest(Input):
    key: RequestKey


class ArchiveOut(BaseModel):
    name: str
    size: int
    created_at: datetime


class BackupList(BaseModel):
    enabled: bool
    secondary: bool
    archives: list[ArchiveOut]


class ProbeOut(Record):
    id: int
    name: str
    health_state: str
    health_at: datetime | None
    health_latency_ms: int | None
    health_failures: int


class OperationsOut(BaseModel):
    manual_maintenance: bool
    automatic_maintenance: bool
    queue_pending: int
    queue_running: int
    open_tickets: int
    active_broadcasts: int
    panels: list[ProbeOut]
    wallet_report: AuditOut | None
    recent_reports: list[AuditOut]
