import re
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue, ValidationError
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.core.money import parse_toman
from app.jobs import queue
from app.models import Location, Panel, PanelInbound, Plan, PlanLocation
from app.services import admin_content, audit, catalog, defaults, topic_reports
from app.services.settings import SettingsStore

type Input = Literal["number", "amounts", "channels", "chats", "plan", "choices"]
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩−", "01234567890123456789-")
_CHANNEL = re.compile(r"@[A-Za-z][A-Za-z0-9_]{4,31}|-[1-9][0-9]{0,14}")
_CHAT = re.compile(r"-[1-9][0-9]{0,15}")
_ALERT_CHAT = re.compile(r"-?[1-9][0-9]{0,15}")


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    title: str
    kind: Input = "choices"
    choices: tuple[JsonValue, ...] = ()
    bounds: tuple[int, int] | None = None


FIELDS: dict[str, Field] = {
    "lang": Field("default_language", "ta_default_language", choices=("fa", "en")),
    "unit": Field("currency_display", "ta_currency", choices=("toman", "rial")),
    "button": Field(
        "plan_button_style", "ta_plan_button_style", choices=("name", "details", "both")
    ),
    "link": Field("link_delivery", "ta_link_delivery", choices=("subscription", "config")),
    "window": Field(
        "payment_window_minutes", "ta_payment_window", "number", (15, 30, 45, 60), (1, 2**31 - 1)
    ),
    "topup": Field("wallet_topup_amounts_rial", "ta_cfg_topup", "amounts"),
    "review": Field(
        "receipt_review_mode", "ta_cfg_review", choices=("manual", "assisted", "auto_approve")
    ),
    "receipts": Field(
        "receipt_retention_days", "ta_cfg_receipts", "number", (3, 7, 14, 30), (1, 365)
    ),
    "join": Field("force_join_channels", "ta_cfg_join", "channels"),
    "trial": Field("trial_plan_id", "ta_cfg_trial", "plan"),
    "cool": Field("trial_cooldown_hours", "ta_cfg_cool", "number", (24, 168, 720), (1, 2**31 - 1)),
    "expiry": Field("expiry_warning_days", "ta_expiry_days", "number", (0, 1, 3, 7), (0, 365)),
    "usage": Field(
        "traffic_warning_percent", "ta_traffic_percent", "number", (70, 80, 90, 95), (1, 100)
    ),
    "alerts": Field("bot_alert_chat_ids", "ta_cfg_alerts", "chats"),
    "backups": Field(
        "backup_retention_days", "ta_cfg_backups", "number", (7, 14, 30, 90), (1, 365)
    ),
    "maint": Field("maintenance_mode", "ta_maintenance", choices=(True, False)),
}

GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "shop": ("ta_cfg_shop", ("lang", "unit", "button", "link")),
    "pay": ("ta_cfg_pay", ("topup", "window", "review", "receipts")),
    "access": ("ta_cfg_access", ("join", "trial", "cool")),
    "alerts": ("ta_cfg_notices", ("expiry", "usage", "alerts")),
    "reports": ("ta_cfg_reports", ("backups",)),
    "system": ("ta_cfg_system", ("maint",)),
}
PARENTS = {code: group for group, (_, codes) in GROUPS.items() for code in codes}
TOPICS: dict[str, defaults.TopicKind] = {
    "receipts": "receipts",
    "sales": "sales",
    "errors": "errors",
    "daily": "daily",
    "backups": "backups",
}
TRIAL_PAGE = 6


def parse(field: Field, raw: str) -> JsonValue:
    if len(raw) > 1500:
        raise InvalidOperation("The value is too long.")
    value = raw.strip()
    if field.kind == "amounts":
        parts = [part for part in re.split(r"[\s،;؛]+", value) if part]
        amounts = [parse_toman(part) for part in parts]
        if not 1 <= len(amounts) <= 10 or not all(0 < amount <= 2**63 - 1000 for amount in amounts):
            raise InvalidOperation("Enter one to ten positive amounts.")
        return list(dict.fromkeys(amounts))
    value = value.translate(_DIGITS)
    if field.kind == "number" and field.bounds is not None and re.fullmatch(r"[0-9]{1,10}", value):
        number = int(value)
        if field.bounds[0] <= number <= field.bounds[1]:
            return number
    pattern = (
        _CHANNEL if field.kind == "channels" else _ALERT_CHAT if field.kind == "chats" else None
    )
    if pattern is not None:
        parts = [part for part in re.split(r"[\s,،;؛]+", value) if part]
        if 1 <= len(parts) <= 10 and all(pattern.fullmatch(part) for part in parts):
            if field.kind == "channels":
                return [*dict.fromkeys(parts)]
            ids = [int(part) for part in parts]
            if all(abs(chat_id) <= 2**52 for chat_id in ids):
                return [*dict.fromkeys(ids)]
    raise InvalidOperation("Invalid settings input.")


def parse_topic(raw: str) -> defaults.TopicDestination:
    if len(raw) <= 120:
        parts = raw.translate(_DIGITS).strip().split()
        if len(parts) == 2 and _CHAT.fullmatch(parts[0]) and re.fullmatch(r"[0-9]{1,10}", parts[1]):
            try:
                return defaults.TopicDestination(chat_id=int(parts[0]), thread_id=int(parts[1]))
            except ValidationError:
                pass
    raise InvalidOperation("Enter a group ID and topic ID.")


def _trial_query() -> Select[Plan]:
    available_destination = (
        select(PlanLocation.plan_id)
        .join(Location, Location.id == PlanLocation.location_id)
        .join(Panel, Panel.id == Location.panel_id)
        .join(PanelInbound, catalog.destination_inbound())
        .where(PlanLocation.plan_id == Plan.id, catalog.destination_status() == "available")
        .exists()
    )
    return select(Plan).where(
        Plan.enabled.is_(True), Plan.is_test.is_(True), Plan.price == 0, available_destination
    )


async def trials(db: AsyncSession, offset: int) -> list[Plan]:
    return list(
        await db.scalars(
            _trial_query().order_by(Plan.sort, Plan.id).offset(offset).limit(TRIAL_PAGE + 1)
        )
    )


async def require_trial(db: AsyncSession, plan_id: int) -> Plan:
    plan = await db.scalar(_trial_query().where(Plan.id == plan_id))
    if plan is None:
        raise InvalidOperation("Select an active free trial plan.")
    return plan


async def save(db: AsyncSession, code: str, value: JsonValue, actor: audit.Actor) -> None:
    if code == "trial" and type(value) is int:
        await require_trial(db, value)
    await admin_content.set_setting(db, FIELDS[code].key, value, actor)


async def save_topic(
    db: AsyncSession,
    topic: defaults.TopicKind,
    value: defaults.TopicDestination | None,
    actor: audit.Actor,
) -> None:
    await lock_key(db, "settings", defaults.ADMIN_TOPICS.key)
    store = SettingsStore()
    routes = await store.get(db, defaults.ADMIN_TOPICS)
    await store.set(
        db, defaults.ADMIN_TOPICS, routes.model_copy(update={topic: value}), actor=actor
    )


async def test_topic(db: AsyncSession, topic: defaults.TopicKind, actor: audit.Actor) -> bool:
    slot = int((await queue.database_now(db)).timestamp()) // 60
    if not await topic_reports.enqueue(db, topic, "topic_test", f"test:{slot}"):
        return False
    await audit.log(db, actor=actor, action="topic.test", entity="telegram_topic", entity_id=topic)
    return True
