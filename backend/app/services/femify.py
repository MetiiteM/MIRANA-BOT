from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.models import BotText, Plan
from app.schemas.admin import PlanValue
from app.services import admin_catalog, admin_content, audit, catalog, defaults
from app.services.settings import SettingsStore

FAMILIES = (
    (
        defaults.PlanFamily(
            key="softie",
            title="🎀 Softie",
            description="اقتصادی، سبک و دوست‌داشتنی.",
            description_en="A little data for light use.",
        ),
        7,
        (1, 2, 5, 10),
    ),
    (
        defaults.PlanFamily(
            key="cutie-plus",
            title="🐾 Cutie Plus",
            description="همراه کیوت شما برای استفاده روزمره.",
            description_en="Your cute companion for everyday use.",
        ),
        30,
        (5, 10, 25, 50),
    ),
    (
        defaults.PlanFamily(
            key="princess",
            title="👑 Princess",
            description="برای کیوت‌هایی که همیشه بیشتر می‌خوان.",
            description_en="For cuties who always want a little more.",
        ),
        45,
        (50, 100, 150, 200),
    ),
)
TEXTS = {
    "welcome": {
        "fa": "🎀 به دنیای فمیفای خوش اومدی!\n\nهر کیوتی، اینترنت مخصوص خودشو می‌خواد! :3\n"
        "برای دیدن پلن‌ها «خرید اشتراک» رو بزن. لینک اتصال و تمدید هم توی «سرویس‌های من» هست.",
        "en": "🎀 Welcome to Femify!\n\nTap Buy subscription to see the plans. Find your link "
        "and renewal in My services.",
    },
    "main_menu": {
        "fa": "🎀 منوی فمیفای\n\nخرید اشتراک، سرویس‌های من و پشتیبانی از همین‌جا در دسترسن.",
        "en": "🎀 Femify menu\n\nShop, manage your services, or get help.",
    },
    "choose_plan_families": {
        "fa": "🎀 خانوادهٔ سرویس‌های فمیفای\n\nهر کیوتی، اینترنت مخصوص خودشو می‌خواد! :3\n"
        "یه دسته رو بزن تا پلن‌ها و قیمت‌هاش رو ببینی.",
        "en": "🎀 Femify subscriptions\n\nPick a family to see its plans and prices.",
    },
    "notice_ready": {
        "fa": "💗 اشتراک فمیفای شمارهٔ {{ id }} آمادهٔ اتصاله!",
        "en": "💗 Your Femify subscription #{{ id }} is ready to connect!",
    },
    "support_home": {
        "fa": "💬 پشتیبانی فمیفای\n\nبرای کمک در خرید، پرداخت یا اتصال، «تیکت جدید» رو بزن. "
        "درخواست‌ها و جواب‌ها رو همین‌جا می‌بینی.",
        "en": "💬 Femify support\n\n"
        "Open a new ticket for help with your purchase, payment, or connection.",
    },
}


async def prepare(db: AsyncSession) -> int:
    await lock_key(db, "storefront", "femify")
    store = SettingsStore()
    current = await store.get(db, defaults.PLAN_FAMILIES)
    if not current:
        await store.set(
            db, defaults.PLAN_FAMILIES, [family for family, _, _ in FAMILIES], actor=audit.SYSTEM
        )
    elif not {family.key for family, _, _ in FAMILIES} <= {family.key for family in current}:
        raise InvalidOperation("The database has a different plan-family configuration.")

    for key, translations in TEXTS.items():
        for language, value in translations.items():
            text = await db.get(BotText, (key, language))
            if text is None or (
                text.updated_by is None and text.value == defaults.TEXTS[key][language]
            ):
                await admin_content.save_text(db, key, language, value, audit.SYSTEM)

    created = 0
    for index, (family, days, volumes) in enumerate(FAMILIES):
        for offset, volume in enumerate(volumes):
            marker = f"femify-draft:{family.key}:{volume}"
            if await db.scalar(select(Plan.id).where(Plan.tags.contains([marker])).limit(1)):
                continue
            await admin_catalog.save_plan(
                db,
                PlanValue(
                    name=f"{family.title.split(' ', 1)[1]} · {volume} GB",
                    duration_days=days,
                    traffic_bytes=volume * 1024**3,
                    price=0,
                    enabled=False,
                    tags=[f"{catalog.FAMILY_TAG}{family.key}", marker],
                    sort=index * 10 + offset,
                ),
                audit.SYSTEM,
            )
            created += 1
    return created
