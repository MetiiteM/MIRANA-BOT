import unicodedata

from app.core.errors import InvalidOperation

CUSTOMER_LIMIT = 32
AFFIX_LIMIT = 16
FULL_LIMIT = CUSTOMER_LIMIT + 2 * AFFIX_LIMIT + 2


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


def full_name(prefix: str, name: str, suffix: str) -> str:
    return "-".join(part for part in (prefix, customer_name(name), suffix) if part)


def panel_label(name: str, unique: str) -> str:
    label = _normalize(name, FULL_LIMIT).replace(" ", "-")
    return f"{label}-{unique}"


def valid_panel_label(value: str) -> bool:
    return (
        1 <= len(value) <= 128
        and any(char.isalnum() for char in value)
        and all(_letter(char) or char in "._-\u200c" for char in value)
    )
