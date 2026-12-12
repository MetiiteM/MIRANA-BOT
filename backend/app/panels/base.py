from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.core.errors import AppError


class PanelError(AppError):
    """An operator-safe panel error."""


class PanelConfigurationError(PanelError):
    pass


class PanelAuthenticationError(PanelError):
    pass


class PanelUnavailable(PanelError):
    pass


class PanelResponseError(PanelError):
    pass


class PanelRejected(PanelError):
    pass


class PanelWriteUncertain(PanelError):
    pass


class PanelConflict(PanelError):
    pass


class PanelLastClient(PanelConflict):
    pass


class PanelNotFound(PanelError):
    pass


class UnsupportedCapability(PanelError):
    pass


class Capability(StrEnum):
    CREATE = "create"
    RENEW = "renew"
    ADD_TRAFFIC = "add_traffic"
    RESET = "reset"
    DEVICE_LIMIT = "device_limit"
    SUB_URL = "sub_url"
    USAGE = "usage"
    DELETE = "delete"
    LOOKUP_SUBSCRIPTION = "lookup_subscription"


@dataclass(frozen=True, slots=True)
class PanelHealth:
    healthy: bool
    state: str
    core_version: str | None


@dataclass(frozen=True, slots=True)
class InboundInfo:
    id: str
    protocol: str
    enabled: bool
    client_count: int | None = None
    name: str | None = None
    port: int | None = None


@dataclass(frozen=True, slots=True)
class CreateClient:
    service_id: int
    inbound_id: str
    expires_at: datetime | None
    traffic_bytes: int | None
    device_limit: int | None = None
    enabled: bool = True
    flow: str = ""
    config_name: str | None = None


@dataclass(frozen=True, slots=True)
class ClientRef:
    inbound_id: str
    client_id: str = field(repr=False)
    email: str = field(repr=False)
    subscription_id: str = field(repr=False)


class Unchanged:
    """Distinguish an omitted patch field from an explicit unlimited value."""


UNCHANGED = Unchanged()


@dataclass(frozen=True, slots=True)
class ClientPatch:
    expires_at: datetime | None | Unchanged = UNCHANGED
    traffic_bytes: int | None | Unchanged = UNCHANGED
    device_limit: int | None | Unchanged = UNCHANGED
    enabled: bool | Unchanged = UNCHANGED


@dataclass(frozen=True, slots=True)
class ClientState:
    ref: ClientRef
    expires_at: datetime | None
    expires_after_first_use: timedelta | None
    traffic_bytes: int | None
    device_limit: int | None
    enabled: bool
    telegram_id: int | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Usage:
    upload_bytes: int
    download_bytes: int

    @property
    def used_bytes(self) -> int:
        return self.upload_bytes + self.download_bytes


@dataclass(frozen=True, slots=True)
class LocatedSubscription:
    client: ClientState
    usage: Usage
    url: str | None = field(repr=False)


class PanelDriver(Protocol):
    @property
    def capabilities(self) -> frozenset[Capability]: ...

    async def health(self) -> PanelHealth: ...
    async def list_inbounds(self) -> list[InboundInfo]: ...
    async def create_client(self, request: CreateClient) -> ClientRef: ...
    async def get_client(self, ref: ClientRef) -> ClientState: ...
    async def lookup_subscription(self, credential: UUID | str) -> LocatedSubscription | None: ...
    async def update_client(self, ref: ClientRef, patch: ClientPatch) -> None: ...
    async def renew(self, ref: ClientRef, add_days: int) -> None: ...
    async def add_traffic(self, ref: ClientRef, add_bytes: int) -> None: ...
    async def reset_traffic(self, ref: ClientRef) -> None: ...
    async def delete_client(self, ref: ClientRef) -> None: ...
    async def get_usage_bulk(self, refs: list[ClientRef]) -> dict[ClientRef, Usage]: ...
    def build_subscription_url(self, ref: ClientRef) -> str: ...
