from datetime import datetime
from typing import get_args

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.service_media import jalali_date
from app.core.errors import InvalidOperation
from app.core.money import format_money
from app.jobs.schedules import SCHEDULED_FOR
from app.models import Job
from app.services import defaults, topic_reports
from app.services.bot_content import render_text
from app.services.settings import SettingsStore


async def _send(
    bot: Bot,
    db: AsyncSession,
    target: defaults.TopicDestination,
    template: str,
    values: dict[str, int],
    *,
    date_label: str = "",
) -> None:
    store = SettingsStore()
    language = await store.get(db, defaults.DEFAULT_LANGUAGE)
    currency = await store.get(db, defaults.CURRENCY_DISPLAY)
    unit = await render_text(db, f"currency_{currency}", language, html=False)
    fields: dict[str, str | int] = {"date": date_label}
    for key, value in values.items():
        fields[key] = format_money(value, currency, label=unit) if key.endswith("_rial") else value
    text = await render_text(db, template, language, fields, html=False)
    await bot.send_message(
        target.chat_id, text, message_thread_id=target.thread_id, parse_mode=None
    )


async def send_report(bot: Bot, db: AsyncSession, job: Job) -> None:
    topic, template, values = (job.payload.get(key) for key in ("topic", "template", "values"))
    if topic not in get_args(defaults.TopicKind) or not isinstance(topic, str):
        raise InvalidOperation("Invalid topic report kind.")
    if not isinstance(template, str) or not isinstance(values, dict):
        raise InvalidOperation("Invalid topic report content.")
    routes = await SettingsStore().get(db, defaults.ADMIN_TOPICS)
    target: defaults.TopicDestination | None = getattr(routes, topic)
    if (
        target is None
        or target.chat_id != job.payload.get("chat_id")
        or target.thread_id != job.payload.get("thread_id")
    ):
        return
    numbers: dict[str, int] = {}
    for key, value in values.items():
        if type(value) is not int:
            raise InvalidOperation("Invalid topic report value.")
        numbers[key] = value
    await _send(bot, db, target, template, numbers)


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
