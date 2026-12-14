TEXTS = {
    "topic_receipt": {
        "fa": "<b>🧾 رسید جدید · رسید برای پرداخت #{{ payment }}</b>\n\n"
        "👤 <b>مشتری:</b> {{ customer }}\n"
        "📌 <b>بابت:</b> {{ subject }}\n"
        "📦 <b>پلن:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>اشتراک:</b> <code>{{ config }}</code>\n"
        "💳 <b>مبلغ فاکتور:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})\n"
        "🏦 <b>کارت مقصد:</b> **** <code>{{ card }}</code>",
        "en": "<b>🧾 New receipt · Payment #{{ payment }}</b>\n\n"
        "👤 <b>Customer:</b> {{ customer }}\n"
        "📌 <b>For:</b> {{ subject }}\n"
        "📦 <b>Plan:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>Service:</b> <code>{{ config }}</code>\n"
        "💳 <b>Invoice:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})\n"
        "🏦 <b>Card ending:</b> <code>{{ card }}</code>",
    },
    "topic_test": {
        "fa": "✅ پیام آزمایشی میرانا به این تاپیک رسید.",
        "en": "✅ Mirana's test message reached this topic.",
    },
    "topic_backup_ready": {
        "fa": "🔐 پشتیبان رمزگذاری‌شدهٔ میرانا · کار شمارهٔ {{ backup }}",
        "en": "🔐 Encrypted Mirana backup · Job #{{ backup }}",
    },
    "topic_backup_large": {
        "fa": "پشتیبان شمارهٔ {{ backup }} روی سرور آماده است. فایل از سقف ارسال تلگرام بزرگ‌تر است.",
        "en": "Backup #{{ backup }} is on the server. It exceeds Telegram's upload limit.",
    },
    "topic_backup_expired": {
        "fa": "پشتیبان شمارهٔ {{ backup }} آماده شد، اما فایل هنگام ارسال دیگر روی سرور موجود نبود.",
        "en": "Backup #{{ backup }} completed, but the file was no longer available for delivery.",
    },
    "topic_sale_new": {
        "fa": "<b>🛒 خرید جدید تکمیل شد</b>\n\n"
        "🧾 <b>سفارش:</b> <code>#{{ order }}</code> · سرویس <code>#{{ service }}</code>\n"
        "👤 <b>مشتری:</b> {{ customer }}\n"
        "📦 <b>پلن:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>اشتراک:</b> <code>{{ config }}</code>\n"
        "💰 <b>مبلغ:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
        "en": "<b>🛒 New purchase completed</b>\n\n"
        "🧾 <b>Order:</b> <code>#{{ order }}</code> · Service <code>#{{ service }}</code>\n"
        "👤 <b>Customer:</b> {{ customer }}\n"
        "📦 <b>Plan:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>Service:</b> <code>{{ config }}</code>\n"
        "💰 <b>Amount:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
    },
    "topic_sale_renew": {
        "fa": "<b>🔄 تمدید سرویس تکمیل شد</b>\n\n"
        "🧾 <b>سفارش:</b> <code>#{{ order }}</code> · سرویس <code>#{{ service }}</code>\n"
        "👤 <b>مشتری:</b> {{ customer }}\n"
        "📦 <b>پلن:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>اشتراک:</b> <code>{{ config }}</code>\n"
        "💰 <b>مبلغ:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
        "en": "<b>🔄 Service renewal completed</b>\n\n"
        "🧾 <b>Order:</b> <code>#{{ order }}</code> · Service <code>#{{ service }}</code>\n"
        "👤 <b>Customer:</b> {{ customer }}\n"
        "📦 <b>Plan:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>Service:</b> <code>{{ config }}</code>\n"
        "💰 <b>Amount:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
    },
    "topic_sale_add_days": {
        "fa": "<b>⏳ افزایش مدت سرویس تکمیل شد</b>\n\n"
        "🧾 <b>سفارش:</b> <code>#{{ order }}</code> · سرویس <code>#{{ service }}</code>\n"
        "👤 <b>مشتری:</b> {{ customer }}\n"
        "📦 <b>پلن:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>اشتراک:</b> <code>{{ config }}</code>\n"
        "💰 <b>مبلغ:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
        "en": "<b>⏳ Service extension completed</b>\n\n"
        "🧾 <b>Order:</b> <code>#{{ order }}</code> · Service <code>#{{ service }}</code>\n"
        "👤 <b>Customer:</b> {{ customer }}\n"
        "📦 <b>Plan:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>Service:</b> <code>{{ config }}</code>\n"
        "💰 <b>Amount:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
    },
    "topic_sale_add_traffic": {
        "fa": "<b>📶 افزایش حجم سرویس تکمیل شد</b>\n\n"
        "🧾 <b>سفارش:</b> <code>#{{ order }}</code> · سرویس <code>#{{ service }}</code>\n"
        "👤 <b>مشتری:</b> {{ customer }}\n"
        "📦 <b>پلن:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>اشتراک:</b> <code>{{ config }}</code>\n"
        "💰 <b>مبلغ:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
        "en": "<b>📶 Data top-up completed</b>\n\n"
        "🧾 <b>Order:</b> <code>#{{ order }}</code> · Service <code>#{{ service }}</code>\n"
        "👤 <b>Customer:</b> {{ customer }}\n"
        "📦 <b>Plan:</b> {{ plan }} ({{ specs }})\n"
        "🏷 <b>Service:</b> <code>{{ config }}</code>\n"
        "💰 <b>Amount:</b> <code>{{ amount_rial }}</code> ({{ amount_alt }})",
    },
    "topic_delete_failed": {
        "fa": "⚠️ حذف سرویس پس از چند تلاش انجام نشد · کار <code>#{{ job }}</code>",
        "en": "⚠️ Service deletion failed after retries · Job <code>#{{ job }}</code>",
    },
    "topic_daily": {
        "fa": "<b>📊 گزارش روزانه · {{ date }}</b>\n\n"
        "🛒 <b>خرید جدید:</b> {{ new_count }} سفارش · <code>{{ new_rial }}</code>\n"
        "🔄 <b>تمدید:</b> {{ renew_count }} سفارش · <code>{{ renew_rial }}</code>\n"
        "💳 <b>شارژ کیف پول:</b> {{ topup_count }} واریز · <code>{{ topup_rial }}</code>",
        "en": "<b>📊 Daily report · {{ date }}</b>\n\n"
        "🛒 <b>Purchases:</b> {{ new_count }} orders · <code>{{ new_rial }}</code>\n"
        "🔄 <b>Renewals:</b> {{ renew_count }} orders · <code>{{ renew_rial }}</code>\n"
        "💳 <b>Wallet top-ups:</b> {{ topup_count }} deposits · <code>{{ topup_rial }}</code>",
    },
    "ops_maintenance_user": {
        "fa": "سرویس‌های ربات موقتاً در دسترس نیستند. برای پشتیبانی /support را بزنید.",
        "en": "Services are temporarily unavailable. For help, use /support.",
    },
    "support_home": {
        "fa": "💬 پشتیبانی میرانا\n\nبرای مشکل اتصال، خرید یا پرداخت «تیکت جدید» را بزنید. "
        "درخواست‌های قبلی و پاسخ‌ها همین‌جا هستند.",
        "en": "💬 Mirana support\n\nOpen a new ticket for connection, purchase, or payment help. "
        "Your previous tickets and replies are here.",
    },
    "support_new": {"fa": "تیکت جدید", "en": "New ticket"},
    "support_write": {
        "fa": "✍️ پیام به پشتیبانی\n\nمشکل را در یک پیام متنی توضیح دهید. "
        "اگر شمارهٔ سفارش یا سرویس را دارید، آن را هم بنویسید.",
        "en": "✍️ Message support\n\nDescribe the issue in a text message. "
        "Include your order or service number if you have it.",
    },
    "support_invalid": {
        "fa": "پیام باید متنی و حداکثر ۲۰۰۰ نویسه باشد.",
        "en": "Send a text message of at most 2,000 characters.",
    },
    "support_saved": {
        "fa": "✅ پیام در تیکت {{ id }} ثبت شد\n\nپاسخ را می‌توانید از «تیکت‌های من» دنبال کنید.",
        "en": "✅ Message saved in ticket #{{ id }}\n\nFollow replies in My tickets.",
    },
    "support_list": {"fa": "تیکت‌های من", "en": "My tickets"},
    "support_ticket": {
        "fa": "تیکت {{ id }} · {{ status }}",
        "en": "Ticket #{{ id }} · {{ status }}",
    },
    "support_open": {"fa": "باز", "en": "Open"},
    "support_closed": {"fa": "بسته", "en": "Closed"},
    "support_reply": {"fa": "ارسال پیام", "en": "Send a message"},
    "support_older": {"fa": "پیام قبلی", "en": "Previous message"},
    "support_latest": {"fa": "آخرین پیام", "en": "Latest message"},
    "support_agent": {"fa": "پشتیبانی", "en": "Support"},
    "support_you": {"fa": "شما", "en": "You"},
    "support_thread": {
        "fa": "💬 تیکت {{ id }} · {{ status }}\n\n{{ author }}\n{{ body }}",
        "en": "💬 Ticket #{{ id }} · {{ status }}\n\n{{ author }}\n{{ body }}",
    },
    "support_notice": {
        "fa": "💬 پاسخ پشتیبانی · تیکت {{ id }}\n\n{{ body }}",
        "en": "💬 Support reply · Ticket #{{ id }}\n\n{{ body }}",
    },
    "ops_panel_down": {
        "fa": "اتصال به پنل شمارهٔ {{ panel }} قطع شد.",
        "en": "Panel #{{ panel }} is unavailable.",
    },
    "ops_panel_up": {
        "fa": "اتصال پنل شمارهٔ {{ panel }} برقرار شد.",
        "en": "Panel #{{ panel }} has recovered.",
    },
    "ops_maintenance_on": {
        "fa": "حالت تعمیرات خودکار فعال شد. پنل‌های فروش در دسترس نیستند.",
        "en": "Automatic maintenance started because sales panels are unavailable.",
    },
    "ops_maintenance_off": {
        "fa": "حالت تعمیرات خودکار پایان یافت.",
        "en": "Automatic maintenance ended.",
    },
}
