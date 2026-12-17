from datetime import datetime
from ipaddress import ip_address
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from app.core.config import LinkDelivery
from app.core.config_name import AffixMode, RandomMode, RandomPosition, affix
from app.core.errors import InvalidOperation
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
PlanButtonStyle = Literal["name", "details", "both"]
ConfigStatsMode = Literal["off", "inline", "separate", "both"]
TopicKind = Literal["receipts", "sales", "errors", "daily", "backups"]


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
    backups: TopicDestination | None = None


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
PLAN_BUTTON_STYLE = Definition[PlanButtonStyle](
    "plan_button_style", "string", "name", TypeAdapter(PlanButtonStyle)
)
LINK_DELIVERY = Definition[LinkDelivery](
    "link_delivery", "string", "subscription", TypeAdapter(LinkDelivery)
)
PANEL_SUBSCRIPTION = Definition[bool]("panel_subscription", "boolean", False, TypeAdapter(bool))


def _config_affix(value: str) -> str:
    try:
        return affix(value)
    except InvalidOperation as error:
        raise ValueError(str(error)) from None


CONFIG_PREFIX_MODE = Definition(
    "config_name_prefix_mode", "string", "custom", TypeAdapter(AffixMode)
)
CONFIG_PREFIX = Definition(
    "config_name_prefix", "string", "", TypeAdapter(Annotated[str, AfterValidator(_config_affix)])
)
CONFIG_SUFFIX_MODE = Definition(
    "config_name_suffix_mode", "string", "custom", TypeAdapter(AffixMode)
)
CONFIG_SUFFIX = Definition(
    "config_name_suffix", "string", "", TypeAdapter(Annotated[str, AfterValidator(_config_affix)])
)
CONFIG_RANDOM_MODE = Definition("config_name_random_mode", "string", "off", TypeAdapter(RandomMode))
CONFIG_RANDOM_POSITION = Definition(
    "config_name_random_position", "string", "suffix", TypeAdapter(RandomPosition)
)
CONFIG_RANDOM_LENGTH = Definition(
    "config_name_random_length", "int", 4, TypeAdapter(Annotated[int, Field(ge=2, le=8)])
)
CONFIG_STATS_MODE = Definition("config_stats_mode", "string", "off", TypeAdapter(ConfigStatsMode))


class PlanFamily(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,15}$")]
    title: Annotated[str, Field(min_length=1, max_length=40)]
    description: Annotated[str, Field(max_length=180)]
    description_en: Annotated[str, Field(max_length=180)] = ""


def _unique_families(families: list[PlanFamily]) -> list[PlanFamily]:
    if any(family.key == "other" for family in families):
        raise ValueError("The other plan family key is reserved.")
    if len({family.key for family in families}) != len(families):
        raise ValueError("Plan family keys must be unique.")
    return families


PLAN_FAMILIES = Definition[list[PlanFamily]](
    "plan_families",
    "array",
    [],
    TypeAdapter(
        Annotated[list[PlanFamily], Field(max_length=12), AfterValidator(_unique_families)]
    ),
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


def _status_url(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return ""
    if len(cleaned) > 256 or any(ch.isspace() for ch in cleaned):
        raise ValueError("Use a valid status endpoint URL up to 256 characters.")
    parsed = urlsplit(cleaned)
    if parsed.username or parsed.password or not parsed.hostname:
        raise ValueError("Status endpoint URLs must include a host without credentials.")
    if parsed.scheme == "https":
        return cleaned
    if parsed.scheme == "http":
        host = parsed.hostname.lower()
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if loopback:
            return cleaned
    raise ValueError("Use HTTPS or a loopback HTTP URL for status monitoring.")


TUNNEL_STATUS_URL = Definition[str](
    "tunnel_status_url",
    "string",
    "",
    TypeAdapter(Annotated[str, AfterValidator(_status_url)]),
)
SUBSCRIPTION_STATUS_URL = Definition[str](
    "subscription_status_url",
    "string",
    "",
    TypeAdapter(Annotated[str, AfterValidator(_status_url)]),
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
    PLAN_BUTTON_STYLE,
    LINK_DELIVERY,
    PANEL_SUBSCRIPTION,
    CONFIG_PREFIX_MODE,
    CONFIG_PREFIX,
    CONFIG_SUFFIX_MODE,
    CONFIG_SUFFIX,
    CONFIG_RANDOM_MODE,
    CONFIG_RANDOM_POSITION,
    CONFIG_RANDOM_LENGTH,
    CONFIG_STATS_MODE,
    PLAN_FAMILIES,
    FORCE_JOIN,
    BOT_FEATURE_FLAGS,
    TOPUP_PRESETS,
    TRIAL_PLAN_ID,
    TRIAL_COOLDOWN_HOURS,
    EXPIRY_WARNING_DAYS,
    TRAFFIC_WARNING_PERCENT,
    ALERT_CHAT_IDS,
    ADMIN_TOPICS,
    TUNNEL_STATUS_URL,
    SUBSCRIPTION_STATUS_URL,
    REFERRAL_PROGRAM,
    JOIN_CAMPAIGNS,
    WELCOME_DISCOUNT,
)

TEXTS = {
    **OPERATIONS_TEXTS,
    **PAYMENT_TEXTS,
    **RECEIPT_TEXTS,
    **TELEGRAM_ADMIN_TEXTS,
    "config_name_prompt": {
        "fa": "نام کانفیگ\n\nچه اسمی روی کانفیگ بگذاریم؟ نام دلخواه را در همین چت بفرستید "
        "یا دکمهٔ «🎲 نام تصادفی» را بزنید.",
        "en": "Configuration name\n\nWhat would you like to call this config? "
        "Send a name here or tap 🎲 Random name.",
    },
    "config_name_random": {"fa": "🎲 نام تصادفی", "en": "🎲 Random name"},
    "config_name_taken": {
        "fa": "این نام قبلاً گرفته شده. یک نام دیگه بفرست یا «🎲 نام تصادفی» رو بزن.",
        "en": "This name is taken. Send another name or tap 🎲 Random name.",
    },
    "config_name_invalid": {
        "fa": "نام کانفیگ\n\nتا {{ limit }} نویسه. حرف، عدد، فاصله، نقطه، خط تیره و زیرخط مجازند.",
        "en": "Configuration name\n\nUse up to {{ limit }} characters. "
        "Letters, digits, spaces, dots, hyphens and underscores are allowed.",
    },
    "named_quote": {
        "fa": "{{ quote }}\n\nنام کانفیگ: {{ config_name }}",
        "en": "{{ quote }}\n\nConfig name: {{ config_name }}",
    },
    "config_name_display": {"fa": "نام کانفیگ: {{ name }}", "en": "Config name: {{ name }}"},
    "named_service": {
        "fa": "{{ summary }}\n\nنام کانفیگ: {{ name }}",
        "en": "{{ summary }}\n\nConfig name: {{ name }}",
    },
    "discount_enter": {"fa": "وارد کردن کد تخفیف", "en": "Enter discount code"},
    "edit_config_name": {"fa": "✏️ تغییر نام کانفیگ", "en": "✏️ Rename config"},
    "discount_prompt": {
        "fa": "🏷 کد تخفیف\n\nکد را همین‌جا بفرستید تا مبلغ سفارش به‌روز شود.",
        "en": "🏷 Discount code\n\nSend your code here to update the order total.",
    },
    "discount_invalid": {
        "fa": "🏷 تخفیف اعمال نشد\n\nکد را دوباره بررسی کنید یا با «بازگشت» به سفارش برگردید.",
        "en": "🏷 Discount could not be applied\n\n"
        "Check the code or tap Back to return to the order.",
    },
    "discounted_quote": {
        "fa": "{{ quote }}\n🏷 تخفیف اعمال‌شده: {{ discount }}",
        "en": "{{ quote }}\n🏷 Discount applied: {{ discount }}",
    },
    "referral_off": {
        "fa": "برنامهٔ معرفی دوستان در حال حاضر غیرفعال است.",
        "en": "The referral program is currently disabled.",
    },
    "referral_share": {
        "fa": "🎁 معرفی دوستان\n\nلینک زیر را برای دوستانتان بفرستید. "
        "بعد از خرید واجد شرایط، پاداش معرفی ثبت می‌شود.\n"
        "تعداد معرفی‌ها: {{ count }}\n\n{{ link }}",
        "en": "🎁 Invite friends\n\nShare this link with friends. "
        "You'll earn a reward after a qualifying purchase.\n"
        "Invitations: {{ count }}\n\n{{ link }}",
    },
    "referral_claim": {"fa": "اعمال روزهای هدیهٔ معرفی", "en": "Apply referral days"},
    "referral_queued": {
        "fa": "افزودن روزهای هدیه به سرویس در صف قرار گرفت.",
        "en": "Adding the reward days to your service has been queued.",
    },
    "main_menu": {
        "fa": "🏠 منوی اصلی میرانا\n\nبرای خرید، مدیریت سرویس یا پشتیبانی یکی از گزینه‌ها را بزنید.",
        "en": "🏠 Mirana main menu\n\nChoose a button to shop, manage a service, or get help.",
    },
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
    "language_select": {
        "fa": "🌐 زبان ربات\n\nزبان پیام‌ها و دکمه‌ها را انتخاب کنید.",
        "en": "🌐 Bot language\n\nChoose the language for messages and buttons.",
    },
    "language_fa": {"fa": "فارسی", "en": "فارسی"},
    "language_en": {"fa": "English", "en": "English"},
    "language_saved": {"fa": "زبان ذخیره شد.", "en": "Language saved."},
    "profile": {
        "fa": "👤 حساب من\n\nنام: {{ name }}\nشناسهٔ تلگرام: {{ telegram_id }}",
        "en": "👤 My account\n\nName: {{ name }}\nTelegram ID: {{ telegram_id }}",
    },
    "join_required": {
        "fa": "📣 عضویت در کانال\n\nبرای ادامه عضو کانال‌های زیر شوید و «بررسی عضویت» را بزنید.",
        "en": "📣 Channel membership\n\nJoin the channels below, then tap Check membership.",
    },
    "join_channel": {"fa": "عضویت در {{ channel }}", "en": "Join {{ channel }}"},
    "join_check": {"fa": "بررسی عضویت", "en": "Check membership"},
    "welcome": {
        "fa": "👋 به میرانا خوش آمدید\n\n"
        "برای شروع، «خرید اشتراک» را بزنید. "
        "اگر اشتراک دارید، لینک اتصال و تمدید در «سرویس‌های من» است.",
        "en": "👋 Welcome to Mirana\n\n"
        "Tap Buy subscription to get started. "
        "Find your connection link and renewal in My services.",
    },
    "coming_soon": {"fa": "این بخش به‌زودی فعال می‌شود.", "en": "This feature is coming soon."},
    "maintenance": {"fa": "ربات موقتاً در حال تعمیر است.", "en": "The bot is under maintenance."},
    "support": {
        "fa": "💬 پشتیبانی میرانا\n\nبرای ثبت یا پیگیری درخواست، /support را بزنید.",
        "en": "💬 Mirana support\n\nUse /support to open or follow up on a ticket.",
    },
    "rules": {
        "fa": "📋 نکات استفاده از سرویس\n\n"
        "۱. پیش از پرداخت، مدت، حجم و مبلغ پلن را بررسی کنید.\n"
        "۲. لینک اشتراک و کد QR را خصوصی نگه دارید.\n"
        "۳. اگر در اتصال یا پرداخت مشکلی داشتید، از پشتیبانی شمارهٔ سفارش یا سرویس را بفرستید.",
        "en": "📋 Using your subscription\n\n"
        "1. Check the duration, data allowance, and total before paying.\n"
        "2. Keep your subscription link and QR code private.\n"
        "3. For connection or payment help, send your order or service number to support.",
    },
    "guide": {
        "fa": "🧭 راهنمای اتصال\n\n"
        "۱. از «سرویس‌های من»، اشتراک خود را باز کنید.\n"
        "۲. «کپی لینک اشتراک» را بزنید یا «کد اتصال QR» را باز کنید.\n"
        "۳. در برنامهٔ اتصال، اشتراک را اضافه کنید و فهرست اتصال‌ها را تازه کنید.\n\n"
        "اگر وصل نشدید، شمارهٔ سرویس را از بخش پشتیبانی بفرستید.",
        "en": "🧭 Connection guide\n\n"
        "1. Open a subscription under My services.\n"
        "2. Copy its link or open the connection QR code.\n"
        "3. Add the subscription in your VPN app and refresh its connections.\n\n"
        "If you still can't connect, send your service number to support.",
    },
    "connection_guide": {
        "fa": "در برنامهٔ اتصال، لینک را وارد کنید یا کد QR را اسکن کنید. "
        "سپس فهرست اتصال‌ها را تازه کنید. لینک و کد را خصوصی نگه دارید.",
        "en": "Paste the link or scan the QR code in your VPN app. "
        "Then refresh the connections. Keep the link and code private.",
    },
    "guide_open": {"fa": "🧭 راهنمای اتصال", "en": "🧭 Connection guide"},
    "guide_download": {"fa": "دریافت برنامه", "en": "Download app"},
    "guide_instructions": {"fa": "راهنمای برنامه", "en": "App instructions"},
    "guide_app_details": {
        "fa": "سیستم‌عامل {{ platform }}\n\n{{ description }}",
        "en": "Platform {{ platform }}\n\n{{ description }}",
    },
    "guide_platform_android": {"fa": "اندروید", "en": "Android"},
    "guide_platform_ios": {"fa": "آیفون و آیپد", "en": "iPhone & iPad"},
    "guide_platform_windows": {"fa": "ویندوز", "en": "Windows"},
    "guide_platform_macos": {"fa": "مک", "en": "macOS"},
    "guide_platform_linux": {"fa": "لینوکس", "en": "Linux"},
    "guide_platform_other": {"fa": "سایر", "en": "Other"},
    "choose_plan": {
        "fa": "🛒 خرید اشتراک\n\nبرای دیدن جزئیات و انتخاب موقعیت، یک پلن را بزنید.",
        "en": "🛒 Buy a subscription\n\nChoose a plan to see its details and available locations.",
    },
    "no_plans": {
        "fa": "🛒 پلن‌های خرید\n\nفعلاً پلنی برای خرید در دسترس نیست. کمی بعد دوباره بررسی کنید.",
        "en": "🛒 Plans\n\nThere are no plans available right now. Please check again later.",
    },
    "choose_plan_families": {
        "fa": "🛒 خرید اشتراک\n\nیک دسته از اشتراک‌ها را انتخاب کنید.",
        "en": "🛒 Buy a subscription\n\nChoose a subscription family.",
    },
    "plan_family_details": {
        "fa": "{{ title }}\n\n{{ description }}\n\nاعتبار همهٔ گزینه‌ها: {{ days }} روز",
        "en": "{{ title }}\n\n{{ description }}\n\nAll options are valid for {{ days }} days.",
    },
    "plan_family_mixed": {
        "fa": "{{ title }}\n\n{{ description }}",
        "en": "{{ title }}\n\n{{ description }}",
    },
    "plan_family_other": {"fa": "سایر پلن‌ها", "en": "Other plans"},
    "plan_family_empty": {
        "fa": "{{ title }}\n\n{{ description }}\n\nفعلاً پلنی در این دسته برای خرید فعال نیست.",
        "en": "{{ title }}\n\n{{ description }}\n\nNo plans in this family are on sale yet.",
    },
    "plan_family_choice": {"fa": "{{ quota }} · {{ price }}", "en": "{{ quota }} · {{ price }}"},
    "plan_choice": {
        "fa": "{{ name }} · {{ days }} روز · {{ quota }} · {{ price }}",
        "en": "{{ name }} · {{ days }} days · {{ quota }} · {{ price }}",
    },
    "plan_choice_name": {
        "fa": "{{ name }} · {{ price }}",
        "en": "{{ name }} · {{ price }}",
    },
    "plan_choice_details": {
        "fa": "{{ quota }} · {{ days }} روز · {{ price }}",
        "en": "{{ quota }} · {{ days }} days · {{ price }}",
    },
    "choose_location": {
        "fa": "📍 انتخاب موقعیت سرور\n\nپلن: {{ name }}\n"
        "مدت و حجم: {{ days }} روز · {{ quota }}\nمبلغ: {{ price }}\n{{ description }}\n"
        "یکی از موقعیت‌های زیر را بزنید.",
        "en": "📍 Choose a server location\n\nPlan: {{ name }}\n"
        "Duration and data: {{ days }} days · {{ quota }}\nPrice: {{ price }}\n{{ description }}\n"
        "Choose a location below.",
    },
    "order_quote": {
        "fa": "🧾 خلاصهٔ سفارش {{ id }}\n\n{{ operation }} · {{ plan }} · {{ location }}\n"
        "مدت و حجم: {{ days }} روز · {{ quota }}\n\n"
        "💳 مبلغ پرداخت: {{ price }}\nوضعیت: {{ status }}",
        "en": "🧾 Order summary #{{ id }}\n\n{{ operation }} · {{ plan }} · {{ location }}\n"
        "Duration and data: {{ days }} days · {{ quota }}\n\n"
        "💳 Total: {{ price }}\nStatus: {{ status }}",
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
    "quick_renew_same": {
        "fa": "🔄 تمدید سریع همین اشتراک",
        "en": "🔄 Quick renew this plan",
    },
    "operation_add_days": {"fa": "افزایش مدت", "en": "Add days"},
    "operation_add_traffic": {"fa": "افزایش حجم", "en": "Add traffic"},
    "quote_add_days": {
        "fa": "🗓 {{ operation }} · سفارش {{ id }}\n\nپلن: {{ plan }} · {{ location }}\n"
        "مدت افزوده: {{ days }} روز\n\nمبلغ پرداخت: {{ price }}\nوضعیت: {{ status }}",
        "en": "🗓 {{ operation }} · Order #{{ id }}\n\nPlan: {{ plan }} · {{ location }}\n"
        "Additional time: {{ days }} days\n\nTotal: {{ price }}\nStatus: {{ status }}",
    },
    "quote_add_traffic": {
        "fa": "📊 {{ operation }} · سفارش {{ id }}\n\nپلن: {{ plan }} · {{ location }}\n"
        "حجم افزوده: {{ quota }}\n\nمبلغ پرداخت: {{ price }}\nوضعیت: {{ status }}",
        "en": "📊 {{ operation }} · Order #{{ id }}\n\nPlan: {{ plan }} · {{ location }}\n"
        "Additional data: {{ quota }}\n\nTotal: {{ price }}\nStatus: {{ status }}",
    },
    "quantity_gib": {"fa": "{{ amount }} گیگابایت", "en": "{{ amount }} GB"},
    "unlimited": {"fa": "نامحدود", "en": "Unlimited"},
    "currency_rial": {"fa": "ریال", "en": "IRR"},
    "currency_toman": {"fa": "تومان", "en": "toman"},
    "services_list": {
        "fa": "📦 سرویس‌های من\n\nبرای دیدن حجم، تاریخ انقضا یا لینک اتصال، یک سرویس را باز کنید.",
        "en": "📦 My services\n\nOpen a service to see its usage, expiry, or connection link.",
    },
    "services_empty": {
        "fa": "📦 سرویس‌های من\n\n"
        "هنوز اشتراکی ندارید. بعد از خرید، لینک اتصال و تمدید همین‌جا هستند.",
        "en": "📦 My services\n\n"
        "You have no subscriptions yet. After purchase, find your link and renew here.",
    },
    "service_name": {"fa": "#{{ id }} · {{ plan }}", "en": "#{{ id }} · {{ plan }}"},
    "service_link_button": {
        "fa": "🔗 افزودن اشتراک موجود",
        "en": "🔗 Add an existing subscription",
    },
    "service_link_prompt": {
        "fa": "🔗 افزودن اشتراک موجود\n\n"
        "لینک به‌روزرسانی اشتراک یا UUID را در یک پیام بفرستید. "
        "پس از ثبت، مصرف و تاریخ انقضا را در «سرویس‌های من» می‌بینید.",
        "en": "🔗 Add an existing subscription\n\n"
        "Send your subscription update link or UUID in one message. "
        "After linking it, find its usage and expiry in My services.",
    },
    "service_link_invalid": {
        "fa": "🔗 ورودی قابل خواندن نیست\n\nلینک کامل به‌روزرسانی یا یک UUID بفرستید.",
        "en": "🔗 Input not recognized\n\nSend the full update link or a single UUID.",
    },
    "service_link_not_found": {
        "fa": "🔗 اشتراک ثبت نشد\n\n"
        "با این ورودی اشتراک قابل ثبت پیدا نشد. لینک یا UUID را بررسی کنید و دوباره بفرستید.",
        "en": "🔗 Subscription not linked\n\n"
        "No subscription could be linked using this input. Check the link or UUID and try again.",
    },
    "service_link_unavailable": {
        "fa": "⏳ جست‌وجو موقتاً در دسترس نیست\n\nکمی بعد لینک یا UUID را دوباره بفرستید.",
        "en": "⏳ Lookup is temporarily unavailable\n\nSend the link or UUID again in a moment.",
    },
    "service_link_success": {
        "fa": "✅ اشتراک به «سرویس‌های من» اضافه شد\n\nشناسهٔ سرویس در میرانا: {{ id }}",
        "en": "✅ Subscription added to My services\n\nMirana service ID: {{ id }}",
    },
    "service_link_existing": {
        "fa": "📦 اشتراک در «سرویس‌های من» ثبت است\n\nشناسهٔ سرویس در میرانا: {{ id }}",
        "en": "📦 Subscription is in My services\n\nMirana service ID: {{ id }}",
    },
    "service_link_open": {"fa": "مشاهدهٔ اشتراک", "en": "View subscription"},
    "service_link_name": {"fa": "اشتراک افزوده‌شده", "en": "Linked subscription"},
    "service_link_first_use": {"fa": "از اولین اتصال محاسبه می‌شود", "en": "Starts on first use"},
    "subscription": {"fa": "اشتراک", "en": "Subscription"},
    "service_summary": {
        "fa": "📦 سرویس {{ id }} · {{ plan }}\n\n"
        "وضعیت: {{ status }}\nموقعیت: {{ location }}\n\n"
        "📊 حجم باقی‌مانده: {{ remaining }}\n"
        "مصرف: {{ used }} از {{ total }}\n"
        "{{ progress }}\n"
        "🗓 انقضا: {{ expires }}",
        "en": "📦 Service #{{ id }} · {{ plan }}\n\n"
        "Status: {{ status }}\nLocation: {{ location }}\n\n"
        "📊 Data left: {{ remaining }}\n"
        "Usage: {{ used }} of {{ total }}\n"
        "{{ progress }}\n"
        "🗓 Expires: {{ expires }}",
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
    "show_config": {"fa": "نمایش لینک کانفیگ", "en": "Show config link"},
    "copy_config": {"fa": "کپی لینک کانفیگ", "en": "Copy config link"},
    "config_link": {"fa": "لینک کانفیگ\n\n{{ url }}", "en": "Config link\n\n{{ url }}"},
    "config_unavailable": {
        "fa": "لینک کانفیگ فعلاً از پنل اتصال در دسترس نیست. کمی بعد دوباره امتحان کن.",
        "en": "The connection panel could not provide a config link. Try again later.",
    },
    "subscription_link": {
        "fa": "🔗 لینک اتصال\n\nلینک را در برنامهٔ اتصال وارد کنید و خصوصی نگه دارید.\n\n{{ url }}",
        "en": "🔗 Connection link\n\n"
        "Paste this link in your VPN app and keep it private.\n\n{{ url }}",
    },
    "close_qr": {"fa": "بستن کد اتصال", "en": "Close QR code"},
    "delete_service": {"fa": "حذف سرویس", "en": "Delete service"},
    "confirm_delete": {
        "fa": "⚠️ حذف سرویس {{ id }}\n\nبا تأیید، لینک و اتصال این سرویس از کار می‌افتند.",
        "en": "⚠️ Delete service #{{ id }}\n\n"
        "Confirming disables its connection and subscription link.",
    },
    "confirm": {"fa": "تأیید", "en": "Confirm"},
    "delete_queued": {
        "fa": "درخواست حذف اشتراک #{{ id }} ثبت شد.",
        "en": "Deletion requested for subscription #{{ id }}.",
    },
    "confirm_trial": {
        "fa": "🎟 اشتراک آزمایشی\n\nبرای امتحان اتصال، دریافت اشتراک رایگان را تأیید کنید.",
        "en": "🎟 Free trial\n\nConfirm to get a free subscription and try the connection.",
    },
    "trial_cooldown": {
        "fa": "در این دوره قبلاً اشتراک آزمایشی گرفته‌اید.",
        "en": "You've already claimed a trial in this cooldown period.",
    },
    "next_page": {"fa": "صفحهٔ بعد", "en": "Next page"},
    "previous_page": {"fa": "صفحهٔ قبل", "en": "Previous page"},
    "notice_ready": {
        "fa": "✅ اشتراک #{{ id }} فعال شد و آمادهٔ اتصال است!",
        "en": "✅ Subscription #{{ id }} is active and ready to connect!",
    },
    "delivery_first_welcome": {
        "fa": "🎉 به سرویس خودتان خوش آمدید — اولین اشتراک شما با موفقیت ساخته شد.",
        "en": "🎉 Welcome aboard — your first subscription is now active.",
    },
    "delivery_details": {
        "fa": "📦 پلن: {{ plan }} · {{ location }}\n📊 حجم: {{ quota }}\n🗓 اعتبار: {{ expires }}",
        "en": "📦 Plan: {{ plan }} · {{ location }}\n"
        "📊 Data: {{ quota }}\n🗓 Expires: {{ expires }}",
    },
    "open_service": {"fa": "📦 مشاهدهٔ سرویس", "en": "📦 View service"},
    "stats_info_label": {"fa": "اطلاعات اشتراک", "en": "Subscription info"},
    "subscription_stats": {"fa": "📊 باقی‌مانده: {{ stats }}", "en": "📊 Remaining: {{ stats }}"},
    "stats_remaining_days": {"fa": "{{ days }} روز", "en": "{{ days }}d"},
    "stats_unlimited": {"fa": "نامحدود", "en": "Unlimited"},
    "notice_adjusted": {
        "fa": "✅ سرویس {{ id }} به‌روز شد. جزئیات تازه را در «سرویس‌های من» ببینید.",
        "en": "✅ Service #{{ id }} was updated. Open My services for the latest details.",
    },
    "notice_deleted": {
        "fa": "🗑 اشتراک {{ name }} (#{{ id }}) حذف و از فهرست سرویس‌های شما خارج شد.",
        "en": "🗑 Subscription {{ name }} (#{{ id }}) was deleted and removed from My services.",
    },
    "notice_expiry": {
        "fa": "⏳ یادآوری تمدید اشتراک\n\n"
        "🏷 کانفیگ: {{ name }}\n"
        "📦 پلن: {{ plan }}\n"
        "🗓 پایان اعتبار: {{ expires }}\n\n"
        "برای تمدید بدون وقفه با یک لمس از دکمهٔ پایین استفاده کنید.",
        "en": "⏳ Renewal reminder\n\n"
        "🏷 Config: {{ name }}\n"
        "📦 Plan: {{ plan }}\n"
        "🗓 Expires: {{ expires }}\n\n"
        "Tap below for one-tap renewal with zero downtime.",
    },
    "notice_traffic": {
        "fa": "📊 هشدار مصرف حجم اشتراک\n\n"
        "🏷 کانفیگ: {{ name }}\n"
        "📦 پلن: {{ plan }}\n"
        "📈 مصرف‌شده: {{ used }} از {{ total }}\n\n"
        "برای جلوگیری از قطع اتصال، از دکمهٔ پایین همین اشتراک را تمدید کنید.",
        "en": "📊 Data usage reminder\n\n"
        "🏷 Config: {{ name }}\n"
        "📦 Plan: {{ plan }}\n"
        "📈 Used: {{ used }} of {{ total }}\n\n"
        "Renew now using the button below to avoid service interruption.",
    },
    "notice_failed": {
        "fa": "⚠️ سفارش {{ order }} تکمیل نشد\n\nبرای پیگیری، شمارهٔ سفارش را برای پشتیبانی بفرستید.",
        "en": "⚠️ Order #{{ order }} couldn't be completed\n\nSend the order number to support.",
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
MENU_ICONS = {
    "buy": "🛒",
    "my_services": "📦",
    "wallet": "💰",
    "trial": "🎟",
    "support": "💬",
    "guide": "🧭",
    "profile": "👤",
    "rules": "📋",
    "language": "🌐",
    "referral": "🎁",
}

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
