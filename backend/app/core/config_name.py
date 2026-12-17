import re
import secrets
import unicodedata
from typing import Literal

from app.core.errors import InvalidOperation

CUSTOMER_LIMIT = 32
AFFIX_LIMIT = 16
FULL_LIMIT = 128
RandomMode = Literal["off", "digits", "alpha"]
RandomPosition = Literal["suffix", "prefix"]
AffixMode = Literal["custom", "random_digits", "random_alpha", "invoice", "off"]
_DIGITS = "0123456789"
_ALPHA = "23456789abcdefghjkmnpqrstuvwxyz"


def _letter(char: str) -> bool:
    return unicodedata.category(char)[0] in {"L", "M", "N"}


def _normalize(value: str, limit: int, *, optional: bool = False) -> str:
    label = " ".join(word for word in unicodedata.normalize("NFC", value).split(" ") if word)
    if not label and optional:
        return ""
    if (
        not label
        or len(label) > limit
        or not any(char.isalnum() for char in label)
        or not all(_letter(char) or char in " ._-\u200c" for char in label)
    ):
        raise InvalidOperation("Invalid configuration name.")
    return label


def customer_name(value: str) -> str:
    return _normalize(value, CUSTOMER_LIMIT)


def affix(value: str) -> str:
    return _normalize(value, AFFIX_LIMIT, optional=True)


def random_tag(mode: RandomMode, length: int) -> str:
    if mode == "off" or length <= 0:
        return ""
    alphabet = _DIGITS if mode == "digits" else _ALPHA
    return "".join(secrets.choice(alphabet) for _ in range(length))


def full_name(
    prefix: str,
    name: str,
    suffix: str,
    *,
    random_value: str = "",
    random_position: RandomPosition = "suffix",
) -> str:
    base = customer_name(name)
    if prefix:
        if prefix.endswith(" -"):
            core = f"{prefix} {base}"
        else:
            core = f"{prefix}-{base}"
    else:
        core = base
    if suffix:
        core = f"{core}-{suffix}"
    if random_value:
        if random_position == "prefix":
            core = f"{random_value}-{core}"
        else:
            core = f"{core}-{random_value}"
    return core[:FULL_LIMIT]


def panel_label(name: str, unique: str = "") -> str:
    label = _normalize(name, FULL_LIMIT)
    if not unique:
        return label
    # Older panel writes used a flattened name and a service identifier.
    label = re.sub(r"-{2,}", "-", label.replace(" ", "-")).strip("-")
    return f"{label}-{unique}"


def valid_panel_label(value: str) -> bool:
    return (
        1 <= len(value) <= 128
        and any(char.isalnum() for char in value)
        and all(_letter(char) or char in " ._-\u200c" for char in value)
    )
