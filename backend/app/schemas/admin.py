from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr

from app.core.config import LinkDelivery
from app.core.money import MAX_RIAL
from app.services.bot_content import Visibility
from app.services.checkout import Rejection

Id = Annotated[int, Field(ge=1, le=MAX_RIAL)]
Money = Annotated[int, Field(ge=0, le=MAX_RIAL)]
PositiveMoney = Annotated[int, Field(ge=1, le=MAX_RIAL)]
SmallInt = Annotated[int, Field(ge=-(2**31), le=2**31 - 1)]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")]
Language = Literal["fa", "en"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OrderTimelineEvent(BaseModel):
    kind: Literal["order", "payment", "topup", "service", "job"]
    ref: int
    status: str
    at: datetime


class OrderTimeline(BaseModel):
    config_name: str | None
    service_id: int | None
    service_status: str | None
    job_id: int | None
    job_status: str | None
    job_attempts: int | None
    events: list[OrderTimelineEvent]


class Page[T](BaseModel):
    items: list[T]
    total: int
    offset: int
    limit: int


class UserOut(Record):
    id: int
    telegram_id: int
    name: str | None
    username: str | None
    lang: str
    status: str
    trust_level: int
    balance_cached: int
    admin_note: str | None
    receipt_strikes: int
    receipt_restricted_until: datetime | None
    referred_by: int | None
    created_at: datetime


class UserUpdate(Input):
    status: Literal["active", "blocked"] | None = None
    trust_level: Annotated[int, Field(ge=0, le=2**31 - 1)] | None = None
    admin_note: Annotated[str, Field(max_length=4000)] | None = None


class WalletOut(Record):
    id: int
    user_id: int
    delta: int
    balance_after: int
    reason: str
    ref_type: str | None
    ref_id: int | None
    created_at: datetime


class WalletAdjustment(Input):
    amount: Annotated[int, Field(ge=-MAX_RIAL, le=MAX_RIAL)]
    reason: Annotated[str, Field(min_length=1, max_length=300)]
    key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")]


class Reason(Input):
    reason: Annotated[str, Field(min_length=1, max_length=300)]


class OrderOut(Record):
    id: int
    user_id: int
    plan_id: int
    service_id: int | None
    kind: str
    amount: int
    final_amount: int
    discount: int
    status: str
    is_trial: bool
    expires_at: datetime | None
    created_at: datetime


class ServiceOut(Record):
    id: int
    user_id: int
    panel_id: int
    location_id: int | None
    status: str
    source: str
    config_name: str | None = None
    link_delivery: LinkDelivery | None = None
    deletion_requested: bool
    expires_at: datetime | None
    traffic_total: int | None
    traffic_used_cached: int
    last_synced_at: datetime | None
    created_at: datetime


class ServiceLinkDelivery(Input):
    link_delivery: LinkDelivery | None


class ServiceAssignIn(Input):
    user_id: int = Field(ge=1)
    credential: str = Field(min_length=4, max_length=2048)


class ServiceAssignOut(Record):
    service_id: int
    created: bool


class ServiceAdjustIn(Input):
    add_days: int | None = Field(default=None, ge=-3650, le=3650)
    add_traffic_gb: float | None = Field(default=None, ge=-10000, le=100000)
    enabled: bool | None = None
    reset_traffic: bool = False
    config_name: str | None = Field(default=None, max_length=128)


class PaymentOut(Record):
    id: int
    user_id: int
    order_id: int | None
    bank_card_id: int | None
    kind: str
    provider: str
    amount: int
    unique_amount: int | None
    status: str
    expires_at: datetime | None
    created_at: datetime
    captured_at: datetime | None
    decided_by: int | None
    decision_reason: str | None


class ReceiptOut(Record):
    id: int
    payment_id: int
    risk_flags: list[str]
    risk_score: int | None
    extracted_json: dict[str, JsonValue] | None
    expected_destination_last4: str | None = None
    verdict: str | None
    reviewed_by: int | None
    created_at: datetime


class Review(Input):
    action: Literal["approve", "reject"]
    reason: Rejection | None = None


class PlanValue(Input):
    name: Name
    description: Annotated[str, Field(max_length=4000)] | None = None
    duration_days: Annotated[int, Field(ge=1, le=36500)]
    traffic_bytes: PositiveMoney | None = None
    device_limit: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = None
    price: Money
    tags: Annotated[list[Annotated[str, Field(max_length=64)]], Field(max_length=36)] = Field(
        default_factory=list
    )
    sort: SmallInt = 0
    enabled: bool = True
    is_test: bool = False
    link_delivery: LinkDelivery | None = None
    visibility: Visibility = Field(default_factory=Visibility)
    location_ids: Annotated[list[Id], Field(max_length=100)] = Field(default_factory=list)


class CatalogDestination(Record):
    location_id: int
    location_name: str
    panel_name: str
    inbound_ref: str | None
    inbound_name: str | None
    port: int | None
    status: str


class PlanOut(Record):
    id: int
    name: str
    description: str | None
    duration_days: int
    traffic_bytes: int | None
    device_limit: int | None
    price: int
    tags: list[str]
    sort: int
    enabled: bool
    is_test: bool
    link_delivery: LinkDelivery | None = None
    visibility_json: dict[str, JsonValue]
    location_ids: list[int] = Field(default_factory=list)
    destinations: list[CatalogDestination] = Field(default_factory=list)


class LocationValue(Input):
    name: Name
    flag: Annotated[str, Field(max_length=32)] | None = None
    panel_id: Id
    panel_inbound_id: Id
    priority: SmallInt = 0
    enabled: bool = True


class LocationOut(Record):
    id: int
    name: str
    flag: str | None
    panel_id: int
    panel_inbound_id: int | None
    priority: int
    enabled: bool
    destination: CatalogDestination | None = None


class PanelValue(Input):
    name: Name
    base_url: Annotated[SecretStr, Field(min_length=1, max_length=2048)]
    username: Annotated[SecretStr, Field(max_length=256)] | None = None
    password: Annotated[SecretStr, Field(max_length=512)] | None = None
    session_cookie: Annotated[SecretStr, Field(max_length=4096)] | None = None
    totp_secret: Annotated[SecretStr, Field(max_length=128)] | None = None
    subscription_base_url: Annotated[SecretStr, Field(max_length=2048)] | None = None
    proxy_url: Annotated[SecretStr, Field(max_length=2048)] | None = None
    is_staging: bool = False


class PanelOut(Record):
    id: int
    name: str
    type: str
    status: str
    version: str | None
    is_staging: bool
    scanned_at: datetime | None
    capabilities_json: list[str]


class PanelSubscriptionValue(Input):
    subscription_base_url: Annotated[SecretStr, Field(min_length=1, max_length=2048)]


class PanelHealthOut(Record):
    healthy: bool
    state: str
    core_version: str | None


class InboundOut(Record):
    id: int
    panel_id: int
    inbound_ref: str
    label: str
    protocol_notes: str | None
    port: int | None
    enabled: bool


class CardValue(Input):
    label: Name
    holder: Name
    bank: Name
    number: Annotated[SecretStr, Field(min_length=16, max_length=32)]
    daily_limit: PositiveMoney | None = None
    priority: SmallInt = 0


class CardUpdate(Input):
    active: bool | None = None
    daily_limit: PositiveMoney | None = None
    priority: SmallInt | None = None


class CardOut(Record):
    number: str | None = None
    id: int
    label: str
    holder: str
    bank: str
    last4: str = ""
    daily_limit: int | None
    priority: int
    active: bool


class SettingValue(Input):
    value: JsonValue


class SettingOut(BaseModel):
    key: str
    value: JsonValue
    type: str


class TextValue(Input):
    value: Annotated[str, Field(min_length=1, max_length=4096)]


class TextOut(Record):
    key: str
    lang: str
    value: str


class MenuValue(Input):
    key: Key
    parent_id: Id | None
    type: Literal["submenu", "page", "url", "action", "webapp"]
    action_ref: Key | None = None
    text_key: Key | None = None
    url: Annotated[str, Field(max_length=2048)] | None = None
    labels: dict[Language, Name]
    sort: SmallInt = 0
    same_row: bool | None = None
    enabled: bool = True
    visibility: Visibility = Field(default_factory=Visibility)
    icon: Annotated[str, Field(max_length=32)] | None = None


class MenuReorder(Input):
    parent_id: Id
    child_ids: Annotated[list[Id], Field(max_length=200)]


class MenuOut(Record):
    id: int
    key: str
    parent_id: int | None
    type: str
    action_ref: str | None
    payload_json: dict[str, JsonValue]
    labels: dict[str, str] = Field(default_factory=dict)
    sort: int
    same_row: bool
    available: bool = True
    enabled: bool
    visibility_json: dict[str, JsonValue]
    icon: str | None


class AdminCreate(Input):
    username: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")]
    password: Annotated[SecretStr, Field(min_length=12, max_length=128)]
    role_id: Id
    telegram_id: Id | None = None


class AdminUpdate(Input):
    role_id: Id | None = None
    status: Literal["active", "disabled"] | None = None
    telegram_id: Id | None = None


class AdminOut(Record):
    id: int
    username: str
    role_id: int
    status: str
    telegram_id: int | None
    last_login: datetime | None
    created_at: datetime


class ProvisionedAdmin(AdminOut):
    totp_secret: str


class RoleValue(Input):
    key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")]
    label: Annotated[str, Field(min_length=1, max_length=64)]
    permissions: Annotated[list[Key], Field(max_length=120)]


class RoleOut(Record):
    id: int
    key: str
    label: str
    permissions: list[str] = Field(default_factory=list)


class JobOut(Record):
    id: int
    type: str
    status: str
    run_at: datetime
    attempts: int
    max_attempts: int
    last_error: str | None
    created_at: datetime


class AuditOut(Record):
    id: int
    actor_type: str
    actor_id: int | None
    action: str
    entity: str
    entity_id: str | None
    before: JsonValue
    after: JsonValue
    ip: str | None
    correlation_id: str | None
    at: datetime


class OverviewStatus(BaseModel):
    key: str
    label: str | None = None
    state: Literal["healthy", "degraded", "down", "unconfigured"]
    summary: str
    detail: str | None = None


class DashboardAlert(BaseModel):
    code: str
    severity: Literal["critical", "warning", "info"]
    title: str
    cause: str
    action: str
    route: str
    detail: str | None = None


class Dashboard(BaseModel):
    users: int
    active_services: int
    orders: int
    pending_reviews: int
    paid_order_rial: int
    dead_letter_jobs: int
    panels: dict[str, int]
    paid_today: int
    pending_provisioning: int
    queue_pending: int
    oldest_due_seconds: int | None
    open_tickets: int
    attention_needed: int
    manual_maintenance: bool
    automatic_maintenance: bool
    panel_health: dict[str, int]
    services_status: list[OverviewStatus]
    alerts: list[DashboardAlert]
    checked_at: datetime


class FeatureStub(BaseModel):
    implemented: Literal[False] = False
    items: list[dict[str, JsonValue]] = Field(default_factory=list)
