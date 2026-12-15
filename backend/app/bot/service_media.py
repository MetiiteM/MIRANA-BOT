import asyncio
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

import jdatetime  # type: ignore[import-untyped]
import qrcode  # type: ignore[import-untyped]
from aiogram.types import BufferedInputFile

from app.core.units import gibibytes as gibibytes

_TEHRAN = ZoneInfo("Asia/Tehran")
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def jalali_date(value: datetime) -> str:
    return str(jdatetime.date.fromgregorian(date=value.astimezone(_TEHRAN).date()).isoformat())


def jalali_time(value: datetime) -> str:
    return f"{jalali_date(value)} {value.astimezone(_TEHRAN):%H:%M}"


def compact_id(value: int) -> str:
    out = ""
    while value:
        value, digit = divmod(value, 36)
        out = _DIGITS[digit] + out
    return out or "0"


def _png(url: str) -> bytes:
    image = qrcode.make(url)
    with BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


async def qr_photo(url: str) -> BufferedInputFile:
    return BufferedInputFile(await asyncio.to_thread(_png, url), filename="subscription.png")


def usage_bar(used: int, total: int | None) -> str:
    if total is None or total <= 0:
        return "∞"
    pct = min(100, max(0, round(used * 100 / total)))
    filled = min(10, round(pct / 10))
    return f"{'▓' * filled}{'░' * (10 - filled)} {pct}%"


def service_indicator(
    status: str,
    used: int,
    total: int | None,
    expires_at: datetime | None,
    now: datetime,
) -> str:
    if (
        status in {"expired", "disabled", "failed", "deleted"}
        or (status == "active" and expires_at is not None and expires_at <= now)
        or (total is not None and total > 0 and used >= total)
    ):
        return "🔴"
    if (
        status in {"provisioning", "deleting"}
        or (expires_at is not None and (expires_at - now).total_seconds() <= 48 * 3600)
        or (total is not None and total > 0 and used * 100 >= total * 85)
    ):
        return "🟡"
    return "🟢"
