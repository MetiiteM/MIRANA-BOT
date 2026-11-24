import asyncio
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

import jdatetime  # type: ignore[import-untyped]
import qrcode  # type: ignore[import-untyped]
from aiogram.types import BufferedInputFile

_TEHRAN = ZoneInfo("Asia/Tehran")
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def jalali_date(value: datetime) -> str:
    return str(jdatetime.date.fromgregorian(date=value.astimezone(_TEHRAN).date()).isoformat())


def jalali_time(value: datetime) -> str:
    return f"{jalali_date(value)} {value.astimezone(_TEHRAN):%H:%M}"


def gibibytes(value: int) -> str:
    hundredths = value * 100 // (1024**3)
    return f"{hundredths // 100}.{hundredths % 100:02d}".rstrip("0").rstrip(".")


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
