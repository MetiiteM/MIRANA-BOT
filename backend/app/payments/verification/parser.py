import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import jdatetime  # type: ignore[import-untyped]

from app.core.money import MAX_RIAL
from app.payments.verification.ocr import Line

_TEHRAN = ZoneInfo("Asia/Tehran")
_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩كي", "01234567890123456789کی")
_AMOUNT_LABEL = re.compile(r"\bamount\b|مبلغ|مقدار")
_MONEY_NUMBER = (
    r"(?<![\w.,٬٫−-])"
    r"(?P<whole>[0-9]{1,3}(?:[,٬ ][0-9]{3})+|[0-9]+)(?:[.٫](?P<fraction>[0-9]+))?"
)
_MONEY_UNIT = r"(?P<unit>ریال|تومان|irr|rials?|tomans?)(?!\w)"
_AMOUNTS = (
    re.compile(_MONEY_NUMBER + r"\s*" + _MONEY_UNIT),
    re.compile(_MONEY_UNIT + r"[\s:]*" + _MONEY_NUMBER + r"(?![\w.,٬٫])"),
)
_DEST = re.compile(r"destination|recipient|beneficiary|مقصد|به\s+کارت")
_SOURCE = re.compile(r"\bsource\b|sender|مبدا|مبدأ|از\s+کارت")
_CARD = re.compile(r"(?<![0-9])(?:[0-9]{4}(?:[ -]?[0-9]{4}){3}|[x*•]{2,}[ -]*[0-9]{4})(?![0-9])")
_LAST4 = re.compile(r"(?<![0-9])[0-9]{4}(?![0-9])")
_TRACK_LABEL = re.compile(r"tracking|trace|reference|پیگیری|رهگیری|شماره\s+مرجع")
_TRACK = re.compile(r"(?<![\w])\d{6,32}(?![\w])")
_DATE = re.compile(r"(?<!\d)(\d{4})[./-](\d{1,2})[./-](\d{1,2})(?!\d)")
_TIME = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?::(\d{2}))?(?!\d)")
_FAILED = re.compile(
    r"\b(?:failed|unsuccessful|declined|not\s+(?:successful|completed))\b|ناموفق|نا\s+موفق|رد\s+شد"
)
_SUCCESS = re.compile(r"\b(?:success|successful|completed)\b|موفق|انجام\s+شد")


@dataclass(frozen=True, slots=True)
class Reading[T]:
    value: T = field(repr=False)
    confidence: int


@dataclass(frozen=True, slots=True)
class Stamp:
    at: datetime
    precision_seconds: int


@dataclass(frozen=True, slots=True)
class ReceiptFields:
    amount: Reading[int] | None = None
    destination: Reading[str] | None = None
    timestamp: Reading[Stamp] | None = None
    successful: Reading[bool] | None = None
    tracking: Reading[str] | None = None
    source_last4: Reading[str] | None = None


def normalize(text: str) -> str:
    clean = "".join(char if unicodedata.category(char) != "Cf" else " " for char in text)
    return " ".join(unicodedata.normalize("NFKC", clean).translate(_TRANSLATION).casefold().split())


def _readings[T](lines: list[Line], pick: Callable[[str], Iterable[T]]) -> Reading[T] | None:
    matches = [(item, line.confidence) for line in lines for item in pick(line.text)]
    distinct = {value for value, _ in matches}
    if len(distinct) != 1:
        return None
    value = distinct.pop()
    return Reading(value, max(confidence for _, confidence in matches))


def _amounts(text: str) -> Iterable[int]:
    if not _AMOUNT_LABEL.search(text) or re.search(r"\bfee\b|کارمزد", text):
        return
    for found in (match for pattern in _AMOUNTS for match in pattern.finditer(text)):
        whole, fraction, unit = found.group("whole", "fraction", "unit")
        if (
            len(whole) > 25
            or fraction
            and (len(fraction) > 1 or unit in {"ریال", "irr", "rial", "rials"})
        ):
            continue
        value = int(re.sub(r"[,٬ ]", "", whole))
        if unit in {"تومان", "toman", "tomans"}:
            value = value * 10 + int(fraction or 0)
        if 0 < value <= MAX_RIAL:
            yield value


def _card(text: str, label: re.Pattern[str], other: re.Pattern[str]) -> Iterable[str]:
    if not label.search(text) or other.search(text):
        return
    matches = [re.sub(r"[^0-9]", "", m.group()) for m in _CARD.finditer(text)]
    yield from matches if matches else [m.group() for m in _LAST4.finditer(text)]


def _status(text: str) -> Iterable[bool]:
    if _FAILED.search(text):
        yield False
    elif _SUCCESS.search(text):
        yield True


def _tracking(text: str) -> Iterable[str]:
    if _TRACK_LABEL.search(text):
        yield from (match.group() for match in _TRACK.finditer(text))


def _dates(text: str) -> Iterable[date]:
    for match in _DATE.finditer(text):
        year, month, day = map(int, match.groups())
        try:
            if 1300 <= year < 1600:
                converted = jdatetime.date(year, month, day).togregorian()
                if isinstance(converted, date):
                    yield converted
            elif 1900 <= year < 2200:
                yield date(year, month, day)
        except (ValueError, OverflowError):
            continue


def _times(text: str) -> Iterable[tuple[time, int]]:
    for match in _TIME.finditer(text):
        hour, minute, second = match.groups()
        try:
            yield time(int(hour), int(minute), int(second or 0)), 1 if second else 60
        except ValueError:
            continue


def parse(lines: list[Line]) -> ReceiptFields:
    clean = [Line(normalize(line.text), line.confidence) for line in lines]
    day = _readings(clean, _dates)
    clock = _readings(clean, _times)
    timestamp = None
    if day is not None and clock is not None:
        time_of_day, precision = clock.value
        instant = datetime.combine(day.value, time_of_day, _TEHRAN).astimezone(UTC)
        timestamp = Reading(Stamp(instant, precision), min(day.confidence, clock.confidence))
    source = _readings(clean, lambda text: _card(text, _SOURCE, _DEST))
    return ReceiptFields(
        amount=_readings(clean, _amounts),
        destination=_readings(clean, lambda text: _card(text, _DEST, _SOURCE)),
        timestamp=timestamp,
        successful=_readings(clean, _status),
        tracking=_readings(clean, _tracking),
        source_last4=Reading(source.value[-4:], source.confidence) if source else None,
    )
