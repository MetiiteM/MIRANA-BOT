import re
from typing import Literal

from app.core.errors import InvalidOperation

MAX_RIAL = 2**63 - 1
_TOMAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬", "01234567890123456789.,")


def require_amount(amount: int) -> None:
    if type(amount) is not int or not 0 <= amount <= MAX_RIAL:
        raise InvalidOperation("A money amount must be an integer within the supported Rial range.")


def parse_toman(value: str) -> int:
    cleaned = value.strip().translate(_TOMAN_DIGITS)
    match = re.fullmatch(r"([0-9]{1,19}|[0-9]{1,3}(?:,[0-9]{3}){1,6})(?:\.([0-9]))?", cleaned)
    if match is None:
        raise InvalidOperation("Enter a toman amount with at most one decimal digit.")
    whole, fraction = match.groups()
    amount = int(whole.replace(",", "")) * 10 + int(fraction or "0")
    require_amount(amount)
    return amount


def format_money(rials: int, currency: Literal["rial", "toman"], *, label: str = "") -> str:
    require_amount(abs(rials) if type(rials) is int else rials)
    sign = "-" if rials < 0 else ""
    if currency == "rial":
        amount = f"{abs(rials):,}"
    else:
        whole, fraction = divmod(abs(rials), 10)
        amount = f"{whole:,}.{fraction}" if fraction else f"{whole:,}"
    return f"{sign}{amount} {label}".rstrip()
