from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation
from app.core.units import BYTES_PER_GB
from app.models import BotText, MenuLabel, MenuNode, Plan, Setting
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
MENU = {
    "buy": ("🛍", "خرید اشتراک", "Buy subscription"),
    "my_services": ("💗", "سرویس‌های من", "My services"),
    "wallet": ("💳", "کیف پول", "Wallet"),
    "support": ("💌", "پشتیبانی", "Support"),
    "guide": ("📲", "راهنمای اتصال", "Connection guide"),
    "profile": ("👤", "حساب من", "My account"),
    "referral": ("💝", "دعوت از دوست‌ها", "Invite friends"),
}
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
        "fa": "💗 اشتراک فمیفای شمارهٔ {{ id }} فعال شد و آمادهٔ اتصاله!",
        "en": "💗 Your Femify subscription #{{ id }} is active and ready to connect!",
    },
    "delivery_first_welcome": {
        "fa": "🌷 به خانوادهٔ فمیفای خوش اومدی — اولین اشتراکت با موفقیت آماده شد.",
        "en": "🌷 Welcome to Femify — your first subscription is ready.",
    },
    "connection_guide": {
        "fa": "در برنامهٔ اتصال، لینک بالا را وارد کنید یا کد QR را اسکن کنید. "
        "سپس فهرست سرورها را تازه کنید و لینک خود را خصوصی نگه دارید.",
        "en": "Paste the link above or scan the QR code in your VPN app, "
        "then refresh your servers and keep your link private.",
    },
    "support_home": {
        "fa": "💬 پشتیبانی فمیفای\n\nبرای کمک در خرید، پرداخت یا اتصال، «تیکت جدید» رو بزن. "
        "درخواست‌ها و جواب‌ها رو همین‌جا می‌بینی.",
        "en": "💬 Femify support\n\n"
        "Open a new ticket for help with your purchase, payment, or connection.",
    },
    "plan_family_details": {
        "fa": "{{ title }}\n\n{{ description }}\n\n⏳ اعتبار: {{ days }} روز\nحجم دلخواهت رو بزن ♡",
        "en": "{{ title }}\n\n{{ description }}\n\n⏳ Valid for {{ days }} days\n"
        "Pick your data allowance ♡",
    },
    "plan_family_mixed": {
        "fa": "{{ title }}\n\n{{ description }}\n\nحجم و مدت دلخواهت رو بزن ♡",
        "en": "{{ title }}\n\n{{ description }}\n\nPick the data and duration that suit you ♡",
    },
    "plan_family_empty": {
        "fa": "{{ title }}\n\n{{ description }}\n\nاین خانواده هنوز برای خرید باز نشده. "
        "می‌تونی دسته‌های دیگه رو ببینی ♡",
        "en": "{{ title }}\n\n{{ description }}\n\nThis family isn't on sale yet. "
        "You can browse the other families ♡",
    },
}


async def _prepare_menu(db: AsyncSession) -> None:
    await lock_key(db, "menu", "tree")
    builtin = {key: (kind, fa, en) for key, kind, fa, en in defaults.MENU}
    nodes = list(await db.scalars(select(MenuNode).order_by(MenuNode.sort, MenuNode.id)))
    root = next((node for node in nodes if node.key == "main"), None)
    children = [node for node in nodes if root is not None and node.parent_id == root.id]
    stock_layout = [node.key for node in children] == list(builtin) and all(
        node.same_row == (node.key in defaults.MENU_PAIRED) for node in children
    )
    for node in nodes:
        if node.key not in MENU:
            continue
        kind, stock_fa, stock_en = builtin[node.key]
        if node.type != kind or (kind == "action" and node.action_ref != node.key):
            continue
        icon, fa, en = MENU[node.key]
        changed = node.icon == defaults.MENU_ICONS.get(node.key) and node.icon != icon
        if changed:
            node.icon = icon
            if node.key == "wallet" and stock_layout:
                node.same_row = True
        for lang, stock, value in (("fa", stock_fa, fa), ("en", stock_en, en)):
            label = await db.get(MenuLabel, (node.id, lang), with_for_update=True)
            if label is not None and label.label == stock and stock != value:
                label.label = value
                changed = True
        if changed:
            await audit.log(
                db, actor=audit.SYSTEM, action="menu.femify", entity="menu_node", entity_id=node.id
            )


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

    if db.info.get("storefront") is not None:
        await lock_key(db, "settings", defaults.PANEL_SUBSCRIPTION.key)
        panel_row = await db.get(Setting, defaults.PANEL_SUBSCRIPTION.key)
        if panel_row is None or panel_row.updated_by is None:
            await store.set(db, defaults.PANEL_SUBSCRIPTION, True, actor=audit.SYSTEM)
    await lock_key(db, "settings", defaults.CONFIG_PREFIX.key)
    prefix_row = await db.get(Setting, defaults.CONFIG_PREFIX.key)
    if prefix_row is None or (prefix_row.updated_by is None and prefix_row.value_json == ""):
        await store.set(db, defaults.CONFIG_PREFIX, "Femify -", actor=audit.SYSTEM)
    await lock_key(db, "settings", defaults.CONFIG_RANDOM_MODE.key)
    random_row = await db.get(Setting, defaults.CONFIG_RANDOM_MODE.key)
    if random_row is None or (random_row.updated_by is None and random_row.value_json == "off"):
        await store.set(db, defaults.CONFIG_RANDOM_MODE, "digits", actor=audit.SYSTEM)
    await lock_key(db, "settings", defaults.CONFIG_STATS_MODE.key)
    stats_row = await db.get(Setting, defaults.CONFIG_STATS_MODE.key)
    if stats_row is None or (stats_row.updated_by is None and stats_row.value_json == "off"):
        await store.set(db, defaults.CONFIG_STATS_MODE, "separate", actor=audit.SYSTEM)

    for key, translations in TEXTS.items():
        for language, value in translations.items():
            text = await db.get(BotText, (key, language))
            if text is None or (
                text.updated_by is None and text.value == defaults.TEXTS[key][language]
            ):
                await admin_content.save_text(db, key, language, value, audit.SYSTEM)
    await _prepare_menu(db)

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
                    traffic_bytes=volume * BYTES_PER_GB,
                    price=0,
                    enabled=False,
                    tags=[f"{catalog.FAMILY_TAG}{family.key}", marker],
                    sort=index * 10 + offset,
                ),
                audit.SYSTEM,
            )
            created += 1
    return created
