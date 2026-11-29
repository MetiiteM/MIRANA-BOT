TEXTS = {
    "topic_receipt": {
        "fa": "رسید برای پرداخت شمارهٔ {{ payment }} ثبت شد.\nمبلغ فاکتور: {{ amount_rial }}",
        "en": "A receipt was submitted for payment #{{ payment }}.\nInvoice: {{ amount_rial }}",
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
        "fa": "خرید تکمیل شد. سفارش {{ order }} · سرویس {{ service }}\nمبلغ: {{ amount_rial }}",
        "en": "Purchase completed. Order #{{ order }} · Service #{{ service }}\n{{ amount_rial }}",
    },
    "topic_sale_renew": {
        "fa": "تمدید تکمیل شد. سفارش {{ order }} · سرویس {{ service }}\nمبلغ: {{ amount_rial }}",
        "en": "Renewal completed. Order #{{ order }} · Service #{{ service }}\n{{ amount_rial }}",
    },
    "topic_delete_failed": {
        "fa": "حذف سرویس پس از چند تلاش انجام نشد. شناسهٔ کار: {{ job }}",
        "en": "Service deletion failed after retries. Job #{{ job }}.",
    },
    "topic_daily": {
        "fa": "گزارش روزانهٔ {{ date }}\n\n"
        "خرید: {{ new_count }} سفارش · {{ new_rial }}\n"
        "تمدید: {{ renew_count }} سفارش · {{ renew_rial }}\n\n"
        "شارژ کیف پول: {{ topup_count }} واریز · {{ topup_rial }}",
        "en": "Daily report · {{ date }}\n\n"
        "Purchases: {{ new_count }} orders · {{ new_rial }}\n"
        "Renewals: {{ renew_count }} orders · {{ renew_rial }}\n\n"
        "Wallet top-ups: {{ topup_count }} deposits · {{ topup_rial }}",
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
