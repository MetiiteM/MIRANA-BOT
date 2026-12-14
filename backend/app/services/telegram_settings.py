import csv
import re
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import JsonValue, ValidationError
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_name import affix
from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.core.money import parse_toman
from app.jobs import queue
from app.models import Location, Panel, PanelInbound, Plan, PlanLocation
from app.payments.verification.rules import Signal, default_weight
from app.services import admin_content, admin_marketing, audit, catalog, defaults, topic_reports
from app.services.settings import SettingsStore

type Input = Literal[
    "number",
    "money",
    "amounts",
    "channels",
    "chats",
    "plan",
    "choices",
    "flags",
    "code",
    "affix",
    "families",
    "campaigns",
]
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩−", "01234567890123456789-")
_CHANNEL = re.compile(r"@[A-Za-z][A-Za-z0-9_]{4,31}|-[1-9][0-9]{0,14}")
_CHAT = re.compile(r"-[1-9][0-9]{0,15}")
_ALERT_CHAT = re.compile(r"-?[1-9][0-9]{0,15}")
_FLAG = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_TEHRAN = ZoneInfo("Asia/Tehran")


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    title: str
    kind: Input = "choices"
    choices: tuple[JsonValue, ...] = ()
    bounds: tuple[int, int] | None = None
    member: str | None = None


def _number(key: str, title: str, member: str, low: int, high: int) -> Field:
    return Field(key, title, "number", bounds=(low, high), member=member)


def _money(key: str, title: str, member: str, low: int = 0) -> Field:
    return Field(key, title, "money", bounds=(low, 2**63 - 1), member=member)


_RISK = defaults.RECEIPT_RISK.key
_REFERRAL = defaults.REFERRAL_PROGRAM.key
WEIGHTS = {f"rw{index}": signal for index, signal in enumerate(Signal)}


FIELDS: dict[str, Field] = {
    "lang": Field("default_language", "ta_default_language", choices=("fa", "en")),
    "unit": Field("currency_display", "ta_currency", choices=("toman", "rial")),
    "button": Field(
        "plan_button_style", "ta_plan_button_style", choices=("name", "details", "both")
    ),
    "link": Field("link_delivery", "ta_link_delivery", choices=("subscription", "config")),
    "prefix": Field(defaults.CONFIG_PREFIX.key, "ta_cfg_prefix", "affix"),
    "suffix": Field(defaults.CONFIG_SUFFIX.key, "ta_cfg_suffix", "affix"),
    "randmode": Field(
        defaults.CONFIG_RANDOM_MODE.key,
        "ta_cfg_randmode",
        choices=("off", "digits", "alpha"),
    ),
    "randpos": Field(
        defaults.CONFIG_RANDOM_POSITION.key,
        "ta_cfg_randpos",
        choices=("suffix", "prefix"),
    ),
    "randlen": Field(
        defaults.CONFIG_RANDOM_LENGTH.key,
        "ta_cfg_randlen",
        "number",
        (2, 3, 4, 6),
        (2, 8),
    ),
    "cfgstats": Field(
        defaults.CONFIG_STATS_MODE.key,
        "ta_cfg_stats",
        choices=("off", "inline", "separate", "both"),
    ),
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
    "tailmin": Field(
        defaults.UNIQUE_AMOUNT_MIN.key, "ta_cfg_tailmin", "number", bounds=(1, 2**31 - 1)
    ),
    "tailmax": Field(
        defaults.UNIQUE_AMOUNT_MAX.key, "ta_cfg_tailmax", "number", bounds=(1, 2**31 - 1)
    ),
    "flags": Field(defaults.BOT_FEATURE_FLAGS.key, "ta_cfg_flags", "flags"),
    "welcome": Field(defaults.WELCOME_DISCOUNT.key, "ta_cfg_welcome", "code"),
    "families": Field(defaults.PLAN_FAMILIES.key, "ta_cfg_families", "families"),
    "campaigns": Field(defaults.JOIN_CAMPAIGNS.key, "ta_cfg_campaigns", "campaigns"),
    "refkind": Field(_REFERRAL, "ta_cfg_refkind", choices=("off", "wallet", "days"), member="kind"),
    "refwallet": _money(_REFERRAL, "ta_cfg_refwallet", "wallet_rial", 1),
    "refdays": _number(_REFERRAL, "ta_cfg_refdays", "days", 1, 365),
    "refmin": _money(_REFERRAL, "ta_cfg_refmin", "minimum_rial", 1),
    "refcap": _number(_REFERRAL, "ta_cfg_refcap", "max_rewards", 1, 10000),
    "riskconf": _number(_RISK, "ta_cfg_riskconf", "min_confidence", 80, 100),
    "riskauto": _money(_RISK, "ta_cfg_riskauto", "auto_max_rial"),
    "riskscore": _number(_RISK, "ta_cfg_riskscore", "auto_score_limit", 0, 30),
    "riskhigh": _money(_RISK, "ta_cfg_riskhigh", "high_value_rial"),
    "riskage": _number(_RISK, "ta_cfg_riskage", "min_account_days", 1, 365),
    "riskmanual": _number(_RISK, "ta_cfg_riskmanual", "min_manual_approvals", 1, 1000),
    "risktrust": _number(_RISK, "ta_cfg_risktrust", "min_trust", 0, 1000),
    "riskimage": _number(_RISK, "ta_cfg_riskimage", "phash_distance", 0, 12),
    "riskstrike": _number(_RISK, "ta_cfg_riskstrike", "strike_limit", 1, 100),
    "riskhours": _number(_RISK, "ta_cfg_riskhours", "restriction_hours", 1, 720),
    **{
        code: _number(_RISK, f"receipt_flag_{signal}", signal.value, 0, 100)
        for code, signal in WEIGHTS.items()
    },
}

GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "shop": (
        "ta_cfg_shop",
        (
            "lang",
            "unit",
            "button",
            "link",
            "families",
            "prefix",
            "suffix",
            "randmode",
            "randpos",
            "randlen",
            "cfgstats",
        ),
    ),
    "pay": ("ta_cfg_pay", ("topup", "window", "review", "receipts", "tailmin", "tailmax")),
    "access": ("ta_cfg_access", ("join", "trial", "cool")),
    "alerts": ("ta_cfg_notices", ("expiry", "usage", "alerts")),
    "reports": ("ta_cfg_reports", ("backups",)),
    "system": ("ta_cfg_system", ("maint", "flags")),
    "market": ("ta_cfg_market", ("welcome", "campaigns")),
    "ref": ("ta_cfg_ref", ("refkind", "refwallet", "refdays", "refmin", "refcap")),
    "risk": (
        "ta_cfg_risk",
        (
            "riskconf",
            "riskauto",
            "riskscore",
            "riskhigh",
            "riskage",
            "riskmanual",
            "risktrust",
            "riskimage",
            "riskstrike",
            "riskhours",
        ),
    ),
    "weights": ("ta_cfg_weights", tuple(WEIGHTS)),
}
SUBGROUPS = {"pay": ("risk",), "market": ("ref",), "risk": ("weights",)}
UP = {child: parent for parent, children in SUBGROUPS.items() for child in children}
PARENTS = {code: group for group, (_, codes) in GROUPS.items() for code in codes}
EMPTY: dict[Input, JsonValue] = {
    "channels": [],
    "chats": [],
    "flags": [],
    "families": [],
    "campaigns": [],
    "code": "",
    "affix": "",
    "plan": None,
}
TOPICS: dict[str, defaults.TopicKind] = {
    "receipts": "receipts",
    "sales": "sales",
    "errors": "errors",
    "daily": "daily",
    "backups": "backups",
}
TRIAL_PAGE = 6


def parse(field: Field, raw: str) -> JsonValue:
    if len(raw) > 4000:
        raise InvalidOperation("The value is too long.")
    value = raw.strip()
    if field.kind == "affix":
        return affix(value)
    if field.kind == "money" and field.bounds is not None:
        money = parse_toman(value)
        if field.bounds[0] <= money <= field.bounds[1]:
            return money
    if field.kind == "code":
        if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", value):
            return value
    if field.kind == "families":
        return _parse_families(value)
    if field.kind == "campaigns":
        return _parse_campaigns(value)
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
    pattern = {"channels": _CHANNEL, "chats": _ALERT_CHAT, "flags": _FLAG}.get(field.kind)
    if pattern is not None:
        parts = [part for part in re.split(r"[\s,،;؛]+", value) if part]
        if (
            parts
            and (field.kind == "flags" or len(parts) <= 10)
            and all(pattern.fullmatch(part) for part in parts)
        ):
            if field.kind in {"channels", "flags"}:
                return [*dict.fromkeys(parts)]
            ids = [int(part) for part in parts]
            if all(abs(chat_id) <= 2**52 for chat_id in ids):
                return [*dict.fromkeys(ids)]
    raise InvalidOperation("Invalid settings input.")


def _parse_families(raw: str) -> JsonValue:
    records: list[JsonValue] = []
    try:
        rows = list(csv.reader(StringIO(raw), delimiter="|", skipinitialspace=True, strict=True))
    except csv.Error:
        raise InvalidOperation("Check the quotes around family text.") from None
    for row in rows:
        if not row:
            continue
        values = [part.strip() for part in row]
        if len(values) not in {3, 4}:
            raise InvalidOperation("Enter the family key, title and descriptions.")
        key, title, description, *english = values
        records.append(
            {
                "key": key,
                "title": title,
                "description": description,
                "description_en": english[0] if english else "",
            }
        )
    return defaults.PLAN_FAMILIES.encode(records)


def _parse_campaigns(raw: str) -> JsonValue:
    records: list[JsonValue] = []
    for line in raw.translate(_DIGITS).splitlines():
        values = [part.strip() for part in line.split("|")]
        if len(values) != 3:
            raise InvalidOperation("Enter the channel, start and end.")
        channel, start, end = values
        try:
            times = [datetime.fromisoformat(value) for value in (start, end)]
        except ValueError:
            raise InvalidOperation("Enter valid dates and times.") from None
        starts_at, ends_at = [
            stamp if stamp.tzinfo else stamp.replace(tzinfo=_TEHRAN) for stamp in times
        ]
        records.append(
            {"channel": channel, "starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat()}
        )
    return defaults.JOIN_CAMPAIGNS.encode(records)


def editable_rows(code: str, value: JsonValue) -> str:
    if code == "families":
        rows = defaults.PLAN_FAMILIES.validate(value)
        output = StringIO()
        writer = csv.writer(output, delimiter="|", lineterminator="\n")
        writer.writerows((row.key, row.title, row.description, row.description_en) for row in rows)
        return output.getvalue().rstrip("\n")
    campaigns = defaults.JOIN_CAMPAIGNS.validate(value)
    return "\n".join(
        f"{campaign.channel} | {campaign.starts_at.astimezone(_TEHRAN).isoformat(sep=' ')} | "
        f"{campaign.ends_at.astimezone(_TEHRAN).isoformat(sep=' ')}"
        for campaign in campaigns
    )


async def read(db: AsyncSession, code: str) -> JsonValue:
    field = FIELDS[code]
    value = await admin_content.get_setting(db, field.key)
    if field.member is None or not isinstance(value, dict):
        return value
    if code in WEIGHTS:
        weights = value.get("weights")
        fallback = default_weight(WEIGHTS[code])
        return weights.get(field.member, fallback) if isinstance(weights, dict) else fallback
    return value[field.member]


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
    if code == "welcome" and isinstance(value, str):
        value = await admin_marketing.validate_welcome_code(db, value)
    field = FIELDS[code]
    if field.member is not None:
        await lock_key(db, "settings", field.key)
        record = await admin_content.get_setting(db, field.key)
        if not isinstance(record, dict):
            raise InvalidOperation("The policy setting is unavailable.")
        if code in WEIGHTS:
            weights = record.get("weights")
            if not isinstance(weights, dict):
                raise InvalidOperation("The weight policy is unavailable.")
            weights[field.member] = value
        else:
            record[field.member] = value
        value = record
    await admin_content.set_setting(db, field.key, value, actor)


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
