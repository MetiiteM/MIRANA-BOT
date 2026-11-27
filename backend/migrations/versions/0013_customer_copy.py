"""Refresh stock customer messages and menu icons."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_customer_copy"
down_revision: str | Sequence[str] | None = "0012_customer_menu"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COPY = {
    "discount_prompt": {
        "fa": (
            "کد تخفیف را در یک پیام بفرستید.",
            "🏷 کد تخفیف\n\nکد را همین\u200cجا بفرستید تا مبلغ سفارش به\u200cروز شود.",
        ),
        "en": (
            "Send the discount code as a message.",
            "🏷 Discount code\n\nSend your code here to update the order total.",
        ),
    },
    "discount_invalid": {
        "fa": (
            "این کد برای سفارش قابل استفاده نیست. کد دیگری وارد کنید یا برگردید.",
            "🏷 تخفیف اعمال نشد\n\nکد را دوباره بررسی کنید یا با «بازگشت» به سفارش برگردید.",
        ),
        "en": (
            "This code is unavailable for this order. Try another code or go back.",
            "🏷 Discount could not be applied\n\nCheck the code or tap Back to return to the order.",
        ),
    },
    "discounted_quote": {
        "fa": (
            "{{ quote }}\nتخفیف: {{ discount }}",
            "{{ quote }}\n🏷 تخفیف اعمال\u200cشده: {{ discount }}",
        ),
        "en": (
            "{{ quote }}\nDiscount: {{ discount }}",
            "{{ quote }}\n🏷 Discount applied: {{ discount }}",
        ),
    },
    "referral_share": {
        "fa": (
            "معرفی دوستان\nتعداد معرفی\u200cها: {{ count }}\n\nاین لینک دعوت شماست:\n{{ link }}",
            "🎁 معرفی دوستان\n"
            "\n"
            "لینک زیر را برای دوستانتان بفرستید. بعد از خرید واجد شرایط، "
            "پاداش معرفی ثبت می\u200cشود.\n"
            "تعداد معرفی\u200cها: {{ count }}\n"
            "\n"
            "{{ link }}",
        ),
        "en": (
            "Invite friends\nInvitations: {{ count }}\n\nYour referral link:\n{{ link }}",
            "🎁 Invite friends\n"
            "\n"
            "Share this link with friends. You'll earn a reward after a "
            "qualifying purchase.\n"
            "Invitations: {{ count }}\n"
            "\n"
            "{{ link }}",
        ),
    },
    "main_menu": {
        "fa": (
            "منوی اصلی",
            "🏠 منوی اصلی میرانا\n"
            "\n"
            "برای خرید، مدیریت سرویس یا پشتیبانی یکی از گزینه\u200cها را بزنید.",
        ),
        "en": (
            "Main menu",
            "🏠 Mirana main menu\n\nChoose a button to shop, manage a service, or get help.",
        ),
    },
    "language_select": {
        "fa": (
            "زبان را انتخاب کنید.",
            "🌐 زبان ربات\n\nزبان پیام\u200cها و دکمه\u200cها را انتخاب کنید.",
        ),
        "en": (
            "Choose your language.",
            "🌐 Bot language\n\nChoose the language for messages and buttons.",
        ),
    },
    "profile": {
        "fa": (
            "پروفایل من\nنام: {{ name }}\nشناسهٔ تلگرام: {{ telegram_id }}",
            "👤 حساب من\n\nنام: {{ name }}\nشناسهٔ تلگرام: {{ telegram_id }}",
        ),
        "en": (
            "My profile\nName: {{ name }}\nTelegram ID: {{ telegram_id }}",
            "👤 My account\n\nName: {{ name }}\nTelegram ID: {{ telegram_id }}",
        ),
    },
    "join_required": {
        "fa": (
            "برای ادامه عضو کانال\u200cهای معرفی\u200cشده شوید و دوباره بررسی کنید.",
            "📣 عضویت در کانال\n\nبرای ادامه عضو کانال\u200cهای زیر شوید و «بررسی عضویت» را بزنید.",
        ),
        "en": (
            "Join the required channels, then check again.",
            "📣 Channel membership\n\nJoin the channels below, then tap Check membership.",
        ),
    },
    "welcome": {
        "fa": (
            "به میرانا خوش آمدید\n\nاشتراک بگیرید، وصل شوید یا سرویس\u200cتان را تمدید کنید.",
            "👋 به میرانا خوش آمدید\n"
            "\n"
            "برای شروع، «خرید اشتراک» را بزنید. اگر اشتراک دارید، لینک اتصال و "
            "تمدید در «سرویس\u200cهای من» است.",
        ),
        "en": (
            "Welcome to Mirana\n\nBuy a subscription, get connected or renew your service.",
            "👋 Welcome to Mirana\n"
            "\n"
            "Tap Buy subscription to get started. Find your connection link and "
            "renewal in My services.",
        ),
    },
    "support": {
        "fa": (
            "اطلاعات پشتیبانی به\u200cزودی اضافه می\u200cشود.",
            "💬 پشتیبانی میرانا\n\nبرای ثبت یا پیگیری درخواست، /support را بزنید.",
        ),
        "en": (
            "Support information will be added soon.",
            "💬 Mirana support\n\nUse /support to open or follow up on a ticket.",
        ),
    },
    "rules": {
        "fa": (
            "قوانین سرویس به\u200cزودی اضافه می\u200cشود.",
            "📋 نکات استفاده از سرویس\n"
            "\n"
            "۱. پیش از پرداخت، مدت، حجم و مبلغ پلن را بررسی کنید.\n"
            "۲. لینک اشتراک و کد QR را خصوصی نگه دارید.\n"
            "۳. اگر در اتصال یا پرداخت مشکلی داشتید، از پشتیبانی شمارهٔ سفارش یا "
            "سرویس را بفرستید.",
        ),
        "en": (
            "The service rules will be added soon.",
            "📋 Using your subscription\n"
            "\n"
            "1. Check the duration, data allowance, and total before paying.\n"
            "2. Keep your subscription link and QR code private.\n"
            "3. For connection or payment help, send your order or service number to "
            "support.",
        ),
    },
    "guide": {
        "fa": (
            "در «سرویس\u200cهای من»، سرویس دلخواه را باز کنید. لینک اشتراک را در "
            "برنامهٔ اتصال وارد کنید یا کد QR را اسکن کنید. سپس فهرست اتصال\u200cها "
            "را در برنامه به\u200cروزرسانی کنید.",
            "🧭 راهنمای اتصال\n"
            "\n"
            "۱. از «سرویس\u200cهای من»، اشتراک خود را باز کنید.\n"
            "۲. «کپی لینک اشتراک» را بزنید یا «کد اتصال QR» را باز کنید.\n"
            "۳. در برنامهٔ اتصال، اشتراک را اضافه کنید و فهرست اتصال\u200cها را تازه "
            "کنید.\n"
            "\n"
            "اگر وصل نشدید، شمارهٔ سرویس را از بخش پشتیبانی بفرستید.",
        ),
        "en": (
            "Open your subscription under My services. Paste its link into your VPN "
            "app or scan the QR code, then refresh your connections.",
            "🧭 Connection guide\n"
            "\n"
            "1. Open a subscription under My services.\n"
            "2. Copy its link or open the connection QR code.\n"
            "3. Add the subscription in your VPN app and refresh its connections.\n"
            "\n"
            "If you still can't connect, send your service number to support.",
        ),
    },
    "connection_guide": {
        "fa": (
            "در برنامهٔ اتصال، افزودن اشتراک را انتخاب کنید. لینک را وارد "
            "کنید یا کد QR را اسکن کنید و اشتراک را به\u200cروزرسانی کنید. "
            "لینک و کد QR را فقط برای خودتان نگه دارید.",
            "در برنامهٔ اتصال، لینک را وارد کنید یا کد QR را اسکن کنید. "
            "سپس فهرست اتصال\u200cها را تازه کنید. لینک و کد را خصوصی نگه "
            "دارید.",
        ),
        "en": (
            "Add a subscription in your VPN app. Paste the link or scan "
            "the QR code, then refresh the subscription. Keep your link "
            "and QR code private.",
            "Paste the link or scan the QR code in your VPN app. Then "
            "refresh the connections. Keep the link and code private.",
        ),
    },
    "choose_plan": {
        "fa": (
            "خرید اشتراک\n\nپلن دلخواهتان را انتخاب کنید.",
            "🛒 خرید اشتراک\n"
            "\n"
            "مدت، حجم و قیمت پلن\u200cها را روی دکمه\u200cها ببینید و یکی را "
            "انتخاب کنید.",
        ),
        "en": (
            "Buy a subscription\n\nChoose your plan.",
            "🛒 Buy a subscription\n\nCompare duration, data, and price on the buttons below.",
        ),
    },
    "no_plans": {
        "fa": (
            "در حال حاضر پلنی برای خرید موجود نیست.",
            "🛒 پلن\u200cهای خرید\n\nفعلاً پلنی برای خرید در دسترس نیست. کمی بعد دوباره بررسی کنید.",
        ),
        "en": (
            "There are no plans available right now.",
            "🛒 Plans\n\nThere are no plans available right now. Please check again later.",
        ),
    },
    "choose_location": {
        "fa": (
            "{{ name }}\n"
            "{{ days }} روز · {{ quota }} · {{ price }}\n"
            "{{ description }}\n"
            "\n"
            "موقعیت سرور را انتخاب کنید.",
            "📍 انتخاب موقعیت سرور\n"
            "\n"
            "پلن: {{ name }}\n"
            "مدت و حجم: {{ days }} روز · {{ quota }}\n"
            "مبلغ: {{ price }}\n"
            "{{ description }}\n"
            "یکی از موقعیت\u200cهای زیر را بزنید.",
        ),
        "en": (
            "{{ name }}\n"
            "{{ days }} days · {{ quota }} · {{ price }}\n"
            "{{ description }}\n"
            "\n"
            "Choose a server location.",
            "📍 Choose a server location\n"
            "\n"
            "Plan: {{ name }}\n"
            "Duration and data: {{ days }} days · {{ quota }}\n"
            "Price: {{ price }}\n"
            "{{ description }}\n"
            "Choose a location below.",
        ),
    },
    "order_quote": {
        "fa": (
            "خلاصهٔ سفارش #{{ id }} · {{ operation }}\n"
            "\n"
            "{{ plan }} · {{ location }}\n"
            "{{ days }} روز · {{ quota }}\n"
            "مبلغ پرداخت: {{ price }}\n"
            "{{ status }}",
            "🧾 خلاصهٔ سفارش {{ id }}\n"
            "\n"
            "{{ operation }} · {{ plan }} · {{ location }}\n"
            "مدت و حجم: {{ days }} روز · {{ quota }}\n"
            "\n"
            "💳 مبلغ پرداخت: {{ price }}\n"
            "وضعیت: {{ status }}",
        ),
        "en": (
            "Order summary #{{ id }} · {{ operation }}\n"
            "\n"
            "{{ plan }} · {{ location }}\n"
            "{{ days }} days · {{ quota }}\n"
            "Total: {{ price }}\n"
            "{{ status }}",
            "🧾 Order summary #{{ id }}\n"
            "\n"
            "{{ operation }} · {{ plan }} · {{ location }}\n"
            "Duration and data: {{ days }} days · {{ quota }}\n"
            "\n"
            "💳 Total: {{ price }}\n"
            "Status: {{ status }}",
        ),
    },
    "quote_add_days": {
        "fa": (
            "سفارش #{{ id }} · {{ operation }}\n"
            "{{ plan }} · {{ location }}\n"
            "مدت افزوده {{ days }} روز\n"
            "مبلغ {{ price }}\n"
            "وضعیت {{ status }}",
            "🗓 {{ operation }} · سفارش {{ id }}\n"
            "\n"
            "پلن: {{ plan }} · {{ location }}\n"
            "مدت افزوده: {{ days }} روز\n"
            "\n"
            "مبلغ پرداخت: {{ price }}\n"
            "وضعیت: {{ status }}",
        ),
        "en": (
            "Order #{{ id }} · {{ operation }}\n"
            "{{ plan }} · {{ location }}\n"
            "Adds {{ days }} days\n"
            "Total {{ price }}\n"
            "{{ status }}",
            "🗓 {{ operation }} · Order #{{ id }}\n"
            "\n"
            "Plan: {{ plan }} · {{ location }}\n"
            "Additional time: {{ days }} days\n"
            "\n"
            "Total: {{ price }}\n"
            "Status: {{ status }}",
        ),
    },
    "quote_add_traffic": {
        "fa": (
            "سفارش #{{ id }} · {{ operation }}\n"
            "{{ plan }} · {{ location }}\n"
            "حجم افزوده {{ quota }}\n"
            "مبلغ {{ price }}\n"
            "وضعیت {{ status }}",
            "📊 {{ operation }} · سفارش {{ id }}\n"
            "\n"
            "پلن: {{ plan }} · {{ location }}\n"
            "حجم افزوده: {{ quota }}\n"
            "\n"
            "مبلغ پرداخت: {{ price }}\n"
            "وضعیت: {{ status }}",
        ),
        "en": (
            "Order #{{ id }} · {{ operation }}\n"
            "{{ plan }} · {{ location }}\n"
            "Adds {{ quota }}\n"
            "Total {{ price }}\n"
            "{{ status }}",
            "📊 {{ operation }} · Order #{{ id }}\n"
            "\n"
            "Plan: {{ plan }} · {{ location }}\n"
            "Additional data: {{ quota }}\n"
            "\n"
            "Total: {{ price }}\n"
            "Status: {{ status }}",
        ),
    },
    "services_list": {
        "fa": (
            "سرویس\u200cهای من",
            "📦 سرویس\u200cهای من\n"
            "\n"
            "برای دیدن حجم، تاریخ انقضا یا لینک اتصال، یک سرویس را باز کنید.",
        ),
        "en": (
            "My services",
            "📦 My services\n\nOpen a service to see its usage, expiry, or connection link.",
        ),
    },
    "services_empty": {
        "fa": (
            "هنوز اشتراکی ندارید. بعد از خرید، لینک اتصال و تمدید از همین\u200cجا در دسترس است.",
            "📦 سرویس\u200cهای من\n"
            "\n"
            "هنوز اشتراکی ندارید. بعد از خرید، لینک اتصال و تمدید "
            "همین\u200cجا هستند.",
        ),
        "en": (
            "You have no subscriptions yet. After purchase, find your link and renew here.",
            "📦 My services\n"
            "\n"
            "You have no subscriptions yet. After purchase, find your link "
            "and renew here.",
        ),
    },
    "service_summary": {
        "fa": (
            "#{{ id }} · {{ plan }}\n"
            "{{ status }} · {{ location }}\n"
            "\n"
            "حجم باقی\u200cمانده: {{ remaining }}\n"
            "انقضا: {{ expires }}\n"
            "مصرف: {{ used }} از {{ total }}",
            "📦 سرویس {{ id }} · {{ plan }}\n"
            "\n"
            "وضعیت: {{ status }}\n"
            "موقعیت: {{ location }}\n"
            "\n"
            "📊 حجم باقی\u200cمانده: {{ remaining }}\n"
            "مصرف: {{ used }} از {{ total }}\n"
            "🗓 انقضا: {{ expires }}",
        ),
        "en": (
            "#{{ id }} · {{ plan }}\n"
            "{{ status }} · {{ location }}\n"
            "\n"
            "Data left: {{ remaining }}\n"
            "Expires: {{ expires }}\n"
            "Usage: {{ used }} of {{ total }}",
            "📦 Service #{{ id }} · {{ plan }}\n"
            "\n"
            "Status: {{ status }}\n"
            "Location: {{ location }}\n"
            "\n"
            "📊 Data left: {{ remaining }}\n"
            "Usage: {{ used }} of {{ total }}\n"
            "🗓 Expires: {{ expires }}",
        ),
    },
    "subscription_link": {
        "fa": (
            "این لینک را کپی کنید و در برنامهٔ اتصال وارد کنید.\n\n{{ url }}",
            "🔗 لینک اتصال\n\nلینک را در برنامهٔ اتصال وارد کنید و خصوصی نگه دارید.\n\n{{ url }}",
        ),
        "en": (
            "Copy this link and paste it into your VPN app.\n\n{{ url }}",
            "🔗 Connection link\n"
            "\n"
            "Paste this link in your VPN app and keep it private.\n"
            "\n"
            "{{ url }}",
        ),
    },
    "confirm_delete": {
        "fa": (
            "اشتراک #{{ id }} حذف شود؟ بعد از حذف، اتصال و لینک این سرویس از کار می\u200cافتد.",
            "⚠️ حذف سرویس {{ id }}\n\nبا تأیید، لینک و اتصال این سرویس از کار می\u200cافتند.",
        ),
        "en": (
            "Delete subscription #{{ id }}? Its connection and link will stop working.",
            "⚠️ Delete service #{{ id }}\n"
            "\n"
            "Confirming disables its connection and subscription link.",
        ),
    },
    "confirm_trial": {
        "fa": (
            "اشتراک آزمایشی رایگان را فعال می\u200cکنید؟",
            "🎟 اشتراک آزمایشی\n\nبرای امتحان اتصال، دریافت اشتراک رایگان را تأیید کنید.",
        ),
        "en": (
            "Activate a free trial?",
            "🎟 Free trial\n\nConfirm to get a free subscription and try the connection.",
        ),
    },
    "notice_ready": {
        "fa": ("اشتراک #{{ id }} آماده است.", "✅ اشتراک {{ id }} آمادهٔ اتصال است."),
        "en": (
            "Subscription #{{ id }} is ready.",
            "✅ Subscription #{{ id }} is ready to connect.",
        ),
    },
    "notice_adjusted": {
        "fa": (
            "تغییرات اشتراک #{{ id }} اعمال شد.",
            "✅ سرویس {{ id }} به\u200cروز شد. جزئیات تازه را در «سرویس\u200cهای من» ببینید.",
        ),
        "en": (
            "Subscription #{{ id }} was updated.",
            "✅ Service #{{ id }} was updated. Open My services for the latest details.",
        ),
    },
    "notice_expiry": {
        "fa": (
            "اشتراک #{{ id }} در تاریخ {{ expires }} منقضی می\u200cشود.",
            "⏳ یادآوری تمدید\n"
            "\n"
            "سرویس {{ id }} تا {{ expires }} فعال است. برای تمدید از دکمهٔ "
            "پایین استفاده کنید.",
        ),
        "en": (
            "Subscription #{{ id }} expires on {{ expires }}.",
            "⏳ Renewal reminder\n"
            "\n"
            "Service #{{ id }} expires on {{ expires }}. Tap below to "
            "renew.",
        ),
    },
    "notice_traffic": {
        "fa": (
            "مصرف اشتراک #{{ id }} به {{ used }} از {{ total }} رسیده است.",
            "📊 یادآوری مصرف حجم\n"
            "\n"
            "سرویس {{ id }} تا حالا {{ used }} از {{ total }} مصرف کرده "
            "است.",
        ),
        "en": (
            "Subscription #{{ id }} has used {{ used }} of {{ total }}.",
            "📊 Data usage reminder\n\nService #{{ id }} has used {{ used }} of {{ total }}.",
        ),
    },
    "notice_failed": {
        "fa": (
            "سفارش #{{ order }} تکمیل نشد. برای پیگیری با پشتیبانی تماس بگیرید.",
            "⚠️ سفارش {{ order }} تکمیل نشد\n\nبرای پیگیری، شمارهٔ سفارش را برای پشتیبانی بفرستید.",
        ),
        "en": (
            "Order #{{ order }} could not be completed. Please contact support.",
            "⚠️ Order #{{ order }} couldn't be completed\n\nSend the order number to support.",
        ),
    },
    "wallet_summary": {
        "fa": (
            "کیف پول\n\nموجودی {{ amount }}",
            "💰 کیف پول\n"
            "\n"
            "موجودی قابل استفاده: {{ amount }}\n"
            "\n"
            "از اینجا موجودی\u200cتان را افزایش دهید یا پرداخت\u200cهای قبلی "
            "را ببینید.",
        ),
        "en": (
            "Wallet\n\nBalance {{ amount }}",
            "💰 Wallet\n"
            "\n"
            "Available balance: {{ amount }}\n"
            "\n"
            "Top up your wallet or view earlier payments here.",
        ),
    },
    "wallet_history_list": {
        "fa": ("تاریخچهٔ کیف پول\n\n{{ entries }}", "📒 تاریخچهٔ کیف پول\n\n{{ entries }}"),
        "en": ("Wallet history\n\n{{ entries }}", "📒 Wallet history\n\n{{ entries }}"),
    },
    "wallet_history_empty": {
        "fa": (
            "هنوز تراکنشی ثبت نشده است.",
            "📒 تاریخچهٔ کیف پول\n"
            "\n"
            "بعد از شارژ یا خرید از کیف پول، تراکنش\u200cها را اینجا "
            "می\u200cبینید.",
        ),
        "en": (
            "No wallet transactions yet.",
            "📒 Wallet history\n\nYour top-ups and wallet purchases will appear here.",
        ),
    },
    "wallet_insufficient": {
        "fa": (
            "موجودی کیف پول کافی نیست.",
            "💰 موجودی کافی نیست\n\nکیف پول را شارژ کنید و دوباره به سفارش برگردید.",
        ),
        "en": (
            "Your wallet balance is too low.",
            "💰 Insufficient balance\n\nTop up your wallet, then return to your order.",
        ),
    },
    "wallet_confirm": {
        "fa": (
            "برای سفارش #{{ order }} مبلغ {{ amount }} از کیف پول کسر شود؟",
            "💰 تأیید پرداخت از کیف پول\n"
            "\n"
            "شمارهٔ سفارش: {{ order }}\n"
            "مبلغ: {{ amount }}\n"
            "\n"
            "با «تأیید»، مبلغ از موجودی کیف پول کسر می\u200cشود.",
        ),
        "en": (
            "Pay {{ amount }} from your wallet for order #{{ order }}?",
            "💰 Confirm wallet payment\n"
            "\n"
            "Order: #{{ order }}\n"
            "Amount: {{ amount }}\n"
            "\n"
            "Confirm to pay from your wallet balance.",
        ),
    },
    "wallet_pay_done": {
        "fa": (
            "پرداخت سفارش #{{ order }} از کیف پول ثبت شد.",
            "✅ سفارش {{ order }} ثبت شد\n"
            "\n"
            "نتیجهٔ آماده\u200cسازی سرویس در همین چت به شما اعلام "
            "می\u200cشود.",
        ),
        "en": (
            "Wallet payment for order #{{ order }} confirmed.",
            "✅ Order #{{ order }} placed\n\nWe'll let you know here when setup is finished.",
        ),
    },
    "topup_amount": {
        "fa": (
            "مبلغ شارژ کیف پول را انتخاب کنید.",
            "➕ افزایش موجودی\n\nیک مبلغ را انتخاب کنید تا اطلاعات پرداخت نمایش داده شود.",
        ),
        "en": (
            "Choose a wallet top-up amount.",
            "➕ Top up wallet\n\nChoose an amount to see the payment details.",
        ),
    },
    "payment_open_empty": {
        "fa": (
            "پرداختی در انتظار ندارید.",
            "💳 پرداخت\u200cهای در انتظار\n\nفعلاً پرداختی برای ارسال رسید ندارید.",
        ),
        "en": (
            "You have no pending payments.",
            "💳 Pending payments\n\nThere are no payments waiting for a receipt.",
        ),
    },
    "payment_instructions": {
        "fa": (
            "پرداخت #{{ id }}\n"
            "مبلغ دقیق {{ amount }} ({{ toman }})\n"
            "کارت {{ card }}\n"
            "{{ holder }} · {{ bank }}\n"
            "مهلت {{ deadline }}\n"
            "\n"
            "همین مبلغ را انتقال دهید و تصویر رسید را در همین گفتگو "
            "بفرستید.",
            "💳 کارت\u200cبه\u200cکارت · پرداخت {{ id }}\n"
            "\n"
            "مبلغ دقیق واریز\n"
            "{{ amount }} ({{ toman }})\n"
            "\n"
            "شمارهٔ کارت مقصد\n"
            "{{ card }}\n"
            "{{ holder }} · {{ bank }}\n"
            "\n"
            "⏳ مهلت پرداخت: {{ deadline }}\n"
            "\n"
            "پس از واریز همین مبلغ، تصویر رسید را قبل از پایان مهلت در "
            "همین چت بفرستید.",
        ),
        "en": (
            "Payment #{{ id }}\n"
            "Exact amount {{ amount }} ({{ toman }})\n"
            "Card {{ card }}\n"
            "{{ holder }} · {{ bank }}\n"
            "Deadline {{ deadline }}\n"
            "\n"
            "Transfer this exact amount and send the receipt image in "
            "this chat.",
            "💳 Card transfer · Payment #{{ id }}\n"
            "\n"
            "Exact amount\n"
            "{{ amount }} ({{ toman }})\n"
            "\n"
            "Destination card\n"
            "{{ card }}\n"
            "{{ holder }} · {{ bank }}\n"
            "\n"
            "⏳ Deadline: {{ deadline }}\n"
            "\n"
            "Transfer this exact amount and send the receipt image "
            "here before the deadline.",
        ),
    },
    "payment_waiting_review": {
        "fa": (
            "رسید پرداخت #{{ id }} ثبت شد و در انتظار بررسی است.",
            "🧾 رسید پرداخت {{ id }} ثبت شد\n"
            "\n"
            "در انتظار بررسی است. نتیجه را همین\u200cجا به شما "
            "می\u200cگوییم.",
        ),
        "en": (
            "Receipt for payment #{{ id }} is waiting for review.",
            "🧾 Receipt #{{ id }} received\n\nIt's waiting for review. We'll update you here.",
        ),
    },
    "payment_receipt_invalid": {
        "fa": (
            "رسید پذیرفته نشد. تصویر JPEG، PNG یا WebP تا ۵ مگابایت و مهلت پرداخت را بررسی کنید.",
            "⚠️ رسید پذیرفته نشد\n"
            "\n"
            "مهلت پرداخت را بررسی کنید و یک تصویر واضح با فرمت "
            "JPEG، PNG یا WebP و حجم حداکثر ۵ مگابایت بفرستید.",
        ),
        "en": (
            "Receipt could not be accepted. Check the deadline and "
            "use a JPEG, PNG or WebP up to 5 MiB.",
            "⚠️ Receipt could not be accepted\n"
            "\n"
            "Check the deadline and send a clear JPEG, PNG, or WebP "
            "image up to 5 MiB.",
        ),
    },
    "payment_notice_approved": {
        "fa": (
            "پرداخت #{{ id }} به مبلغ {{ amount }} تأیید شد.",
            "✅ پرداخت {{ id }} تأیید شد\n\nمبلغ: {{ amount }}",
        ),
        "en": (
            "Payment #{{ id }} of {{ amount }} was approved.",
            "✅ Payment #{{ id }} approved\n\nAmount: {{ amount }}",
        ),
    },
    "payment_notice_rejected": {
        "fa": (
            "رسید پرداخت #{{ id }} رد شد. دلیل {{ reason }}",
            "⚠️ رسید پرداخت {{ id }} تأیید نشد\n"
            "\n"
            "دلیل: {{ reason }}\n"
            "برای پیگیری، شمارهٔ پرداخت را برای پشتیبانی بفرستید.",
        ),
        "en": (
            "Receipt for payment #{{ id }} was rejected. Reason {{ reason }}",
            "⚠️ Receipt #{{ id }} was rejected\n"
            "\n"
            "Reason: {{ reason }}\n"
            "Send the payment number to support if you need help.",
        ),
    },
    "payment_notice_expired": {
        "fa": (
            "مهلت پرداخت #{{ id }} تمام شد.",
            "⏳ مهلت پرداخت {{ id }} تمام شد\n"
            "\n"
            "برای ادامه، پرداخت تازه\u200cای بسازید. اگر قبلاً مبلغ "
            "را واریز کرده\u200cاید، با پشتیبانی تماس بگیرید.",
        ),
        "en": (
            "Payment #{{ id }} expired.",
            "⏳ Payment #{{ id }} expired\n"
            "\n"
            "Start a new payment to continue. If you've already "
            "transferred the money, contact support.",
        ),
    },
    "support_home": {
        "fa": (
            "پشتیبانی\nدرخواست جدید ثبت کنید یا پاسخ تیکت\u200cهای قبلی را بخوانید.",
            "💬 پشتیبانی میرانا\n"
            "\n"
            "برای مشکل اتصال، خرید یا پرداخت «تیکت جدید» را بزنید. "
            "درخواست\u200cهای قبلی و پاسخ\u200cها همین\u200cجا هستند.",
        ),
        "en": (
            "Support\nOpen a ticket or read your previous replies.",
            "💬 Mirana support\n"
            "\n"
            "Open a new ticket for connection, purchase, or payment help. Your "
            "previous tickets and replies are here.",
        ),
    },
    "support_write": {
        "fa": (
            "پیام خود را در یک متن بفرستید.",
            "✍️ پیام به پشتیبانی\n"
            "\n"
            "مشکل را در یک پیام متنی توضیح دهید. اگر شمارهٔ سفارش یا سرویس را "
            "دارید، آن را هم بنویسید.",
        ),
        "en": (
            "Send your message as text.",
            "✍️ Message support\n"
            "\n"
            "Describe the issue in a text message. Include your order or "
            "service number if you have it.",
        ),
    },
    "support_saved": {
        "fa": (
            "پیام در تیکت شمارهٔ {{ id }} ثبت شد.",
            "✅ پیام در تیکت {{ id }} ثبت شد\n"
            "\n"
            "پاسخ را می\u200cتوانید از «تیکت\u200cهای من» دنبال کنید.",
        ),
        "en": (
            "Message saved in ticket #{{ id }}.",
            "✅ Message saved in ticket #{{ id }}\n\nFollow replies in My tickets.",
        ),
    },
    "support_thread": {
        "fa": (
            "تیکت {{ id }} · {{ status }}\n\n{{ author }}\n{{ body }}",
            "💬 تیکت {{ id }} · {{ status }}\n\n{{ author }}\n{{ body }}",
        ),
        "en": (
            "Ticket #{{ id }} · {{ status }}\n\n{{ author }}\n{{ body }}",
            "💬 Ticket #{{ id }} · {{ status }}\n\n{{ author }}\n{{ body }}",
        ),
    },
    "support_notice": {
        "fa": (
            "پاسخ پشتیبانی به تیکت {{ id }}\n\n{{ body }}",
            "💬 پاسخ پشتیبانی · تیکت {{ id }}\n\n{{ body }}",
        ),
        "en": (
            "Support reply to ticket #{{ id }}\n\n{{ body }}",
            "💬 Support reply · Ticket #{{ id }}\n\n{{ body }}",
        ),
    },
}

MENU_ICONS = [
    ("buy", "action", "خرید اشتراک", "Buy subscription", "🛒"),
    ("my_services", "action", "سرویس\u200cهای من", "My services", "📦"),
    ("wallet", "action", "کیف پول", "Wallet", "💰"),
    ("trial", "action", "اشتراک آزمایشی", "Free trial", "🎟"),
    ("support", "action", "پشتیبانی", "Support", "💬"),
    ("guide", "page", "راهنمای اتصال", "Connection guide", "🧭"),
    ("profile", "action", "پروفایل من", "My profile", "👤"),
    ("rules", "page", "قوانین", "Rules", "📋"),
    ("language", "action", "زبان", "Language", "🌐"),
    ("referral", "action", "معرفی دوستان", "Invite friends", "🎁"),
]


def _update(*, reverse: bool) -> None:
    for key, languages in COPY.items():
        for lang, (old, new) in languages.items():
            source, target = (new, old) if reverse else (old, new)
            op.execute(
                sa.text("""
                    UPDATE texts SET value = :target
                    WHERE key = :key AND lang = :lang AND updated_by IS NULL AND value = :source
                """).bindparams(key=key, lang=lang, source=source, target=target)
            )

    for key, kind, fa, en, icon in MENU_ICONS:
        source, target = (icon, None) if reverse else (None, icon)
        op.execute(
            sa.text("""
                UPDATE menu_nodes AS node
                SET icon = :target
                WHERE node.key = :key AND node.type = :kind
                  AND node.icon IS NOT DISTINCT FROM :source
                  AND node.parent_id = (SELECT id FROM menu_nodes WHERE key = 'main')
                  AND (node.type <> 'action' OR node.action_ref = :key)
                  AND (node.type <> 'page' OR node.payload_json->>'text_key' = :key)
                  AND EXISTS (
                      SELECT 1 FROM menu_labels
                      WHERE node_id = node.id AND lang = 'fa' AND label = :fa
                  )
                  AND EXISTS (
                      SELECT 1 FROM menu_labels
                      WHERE node_id = node.id AND lang = 'en' AND label = :en
                  )
            """).bindparams(key=key, kind=kind, fa=fa, en=en, source=source, target=target)
        )


def upgrade() -> None:
    _update(reverse=False)


def downgrade() -> None:
    _update(reverse=True)
