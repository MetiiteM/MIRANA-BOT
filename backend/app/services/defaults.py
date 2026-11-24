from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from app.services.settings import Definition

PositiveInteger = Annotated[int, Field(gt=0, le=2**31 - 1)]
ReceiptReviewMode = Literal["manual", "assisted", "auto_approve"]
Language = Literal["fa", "en"]
Currency = Literal["rial", "toman"]

PAYMENT_WINDOW = Definition[int](
    "payment_window_minutes", "integer", 30, TypeAdapter(PositiveInteger)
)
UNIQUE_AMOUNT_MIN = Definition[int](
    "unique_amount_min_rials", "integer", 1, TypeAdapter(PositiveInteger)
)
UNIQUE_AMOUNT_MAX = Definition[int](
    "unique_amount_max_rials", "integer", 999, TypeAdapter(PositiveInteger)
)
REVIEW_MODE = Definition[ReceiptReviewMode](
    "receipt_review_mode", "string", "assisted", TypeAdapter(ReceiptReviewMode)
)
MAINTENANCE_MODE = Definition[bool]("maintenance_mode", "boolean", False, TypeAdapter(bool))
DEFAULT_LANGUAGE = Definition[Language]("default_language", "string", "fa", TypeAdapter(Language))
CURRENCY_DISPLAY = Definition[Currency](
    "currency_display", "string", "toman", TypeAdapter(Currency)
)
FORCE_JOIN = Definition[list[str]]("force_join_channels", "string_list", [], TypeAdapter(list[str]))

SETTINGS = (
    PAYMENT_WINDOW,
    UNIQUE_AMOUNT_MIN,
    UNIQUE_AMOUNT_MAX,
    REVIEW_MODE,
    MAINTENANCE_MODE,
    DEFAULT_LANGUAGE,
    CURRENCY_DISPLAY,
    FORCE_JOIN,
)

TEXTS = {
    "welcome": {"fa": "خوش آمدید.", "en": "Welcome."},
    "coming_soon": {"fa": "این بخش به‌زودی فعال می‌شود.", "en": "This feature is coming soon."},
    "maintenance": {"fa": "ربات موقتاً در حال تعمیر است.", "en": "The bot is under maintenance."},
    "support": {
        "fa": "اطلاعات پشتیبانی به‌زودی اضافه می‌شود.",
        "en": "Support information will be added soon.",
    },
    "rules": {
        "fa": "قوانین سرویس به‌زودی اضافه می‌شود.",
        "en": "The service rules will be added soon.",
    },
    "guide": {
        "fa": "راهنمای اتصال به‌زودی اضافه می‌شود.",
        "en": "The connection guide will be added soon.",
    },
}

# Reserved menu keys refer to the action registry and text keys of the bot phase.
MENU = (
    ("buy", "action", "خرید اشتراک", "Buy subscription"),
    ("my_services", "action", "سرویس‌های من", "My services"),
    ("wallet", "action", "کیف پول", "Wallet"),
    ("profile", "action", "پروفایل من", "My profile"),
    ("language", "action", "زبان", "Language"),
    ("support", "page", "پشتیبانی", "Support"),
    ("rules", "page", "قوانین", "Rules"),
    ("guide", "page", "راهنمای اتصال", "Connection guide"),
)

ROLE_GRANTS = {
    "manager": (
        "dashboard.read",
        "catalog.write",
        "orders.read",
        "users.read",
        "payments.review",
        "menus.write",
        "jobs.read",
    ),
    "sales": ("dashboard.read", "orders.read", "users.read", "payments.review"),
    "support": ("users.read", "orders.read", "support.write"),
    "viewer": ("dashboard.read", "catalog.read", "orders.read"),
}
OWNER_PERMISSIONS = frozenset(
    {
        "admins.write",
        "roles.write",
        "audit.read",
        "settings.write",
        "panels.write",
        "cards.write",
        "wallet.adjust",
        "payments.refund",
        "jobs.retry",
    }
    | {permission for permissions in ROLE_GRANTS.values() for permission in permissions}
)
