import asyncio
from collections.abc import Mapping
from datetime import datetime
from html import escape
from typing import cast, get_args

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.types import FSInputFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.service_media import jalali_date
from app.core.config import Settings
from app.core.errors import InvalidOperation
from app.core.money import format_money
from app.jobs.schedules import SCHEDULED_FOR
from app.models import Job
from app.services import backups, defaults, topic_reports
from app.services.bot_content import render_text
from app.services.settings import SettingsStore

TELEGRAM_FILE_LIMIT = 50_000_000


def _message_thread(target: defaults.TopicDestination) -> int | None:
    return None if target.thread_id == 1 else target.thread_id


async def _target(
    db: AsyncSession, job: Job, topic: defaults.TopicKind
) -> defaults.TopicDestination | None:
    routes = await SettingsStore().get(db, defaults.ADMIN_TOPICS)
    target: defaults.TopicDestination | None = getattr(routes, topic)
    if (
        target is None
        or target.chat_id != job.payload.get("chat_id")
        or target.thread_id != job.payload.get("thread_id")
    ):
        return None
    return target


_OPTIONAL_FIELDS = {
    "customer": "—",
    "subject": "—",
    "plan": "—",
    "specs": "—",
    "config": "—",
    "card": "—",
    "amount_alt": "—",
}


async def _send(
    bot: Bot,
    db: AsyncSession,
    target: defaults.TopicDestination,
    template: str,
    values: Mapping[str, int | str],
    *,
    date_label: str = "",
) -> None:
    store = SettingsStore()
    language = await store.get(db, defaults.DEFAULT_LANGUAGE)
    currency = await store.get(db, defaults.CURRENCY_DISPLAY)
    unit = await render_text(db, f"currency_{currency}", language, html=False)
    other_currency: defaults.Currency = "rial" if currency == "toman" else "toman"
    other_unit = await render_text(db, f"currency_{other_currency}", language, html=False)
    fields: dict[str, str | int] = {"date": date_label, **_OPTIONAL_FIELDS}
    for key, value in values.items():
        if key.endswith("_rial") and type(value) is int:
            fields[key] = format_money(value, currency, label=unit)
            if key == "amount_rial" and "amount_alt" not in values:
                fields["amount_alt"] = format_money(value, other_currency, label=other_unit)
        else:
            fields[key] = value
    escaped = {key: escape(str(value)) for key, value in fields.items()}
    text = await render_text(db, template, language, escaped, html=False)
    await bot.send_message(
        target.chat_id,
        text,
        message_thread_id=_message_thread(target),
        parse_mode=ParseMode.HTML,
    )


async def send_report(bot: Bot, db: AsyncSession, job: Job) -> None:
    topic, template, values = (job.payload.get(key) for key in ("topic", "template", "values"))
    if topic not in get_args(defaults.TopicKind) or not isinstance(topic, str):
        raise InvalidOperation("Invalid topic report kind.")
    if not isinstance(template, str) or not isinstance(values, dict):
        raise InvalidOperation("Invalid topic report content.")
    target = await _target(db, job, cast(defaults.TopicKind, topic))
    if target is None:
        return
    clean: dict[str, int | str] = {}
    for key, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise InvalidOperation("Invalid topic report value.")
        clean[key] = value
    await _send(bot, db, target, template, clean)


async def send_backup(bot: Bot, settings: Settings, db: AsyncSession, job: Job) -> None:
    target = await _target(db, job, "backups")
    if target is None:
        return
    values = job.payload.get("values")
    backup_id = values.get("backup") if isinstance(values, dict) else None
    if isinstance(backup_id, bool) or not isinstance(backup_id, int) or backup_id <= 0:
        raise InvalidOperation("Invalid backup delivery reference.")
    source = await db.get(Job, backup_id)
    if source is None or source.type != backups.BACKUP or source.status != "completed":
        raise InvalidOperation("The backup job is unavailable.")
    archive = backups.archive_for_job(settings, source)
    try:
        size = await asyncio.to_thread(backups.encrypted_archive_size, archive)
    except FileNotFoundError:
        await _send(bot, db, target, "topic_backup_expired", {"backup": backup_id})
        return
    if size > TELEGRAM_FILE_LIMIT:
        await _send(bot, db, target, "topic_backup_large", {"backup": backup_id})
        return
    language = await SettingsStore().get(db, defaults.DEFAULT_LANGUAGE)
    caption = await render_text(
        db, "topic_backup_ready", language, {"backup": backup_id}, html=False
    )
    await bot.send_document(
        target.chat_id,
        FSInputFile(archive),
        caption=caption,
        message_thread_id=_message_thread(target),
        request_timeout=150,
        parse_mode=None,
    )


async def send_daily(bot: Bot, db: AsyncSession, job: Job) -> None:
    target = (await SettingsStore().get(db, defaults.ADMIN_TOPICS)).daily
    if target is None:
        return
    slot = job.payload.get(SCHEDULED_FOR)
    if not isinstance(slot, str):
        raise InvalidOperation("Missing daily report cutoff.")
    boundary = datetime.fromisoformat(slot)
    if boundary.tzinfo is None:
        raise InvalidOperation("Invalid daily report cutoff.")
    start, end = topic_reports.preceding_day(boundary)
    totals = await topic_reports.totals(db, start, end)
    await _send(bot, db, target, "topic_daily", totals, date_label=jalali_date(start))
