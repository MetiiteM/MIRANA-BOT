from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from app.payments.verification.rules import RiskPolicy
from app.services.operations_texts import TEXTS as OPERATIONS_TEXTS
from app.services.payment_texts import PAYMENT_TEXTS
from app.services.receipt_texts import RECEIPT_TEXTS
from app.services.settings import Definition
from app.services.telegram_admin_texts import TEXTS as TELEGRAM_ADMIN_TEXTS

PositiveInteger = Annotated[int, Field(gt=0, le=2**31 - 1)]
ReceiptReviewMode = Literal["manual", "assisted", "auto_approve"]
Language = Literal["fa", "en"]
Currency = Literal["rial", "toman"]
TopicKind = Literal["receipts", "sales", "errors", "daily"]


class TopicDestination(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    chat_id: Annotated[int, Field(ge=-(2**52), lt=0)]
    thread_id: PositiveInteger


class TopicRoutes(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    receipts: TopicDestination | None = None
    sales: TopicDestination | None = None
    errors: TopicDestination | None = None
    daily: TopicDestination | None = None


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
RECEIPT_RISK = Definition[RiskPolicy](
    "receipt_risk_policy",
    "object",
    RiskPolicy(),
    TypeAdapter(RiskPolicy),
)
MAINTENANCE_MODE = Definition[bool]("maintenance_mode", "boolean", False, TypeAdapter(bool))
AUTO_MAINTENANCE = Definition[bool]("automatic_maintenance", "boolean", False, TypeAdapter(bool))
RECEIPT_RETENTION_DAYS = Definition[int](
    "receipt_retention_days",
    "integer",
    7,
    TypeAdapter(Annotated[int, Field(ge=1, le=365)]),
)
BACKUP_RETENTION_DAYS = Definition[int](
    "backup_retention_days",
    "integer",
    14,
    TypeAdapter(Annotated[int, Field(ge=1, le=365)]),
)
DEFAULT_LANGUAGE = Definition[Language]("default_language", "string", "fa", TypeAdapter(Language))
CURRENCY_DISPLAY = Definition[Currency](
    "currency_display", "string", "toman", TypeAdapter(Currency)
)
FORCE_JOIN = Definition[list[str]]("force_join_channels", "string_list", [], TypeAdapter(list[str]))
BOT_FEATURE_FLAGS = Definition[list[str]](
    "bot_feature_flags", "string_list", [], TypeAdapter(list[str])
)
TOPUP_PRESETS = Definition[list[int]](
    "wallet_topup_amounts_rial",
    "integer_list",
    [500_000, 1_000_000, 2_000_000],
    TypeAdapter(list[Annotated[int, Field(gt=0, le=2**63 - 1000)]]),
)
TRIAL_PLAN_ID = Definition[int | None](
    "trial_plan_id", "integer", None, TypeAdapter(PositiveInteger | None)
)
TRIAL_COOLDOWN_HOURS = Definition[int](
    "trial_cooldown_hours", "integer", 720, TypeAdapter(PositiveInteger)
)
EXPIRY_WARNING_DAYS = Definition[int](
    "expiry_warning_days", "integer", 3, TypeAdapter(Annotated[int, Field(ge=0, le=365)])
)
TRAFFIC_WARNING_PERCENT = Definition[int](
    "traffic_warning_percent", "integer", 90, TypeAdapter(Annotated[int, Field(ge=1, le=100)])
)
ALERT_CHAT_IDS = Definition[list[int]](
    "bot_alert_chat_ids", "integer_list", [], TypeAdapter(list[int])
)
ADMIN_TOPICS = Definition[TopicRoutes](
    "telegram_admin_topics", "object", TopicRoutes(), TypeAdapter(TopicRoutes)
)


class ReferralProgram(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["off", "wallet", "days"] = "off"
    wallet_rial: Annotated[int, Field(ge=1, le=2**63 - 1)] = 100_000
    days: Annotated[int, Field(ge=1, le=365)] = 7
    minimum_rial: Annotated[int, Field(ge=1, le=2**63 - 1)] = 1
    max_rewards: Annotated[int, Field(ge=1, le=10000)] = 25


class JoinCampaign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Annotated[str, Field(pattern=r"^(?:@[A-Za-z][A-Za-z0-9_]{4,31}|-[1-9][0-9]{0,14})$")]
    starts_at: Annotated[
        AwareDatetime,
        BeforeValidator(
            lambda value: datetime.fromisoformat(value) if isinstance(value, str) else value
        ),
    ]
    ends_at: Annotated[
        AwareDatetime,
        BeforeValidator(
            lambda value: datetime.fromisoformat(value) if isinstance(value, str) else value
        ),
    ]

    @model_validator(mode="after")
    def dates_are_ordered(self) -> "JoinCampaign":
        if self.ends_at <= self.starts_at:
            raise ValueError("The end must be later than the start.")
        return self


REFERRAL_PROGRAM = Definition(
    "referral_program", "object", ReferralProgram(), TypeAdapter(ReferralProgram)
)
JOIN_CAMPAIGNS = Definition[list[JoinCampaign]](
    "join_campaigns", "array", [], TypeAdapter(Annotated[list[JoinCampaign], Field(max_length=10)])
)
WELCOME_DISCOUNT = Definition[str](
    "welcome_discount",
    "string",
    "",
    TypeAdapter(Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{0,40}$")]),
)

SETTINGS = (
    PAYMENT_WINDOW,
    UNIQUE_AMOUNT_MIN,
    UNIQUE_AMOUNT_MAX,
    REVIEW_MODE,
    RECEIPT_RISK,
    MAINTENANCE_MODE,
    RECEIPT_RETENTION_DAYS,
    BACKUP_RETENTION_DAYS,
    DEFAULT_LANGUAGE,
    CURRENCY_DISPLAY,
    FORCE_JOIN,
    BOT_FEATURE_FLAGS,
    TOPUP_PRESETS,
    TRIAL_PLAN_ID,
    TRIAL_COOLDOWN_HOURS,
    EXPIRY_WARNING_DAYS,
    TRAFFIC_WARNING_PERCENT,
    ALERT_CHAT_IDS,
    ADMIN_TOPICS,
    REFERRAL_PROGRAM,
    JOIN_CAMPAIGNS,
    WELCOME_DISCOUNT,
)

TEXTS = {
    **OPERATIONS_TEXTS,
    **PAYMENT_TEXTS,
    **RECEIPT_TEXTS,
    **TELEGRAM_ADMIN_TEXTS,
    "discount_enter": {"fa": "وارد کردن کد تخفیف", "en": "Enter discount code"},
    "discount_prompt": {
        "fa": "کد تخفیف را در یک پیام بفرستید.",
        "en": "Send the discount code as a message.",
    },
    "discount_invalid": {
        "fa": "این کد برای سفارش قابل استفاده نیست. کد دیگری وارد کنید یا برگردید.",
        "en": "This code is unavailable for this order. Try another code or go back.",
    },
    "discounted_quote": {
        "fa": "{{ quote }}\nتخفیف: {{ discount }}",
        "en": "{{ quote }}\nDiscount: {{ discount }}",
    },
    "referral_off": {
        "fa": "برنامهٔ معرفی دوستان در حال حاضر غیرفعال است.",
        "en": "The referral program is currently disabled.",
    },
    "referral_share": {
        "fa": "معرفی دوستان\nتعداد معرفی‌ها: {{ count }}\n\nاین لینک دعوت شماست:\n{{ link }}",
        "en": "Invite friends\nInvitations: {{ count }}\n\nYour referral link:\n{{ link }}",
    },
    "referral_claim": {"fa": "اعمال روزهای هدیهٔ معرفی", "en": "Apply referral days"},
    "referral_queued": {
        "fa": "افزودن روزهای هدیه به سرویس در صف قرار گرفت.",
        "en": "Adding the reward days to your service has been queued.",
    },
    "main_menu": {"fa": "منوی اصلی", "en": "Main menu"},
    "back": {"fa": "بازگشت", "en": "Back"},
    "unavailable": {"fa": "این گزینه در دسترس نیست.", "en": "This option is unavailable."},
    "blocked": {
        "fa": "دسترسی شما به ربات محدود شده است.",
        "en": "Your access to the bot is restricted.",
    },
    "rate_limited": {
        "fa": "کمی صبر کنید و دوباره تلاش کنید.",
        "en": "Please wait a moment and try again.",
    },
    "language_select": {"fa": "زبان را انتخاب کنید.", "en": "Choose your language."},
    "language_fa": {"fa": "فارسی", "en": "فارسی"},
    "language_en": {"fa": "English", "en": "English"},
    "language_saved": {"fa": "زبان ذخیره شد.", "en": "Language saved."},
    "profile": {
        "fa": "پروفایل من\nنام: {{ name }}\nشناسهٔ تلگرام: {{ telegram_id }}",
        "en": "My profile\nName: {{ name }}\nTelegram ID: {{ telegram_id }}",
    },
    "join_required": {
        "fa": "برای ادامه عضو کانال‌های معرفی‌شده شوید و دوباره بررسی کنید.",
        "en": "Join the required channels, then check again.",
    },
    "join_channel": {"fa": "عضویت در {{ channel }}", "en": "Join {{ channel }}"},
    "join_check": {"fa": "بررسی عضویت", "en": "Check membership"},
    "welcome": {
        "fa": "به میرانا خوش آمدید\n\nاشتراک بگیرید، وصل شوید یا سرویس‌تان را تمدید کنید.",
        "en": "Welcome to Mirana\n\nBuy a subscription, get connected or renew your service.",
    },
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
        "fa": "در «سرویس‌های من»، سرویس دلخواه را باز کنید. لینک اشتراک را در برنامهٔ اتصال "
        "وارد کنید یا کد QR را اسکن کنید. سپس فهرست اتصال‌ها را در برنامه به‌روزرسانی کنید.",
        "en": "Open your subscription under My services. Paste its link into your VPN app or "
        "scan the QR code, then refresh your connections.",
    },
    "connection_guide": {
        "fa": "در برنامهٔ اتصال، افزودن اشتراک را انتخاب کنید. لینک را وارد کنید یا کد QR را "
        "اسکن کنید و اشتراک را به‌روزرسانی کنید. لینک و کد QR را فقط برای خودتان نگه دارید.",
        "en": "Add a subscription in your VPN app. Paste the link or scan the QR code, then "
        "refresh the subscription. Keep your link and QR code private.",
    },
    "choose_plan": {
        "fa": "خرید اشتراک\n\nپلن دلخواهتان را انتخاب کنید.",
        "en": "Buy a subscription\n\nChoose your plan.",
    },
    "no_plans": {
        "fa": "در حال حاضر پلنی برای خرید موجود نیست.",
        "en": "There are no plans available right now.",
    },
    "plan_choice": {
        "fa": "{{ name }} · {{ days }} روز · {{ quota }} · {{ price }}",
        "en": "{{ name }} · {{ days }} days · {{ quota }} · {{ price }}",
    },
    "choose_location": {
        "fa": "{{ name }}\n{{ days }} روز · {{ quota }} · {{ price }}\n{{ description }}\n"
        "\nموقعیت سرور را انتخاب کنید.",
        "en": "{{ name }}\n{{ days }} days · {{ quota }} · {{ price }}\n{{ description }}\n"
        "\nChoose a server location.",
    },
    "order_quote": {
        "fa": "خلاصهٔ سفارش #{{ id }} · {{ operation }}\n\n{{ plan }} · {{ location }}\n"
        "{{ days }} روز · {{ quota }}\nمبلغ پرداخت: {{ price }}\n{{ status }}",
        "en": "Order summary #{{ id }} · {{ operation }}\n\n{{ plan }} · {{ location }}\n"
        "{{ days }} days · {{ quota }}\nTotal: {{ price }}\n{{ status }}",
    },
    "order_status_awaiting_payment": {"fa": "در انتظار پرداخت", "en": "Awaiting payment"},
    "order_status_paid": {"fa": "پرداخت تأیید شد", "en": "Payment confirmed"},
    "order_status_provisioning": {"fa": "در حال راه‌اندازی", "en": "Provisioning"},
    "order_status_completed": {"fa": "انجام شد", "en": "Completed"},
    "order_status_expired": {"fa": "منقضی", "en": "Expired"},
    "order_status_failed": {"fa": "انجام سفارش ناموفق بود", "en": "Provisioning failed"},
    "order_status_cancelled": {"fa": "لغو شده", "en": "Cancelled"},
    "order_status_created": {"fa": "ثبت شده", "en": "Created"},
    "operation_new": {"fa": "اشتراک جدید", "en": "New subscription"},
    "operation_renew": {"fa": "تمدید", "en": "Renew"},
    "operation_add_days": {"fa": "افزایش مدت", "en": "Add days"},
    "operation_add_traffic": {"fa": "افزایش حجم", "en": "Add traffic"},
    "quote_add_days": {
        "fa": "سفارش #{{ id }} · {{ operation }}\n{{ plan }} · {{ location }}\n"
        "مدت افزوده {{ days }} روز\nمبلغ {{ price }}\nوضعیت {{ status }}",
        "en": "Order #{{ id }} · {{ operation }}\n{{ plan }} · {{ location }}\n"
        "Adds {{ days }} days\nTotal {{ price }}\n{{ status }}",
    },
    "quote_add_traffic": {
        "fa": "سفارش #{{ id }} · {{ operation }}\n{{ plan }} · {{ location }}\n"
        "حجم افزوده {{ quota }}\nمبلغ {{ price }}\nوضعیت {{ status }}",
        "en": "Order #{{ id }} · {{ operation }}\n{{ plan }} · {{ location }}\n"
        "Adds {{ quota }}\nTotal {{ price }}\n{{ status }}",
    },
    "quantity_gib": {"fa": "{{ amount }} گیبی‌بایت", "en": "{{ amount }} GiB"},
    "unlimited": {"fa": "نامحدود", "en": "Unlimited"},
    "currency_rial": {"fa": "ریال", "en": "IRR"},
    "currency_toman": {"fa": "تومان", "en": "toman"},
    "services_list": {"fa": "سرویس‌های من", "en": "My services"},
    "services_empty": {
        "fa": "هنوز اشتراکی ندارید. بعد از خرید، لینک اتصال و تمدید از همین‌جا در دسترس است.",
        "en": "You have no subscriptions yet. After purchase, find your link and renew here.",
    },
    "service_name": {"fa": "#{{ id }} · {{ plan }}", "en": "#{{ id }} · {{ plan }}"},
    "subscription": {"fa": "اشتراک", "en": "Subscription"},
    "service_summary": {
        "fa": "#{{ id }} · {{ plan }}\n{{ status }} · {{ location }}\n\n"
        "حجم باقی‌مانده: {{ remaining }}\nانقضا: {{ expires }}\nمصرف: {{ used }} از {{ total }}",
        "en": "#{{ id }} · {{ plan }}\n{{ status }} · {{ location }}\n\n"
        "Data left: {{ remaining }}\nExpires: {{ expires }}\nUsage: {{ used }} of {{ total }}",
    },
    "service_status_active": {"fa": "فعال", "en": "Active"},
    "service_status_expired": {"fa": "منقضی", "en": "Expired"},
    "service_status_disabled": {"fa": "غیرفعال", "en": "Disabled"},
    "service_status_deleting": {"fa": "در صف حذف", "en": "Deletion queued"},
    "service_status_failed": {"fa": "آماده‌سازی ناموفق", "en": "Provisioning failed"},
    "service_status_provisioning": {"fa": "در حال آماده‌سازی", "en": "Provisioning"},
    "show_qr": {"fa": "کد اتصال QR", "en": "Connection QR"},
    "copy_subscription": {"fa": "کپی لینک اشتراک", "en": "Copy subscription link"},
    "show_subscription": {"fa": "نمایش لینک اشتراک", "en": "Show subscription link"},
    "subscription_link": {
        "fa": "این لینک را کپی کنید و در برنامهٔ اتصال وارد کنید.\n\n{{ url }}",
        "en": "Copy this link and paste it into your VPN app.\n\n{{ url }}",
    },
    "close_qr": {"fa": "بستن کد اتصال", "en": "Close QR code"},
    "delete_service": {"fa": "حذف سرویس", "en": "Delete service"},
    "confirm_delete": {
        "fa": "اشتراک #{{ id }} حذف شود؟ بعد از حذف، اتصال و لینک این سرویس از کار می‌افتد.",
        "en": "Delete subscription #{{ id }}? Its connection and link will stop working.",
    },
    "confirm": {"fa": "تأیید", "en": "Confirm"},
    "delete_queued": {
        "fa": "درخواست حذف اشتراک #{{ id }} ثبت شد.",
        "en": "Deletion requested for subscription #{{ id }}.",
    },
    "confirm_trial": {
        "fa": "اشتراک آزمایشی رایگان را فعال می‌کنید؟",
        "en": "Activate a free trial?",
    },
    "trial_cooldown": {
        "fa": "در این دوره قبلاً اشتراک آزمایشی گرفته‌اید.",
        "en": "You've already claimed a trial in this cooldown period.",
    },
    "next_page": {"fa": "صفحهٔ بعد", "en": "Next page"},
    "previous_page": {"fa": "صفحهٔ قبل", "en": "Previous page"},
    "notice_ready": {"fa": "اشتراک #{{ id }} آماده است.", "en": "Subscription #{{ id }} is ready."},
    "notice_adjusted": {
        "fa": "تغییرات اشتراک #{{ id }} اعمال شد.",
        "en": "Subscription #{{ id }} was updated.",
    },
    "notice_deleted": {
        "fa": "اشتراک #{{ id }} حذف شد.",
        "en": "Subscription #{{ id }} was deleted.",
    },
    "notice_expiry": {
        "fa": "اشتراک #{{ id }} در تاریخ {{ expires }} منقضی می‌شود.",
        "en": "Subscription #{{ id }} expires on {{ expires }}.",
    },
    "notice_traffic": {
        "fa": "مصرف اشتراک #{{ id }} به {{ used }} از {{ total }} رسیده است.",
        "en": "Subscription #{{ id }} has used {{ used }} of {{ total }}.",
    },
    "notice_failed": {
        "fa": "سفارش #{{ order }} تکمیل نشد. برای پیگیری با پشتیبانی تماس بگیرید.",
        "en": "Order #{{ order }} could not be completed. Please contact support.",
    },
    "notice_delete_failed": {
        "fa": "حذف اشتراک #{{ id }} تکمیل نشد. می‌توانید دوباره درخواست بدهید.",
        "en": "Deletion of subscription #{{ id }} failed. You can request it again.",
    },
    "notice_admin": {
        "fa": "عملیات پنل پس از تلاش مجدد متوقف شد. کار #{{ job }}، سفارش #{{ order }}. "
        "صف و گزارش رسیدگی را بررسی کنید.",
        "en": "A panel operation exhausted its retries. Job #{{ job }}, order #{{ order }}. "
        "Check the queue and audit log.",
    },
}

# Reserved menu keys refer to the action registry and text keys of the bot phase.
MENU = (
    ("buy", "action", "خرید اشتراک", "Buy subscription"),
    ("my_services", "action", "سرویس‌های من", "My services"),
    ("wallet", "action", "کیف پول", "Wallet"),
    ("trial", "action", "اشتراک آزمایشی", "Free trial"),
    ("support", "action", "پشتیبانی", "Support"),
    ("guide", "page", "راهنمای اتصال", "Connection guide"),
    ("profile", "action", "پروفایل من", "My profile"),
    ("rules", "page", "قوانین", "Rules"),
    ("language", "action", "زبان", "Language"),
    ("referral", "action", "معرفی دوستان", "Invite friends"),
)
MENU_PAIRED = frozenset({"trial", "guide", "rules", "referral"})

ROLE_GRANTS = {
    "operator": ("operator.scoped",),
    "manager": (
        "dashboard.read",
        "catalog.write",
        "orders.read",
        "users.read",
        "users.write",
        "services.read",
        "services.write",
        "payments.read",
        "payments.review",
        "menus.read",
        "menus.write",
        "panels.read",
        "jobs.read",
    ),
    "sales": ("dashboard.read", "orders.read", "users.read", "payments.read", "payments.review"),
    "support": ("users.read", "orders.read", "services.read", "support.write"),
    "viewer": ("dashboard.read", "catalog.read", "orders.read"),
}
OWNER_PERMISSIONS = frozenset(
    {
        "admins.write",
        "admins.read",
        "roles.write",
        "roles.read",
        "audit.read",
        "settings.write",
        "settings.read",
        "panels.write",
        "cards.write",
        "cards.read",
        "wallet.adjust",
        "payments.refund",
        "jobs.retry",
        "broadcasts.read",
        "broadcasts.write",
        "backups.read",
        "backups.write",
        "marketing.read",
        "marketing.write",
    }
    | {permission for permissions in ROLE_GRANTS.values() for permission in permissions}
)
