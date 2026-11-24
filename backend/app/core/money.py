from typing import Literal

from app.core.errors import InvalidOperation

MAX_RIAL = 2**63 - 1


def require_amount(amount: int) -> None:
    if type(amount) is not int or not 0 <= amount <= MAX_RIAL:
        raise InvalidOperation("A money amount must be an integer within the supported Rial range.")


def format_money(rials: int, currency: Literal["rial", "toman"], *, label: str = "") -> str:
    require_amount(abs(rials) if type(rials) is int else rials)
    sign = "-" if rials < 0 else ""
    if currency == "rial":
        amount = f"{abs(rials):,}"
    else:
        whole, fraction = divmod(abs(rials), 10)
        amount = f"{whole:,}.{fraction}" if fraction else f"{whole:,}"
    return f"{sign}{amount} {label}".rstrip()
