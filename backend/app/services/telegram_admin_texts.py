from app.services.telegram_console_texts import TEXTS as CONSOLE_TEXTS

TEXTS = {
    **CONSOLE_TEXTS,
    "ta_confirm_title": {"fa": "تأیید تغییر", "en": "Confirm change"},
    "ta_cfg_intro": {
        "fa": "یک بخش را انتخاب کن. مقدار فعلی کنار هر گزینه و توضیح آن در صفحهٔ خودش دیده می‌شود.",
        "en": "Choose a category to see each setting, its current value and what it does.",
    },
    "ta_cfg_shop": {"fa": "🛍 ظاهر و فروشگاه", "en": "🛍 Storefront and display"},
    "ta_cfg_pay": {"fa": "💳 پرداخت و رسید", "en": "💳 Payments and receipts"},
    "ta_cfg_access": {"fa": "👥 عضویت و اشتراک آزمایشی", "en": "👥 Membership and trials"},
    "ta_cfg_notices": {"fa": "🔔 هشدارها", "en": "🔔 Notifications"},
    "ta_cfg_reports": {"fa": "📬 گزارش‌ها و پشتیبان", "en": "📬 Reports and backups"},
    "ta_cfg_system": {"fa": "🛠 وضعیت ربات", "en": "🛠 Bot status"},
    "ta_cfg_about_shop": {
        "fa": "چیزی که مشتری در فروشگاه و هنگام دریافت لینک می‌بیند.",
        "en": "What customers see while shopping and when they receive a connection link.",
    },
    "ta_cfg_about_pay": {
        "fa": "شارژ کیف پول، مهلت پرداخت و روش رسیدگی به رسیدها.",
        "en": "Wallet top-ups, payment time limits and receipt processing.",
    },
    "ta_cfg_about_access": {
        "fa": "شرط عضویت و پلنی که برای آزمایش به مشتری داده می‌شود.",
        "en": "Membership requirements and the plan offered for trials.",
    },
    "ta_cfg_about_alerts": {
        "fa": "زمان هشدار به مشتری و مقصد هشدارهای عملیاتی مدیر.",
        "en": "When to alert customers and where to send operational alerts.",
    },
    "ta_cfg_about_reports": {
        "fa": "مقصد هر گزارش تلگرام را جداگانه مشخص کن.",
        "en": "Set a separate Telegram destination for each report.",
    },
    "ta_cfg_about_system": {
        "fa": "حالت نگهداری فروشگاه را موقتاً متوقف می‌کند. تنظیمات پیشرفته در پنل وب است.",
        "en": "Use maintenance mode to pause the storefront. Advanced configuration is in "
        "the web dashboard.",
    },
    "ta_cfg_row": {"fa": "{{ title }} · {{ value }}", "en": "{{ title }} · {{ value }}"},
    "ta_cfg_count_amounts": {"fa": "{{ count }} مبلغ", "en": "{{ count }} amounts"},
    "ta_cfg_count_channels": {"fa": "{{ count }} کانال", "en": "{{ count }} channels"},
    "ta_cfg_count_chats": {"fa": "{{ count }} چت", "en": "{{ count }} chats"},
    "ta_cfg_advanced_web": {"fa": "🌐 تنظیمات پیشرفته در وب", "en": "🌐 Advanced web settings"},
    "ta_cfg_unset": {"fa": "تنظیم نشده", "en": "Not configured"},
    "ta_cfg_edit": {"fa": "✏️ تغییر مقدار", "en": "✏️ Change value"},
    "ta_cfg_custom": {"fa": "✏️ مقدار دلخواه", "en": "✏️ Custom value"},
    "ta_cfg_clear": {"fa": "پاک کردن مقدار", "en": "Clear setting"},
    "ta_cfg_invalid": {
        "fa": "⛔ مقدار معتبر نیست. مطابق نمونه دوباره بفرست.",
        "en": "⛔ That value is invalid. Follow the example and send it again.",
    },
    "ta_cfg_unavailable": {
        "fa": "این مقدار دیگر قابل ذخیره نیست. یک گزینهٔ تازه انتخاب کن.",
        "en": "This value is no longer available. Choose another option.",
    },
    "ta_cfg_verify": {
        "fa": "{{ title }}\n\nمقدار فعلی\n{{ before }}\n\nمقدار جدید\n{{ after }}",
        "en": "{{ title }}\n\nCurrent value\n{{ before }}\n\nNew value\n{{ after }}",
    },
    "ta_cfg_topup": {"fa": "مبالغ شارژ کیف پول", "en": "Wallet top-up amounts"},
    "ta_cfg_review": {"fa": "روش بررسی رسید", "en": "Receipt review mode"},
    "ta_cfg_receipts": {"fa": "نگهداری تصویر رسید (روز)", "en": "Receipt image retention (days)"},
    "ta_cfg_join": {"fa": "کانال‌های عضویت اجباری", "en": "Required channels"},
    "ta_cfg_trial": {"fa": "پلن آزمایشی", "en": "Trial plan"},
    "ta_cfg_cool": {"fa": "فاصلهٔ دریافت آزمایشی (ساعت)", "en": "Time between trials (hours)"},
    "ta_cfg_alerts": {"fa": "چت‌های دریافت هشدار مدیر", "en": "Administrator alert chats"},
    "ta_cfg_backups": {"fa": "نگهداری نسخهٔ پشتیبان (روز)", "en": "Backup retention (days)"},
    "ta_setting_manual": {"fa": "بررسی دستی", "en": "Manual review"},
    "ta_setting_assisted": {"fa": "بررسی دستی با کمک OCR", "en": "OCR-assisted review"},
    "ta_setting_auto_approve": {
        "fa": "تأیید خودکار طبق سیاست ریسک",
        "en": "Auto-approve under the risk policy",
    },
    "ta_cfg_hint_lang": {
        "fa": "زبان اولیهٔ کاربران جدید. انتخاب کاربران فعلی حفظ می‌شود.",
        "en": "New customers start with this language. Existing preferences are preserved.",
    },
    "ta_cfg_hint_unit": {
        "fa": "واحد نمایش قیمت و مبلغ در فروشگاه.",
        "en": "Controls the currency displayed in the storefront.",
    },
    "ta_cfg_hint_button": {
        "fa": "مشخص کن نام یا مشخصات پلن روی دکمهٔ خرید دیده شود. قیمت همیشه نمایش داده می‌شود.",
        "en": "Choose whether purchase buttons include the plan name or details. They always "
        "show the price.",
    },
    "ta_cfg_hint_link": {
        "fa": "پیش‌فرض تحویل اتصال. تنظیم اختصاصی پلن یا سرویس بر این مقدار اولویت دارد.",
        "en": "Default connection delivery. A plan or service override takes priority.",
    },
    "ta_cfg_hint_window": {
        "fa": "پس از ساخت درخواست پرداخت، مشتری این تعداد دقیقه فرصت پرداخت دارد.",
        "en": "Customers have this many minutes to pay after a payment request is created.",
    },
    "ta_cfg_hint_topup": {
        "fa": "دکمه‌های افزایش موجودی به تومان، به همان ترتیبی که وارد می‌کنی.",
        "en": "Suggested wallet top-ups in tomans, displayed in the order you enter them.",
    },
    "ta_cfg_hint_review": {
        "fa": "در حالت خودکار، فقط رسیدهای واجد شرایط سیاست ریسک خودکار تأیید می‌شوند.",
        "en": "Automatic review approves only receipts that qualify under the risk policy.",
    },
    "ta_cfg_hint_receipts": {
        "fa": "مدت نگهداری تصویر رسید در میرانا، برحسب روز.",
        "en": "How many days Mirana keeps receipt images.",
    },
    "ta_cfg_hint_join": {
        "fa": "مشتری برای ادامه باید عضو این کانال‌ها باشد. ربات باید بتواند عضویت را در هر "
        "کانال بررسی کند.",
        "en": "Customers must join these channels to continue. The bot must be able to check "
        "membership in each channel.",
    },
    "ta_cfg_hint_trial": {
        "fa": "یک پلن آزمایشی رایگان و فعال انتخاب کن. پلن باید مقصد فروش قابل استفاده داشته باشد.",
        "en": "Choose an active, free trial plan. It needs an available sales destination.",
    },
    "ta_cfg_hint_cool": {
        "fa": "حداقل فاصله بین دو درخواست آزمایشی برای یک مشتری.",
        "en": "Minimum time between trial requests from the same customer.",
    },
    "ta_cfg_hint_expiry": {
        "fa": "چند روز مانده به پایان اشتراک به مشتری هشدار داده شود. صفر یعنی خاموش.",
        "en": "Days before expiry to notify the customer. Zero turns this reminder off.",
    },
    "ta_cfg_hint_usage": {
        "fa": "هشدار مصرف وقتی فرستاده می‌شود که مصرف به این درصد از حجم اشتراک برسد.",
        "en": "Warn the customer when they use this percentage of their service quota.",
    },
    "ta_cfg_hint_alerts": {
        "fa": "شناسهٔ چت‌های خصوصی یا گروهی برای هشدار عملیاتی. مقصدهای تاپیک در «گزارش‌ها و "
        "پشتیبان» تنظیم می‌شوند.",
        "en": "Private or group chat IDs for operational alerts. Configure forum "
        "destinations under Reports and backups.",
    },
    "ta_cfg_hint_backups": {
        "fa": "مدت نگهداری نسخه‌های پشتیبان میرانا برحسب روز.",
        "en": "How many days Mirana retains backups.",
    },
    "ta_cfg_hint_maint": {
        "fa": "مشتری‌ها پیام نگهداری می‌بینند. منوی مدیریت برای مالک همچنان باز است.",
        "en": "Customers see the maintenance message. Owners keep access to administration.",
    },
    "ta_cfg_automatic_maintenance": {
        "fa": "نگهداری خودکار به‌دلیل وضعیت پنل اتصال فعال است.",
        "en": "Automatic maintenance is active due to the connection panel status.",
    },
    "ta_cfg_input_amounts": {
        "fa": "یک تا ده مبلغ به تومان همین‌جا بفرست. مبلغ‌ها را با فاصله یا خط جدید جدا "
        "کن.\nنمونه: ۵۰٬۰۰۰ ۱۰۰٬۰۰۰ ۲۰۰٬۰۰۰",
        "en": "Send one to ten amounts in tomans, separated by spaces or new "
        "lines.\nExample: 50,000 100,000 200,000",
    },
    "ta_cfg_input_channels": {
        "fa": "تا ده نام کاربری با @ یا شناسهٔ منفی کانال بفرست. با فاصله یا خط جدید جدا "
        "کن.\nنمونه: @ExampleChannel",
        "en": "Send up to ten @usernames or negative channel IDs, separated by spaces or new "
        "lines.\nExample: @ExampleChannel",
    },
    "ta_cfg_input_chats": {
        "fa": "تا ده شناسهٔ چت بفرست. شناسهٔ گروه منفی است. هر شناسه را با فاصله یا خط جدید جدا کن.",
        "en": "Send up to ten chat IDs, separated by spaces or new lines. Group IDs are negative.",
    },
    "ta_cfg_range": {
        "fa": "عدد بین {{ low }} تا {{ high }} را همین‌جا بفرست.",
        "en": "Send a number from {{ low }} to {{ high }} in this chat.",
    },
    "ta_cfg_plan_missing": {
        "fa": "پلن #{{ id }} در دسترس نیست",
        "en": "Plan #{{ id }} is unavailable",
    },
    "ta_cfg_no_trials": {
        "fa": "پلن آزمایشی رایگان و فعال با مقصد قابل استفاده پیدا نشد.",
        "en": "No active free trial plan has an available sales destination.",
    },
    "ta_cfg_topics": {"fa": "تاپیک‌های گزارش تلگرام", "en": "Telegram report topics"},
    "ta_cfg_topic_help": {
        "fa": "ربات را به گروه اضافه کن. برای پیدا کردن شناسهٔ گروه و تاپیک، در همان تاپیک "
        "/topic_id بزن. شناسهٔ تاپیک عمومی ۱ است.",
        "en": "Add the bot to the group. Run /topic_id in the target topic to get both IDs. "
        "General uses topic ID 1.",
    },
    "ta_cfg_topic_receipts": {"fa": "رسیدها", "en": "Receipts"},
    "ta_cfg_topic_sales": {"fa": "خرید و تمدید", "en": "Sales and renewals"},
    "ta_cfg_topic_errors": {"fa": "خطا و سلامت پنل", "en": "Errors and panel health"},
    "ta_cfg_topic_daily": {"fa": "خلاصهٔ روزانه", "en": "Daily summary"},
    "ta_cfg_topic_backups": {"fa": "نسخه‌های پشتیبان", "en": "Backups"},
    "ta_cfg_topic_hint_receipts": {
        "fa": "گزارش رسیدهای ثبت‌شده به این تاپیک می‌رود.",
        "en": "Reports of submitted receipts go to this topic.",
    },
    "ta_cfg_topic_hint_sales": {
        "fa": "گزارش خرید و تمدید موفق به این تاپیک می‌رود.",
        "en": "Successful purchase and renewal reports go to this topic.",
    },
    "ta_cfg_topic_hint_errors": {
        "fa": "گزارش خطاهای عملیاتی و وضعیت پنل به این تاپیک می‌رود.",
        "en": "Operational errors and panel status reports go to this topic.",
    },
    "ta_cfg_topic_hint_daily": {
        "fa": "خلاصهٔ فعالیت روزانهٔ ربات به این تاپیک می‌رود.",
        "en": "The bot sends its daily activity summary to this topic.",
    },
    "ta_cfg_topic_hint_backups": {
        "fa": "نسخهٔ پشتیبان رمزگذاری‌شدهٔ همین ربات به این تاپیک می‌رود.",
        "en": "This bot’s encrypted backups go to this topic.",
    },
    "ta_cfg_destination": {"fa": "✏️ تنظیم مقصد", "en": "✏️ Set destination"},
    "ta_cfg_topic_input": {
        "fa": "اول شناسهٔ گروه و بعد شناسهٔ تاپیک را با فاصله بفرست.\nنمونه: ‎-1001234567890 42‎",
        "en": "Send the group ID, a space, then the topic ID.\nExample: -1001234567890 42",
    },
    "ta_cfg_topic_test": {"fa": "🧪 ارسال پیام آزمایشی", "en": "🧪 Send a test message"},
    "ta_cfg_topic_queued": {
        "fa": "پیام آزمایشی برای مقصد ذخیره‌شده در صف ارسال است.",
        "en": "A test message to the saved destination is queued.",
    },
    "ta_owner_entry": {"fa": "🛠 مدیریت ربات", "en": "🛠 Manage the bot"},
    "ta_group_sales": {"fa": "کاربران و فروش", "en": "Customers and sales"},
    "ta_group_catalog": {"fa": "پلن‌ها و اتصال‌ها", "en": "Plans and connections"},
    "ta_group_bot": {"fa": "ربات و محتوا", "en": "Bot and content"},
    "ta_group_system": {"fa": "تنظیمات و سیستم", "en": "Settings and system"},
    "ta_group_host": {"fa": "🛡 سیستم و دسترسی", "en": "🛡 System and access"},
    "ta_settings": {"fa": "⚙️ تنظیمات ربات", "en": "⚙️ Bot settings"},
    "ta_admin_settings": {"fa": "👤 حساب‌های ادمین", "en": "👤 Administrator accounts"},
    "ta_admin_role": {"fa": "نقش: {{ role }}", "en": "Role: {{ role }}"},
    "ta_admin_linked": {"fa": "حساب تلگرام متصل است.", "en": "Telegram is linked."},
    "ta_admin_unlinked": {"fa": "تلگرام متصل نشده است.", "en": "Telegram is unlinked."},
    "ta_web_panel": {"fa": "🌐 پنل وب", "en": "🌐 Web dashboard"},
    "ta_open_web_panel": {"fa": "باز کردن پنل وب", "en": "Open web dashboard"},
    "ta_open_full_panel": {"fa": "🌐 پنل کامل مدیریت", "en": "🌐 Full dashboard"},
    "ta_open_access_setup": {
        "fa": "ورود به مدیریت در تلگرام",
        "en": "Set up Telegram admin access",
    },
    "ta_web_tunnel": {
        "fa": "پنل خصوصی است. روی سرور miranabot web-setup را اجرا کنید "
        "و از بخش آدرس و اتصال، راهنمای تونل SSH را ببینید.",
        "en": "The dashboard is private. Run miranabot web-setup on the server and choose "
        "Address and connection for SSH tunnel instructions.",
    },
    "ta_updates": {"fa": "🔄 به‌روزرسانی میرانا", "en": "🔄 Mirana updates"},
    "ta_updates_setup": {
        "fa": "برای فعال‌سازی، روی سرور miranabot updates را اجرا کنید "
        "و دسترسی به‌روزرسانی تلگرام را روشن کنید.",
        "en": "Run miranabot updates on the server and enable Telegram update access.",
    },
    "ta_updates_current": {
        "fa": "نسخهٔ نصب‌شده: {{ version }}",
        "en": "Installed version: {{ version }}",
    },
    "ta_updates_available": {
        "fa": "نسخهٔ جدید: {{ version }}",
        "en": "Available version: {{ version }}",
    },
    "ta_updates_current_latest": {"fa": "میرانا به‌روز است.", "en": "Mirana is up to date."},
    "ta_updates_unchecked": {
        "fa": "هنوز وجود نسخهٔ جدید بررسی نشده است.",
        "en": "New releases have not been checked yet.",
    },
    "ta_updates_queued": {
        "fa": "درخواست ثبت شد. سرور تا حدود یک دقیقه آن را بررسی می‌کند.",
        "en": "Update requested. The server will check it within about a minute.",
    },
    "ta_updates_running": {
        "fa": "به‌روزرسانی در حال اجراست. ممکن است ربات برای مدت کوتاهی در دسترس نباشد.",
        "en": "Update in progress. The bot may be briefly unavailable.",
    },
    "ta_updates_failed": {
        "fa": "آخرین بررسی یا نصب ناموفق بود. جزئیات را در ترمینال سرور ببینید.",
        "en": "The last check or installation failed. See the server terminal for details.",
    },
    "ta_updates_confirm": {
        "fa": "نسخهٔ {{ version }} با پشتیبان‌گیری و بررسی سلامت نصب شود؟",
        "en": "Install {{ version }} with a backup and health checks?",
    },
    "ta_updates_install": {"fa": "نصب نسخهٔ جدید", "en": "Install update"},
    "ta_refresh": {"fa": "تازه‌سازی وضعیت", "en": "Refresh status"},
    "ta_default_language": {"fa": "زبان پیش‌فرض کاربران", "en": "Default customer language"},
    "ta_currency": {"fa": "واحد نمایش مبلغ", "en": "Display currency"},
    "ta_payment_window": {"fa": "مهلت پرداخت (دقیقه)", "en": "Payment window (minutes)"},
    "ta_expiry_days": {"fa": "هشدار انقضا (روز)", "en": "Expiry reminder (days)"},
    "ta_traffic_percent": {"fa": "هشدار مصرف (درصد)", "en": "Usage reminder (percent)"},
    "ta_setting_fa": {"fa": "فارسی", "en": "Persian"},
    "ta_setting_en": {"fa": "انگلیسی", "en": "English"},
    "ta_setting_toman": {"fa": "تومان", "en": "Toman"},
    "ta_setting_rial": {"fa": "ریال", "en": "Rial"},
    "ta_plan_button_style": {"fa": "نمایش دکمهٔ خرید پلن", "en": "Plan button format"},
    "ta_setting_name": {"fa": "نام و قیمت", "en": "Name and price"},
    "ta_setting_details": {"fa": "حجم، مدت و قیمت", "en": "Data, duration and price"},
    "ta_setting_both": {"fa": "نام، حجم، مدت و قیمت", "en": "Name, data, duration and price"},
    "ta_setting_current": {"fa": "مقدار فعلی: {{ value }}", "en": "Current value: {{ value }}"},
    "ta_setting_change": {
        "fa": "«{{ title }}» به «{{ value }}» تغییر کند؟",
        "en": "Change {{ title }} to {{ value }}?",
    },
    "ta_title": {"fa": "مدیریت میرانا", "en": "Mirana admin"},
    "ta_home": {"fa": "پنل مدیریت", "en": "Admin home"},
    "ta_private": {
        "fa": "پنل مدیریت در گفت‌وگوی خصوصی ربات باز می‌شود.",
        "en": "Open the admin panel in the bot’s private chat.",
    },
    "ta_topic_coordinates": {
        "fa": "شناسهٔ گروه: {{ chat_id }}\nشناسهٔ تاپیک: {{ topic_id }}",
        "en": "Group ID: {{ chat_id }}\nTopic ID: {{ topic_id }}",
    },
    "ta_open": {"fa": "باز کردن در پیوی", "en": "Open private chat"},
    "ta_locked": {
        "fa": "از «مدیریت در تلگرام» در منوی پنل وب، کد یک‌بارمصرف بگیرید "
        "و دستور آن را اینجا بفرستید.",
        "en": "In the web panel, open Telegram administration and send the one-time command here.",
    },
    "ta_invalid": {
        "fa": "کد معتبر نیست یا مهلت آن گذشته است. از بخش امنیت پنل وب کد تازه بگیرید.",
        "en": "The code is invalid or expired. Get a fresh code from web account security.",
    },
    "ta_stale": {
        "fa": "این دکمه منقضی شده است. پنل را دوباره باز کنید.",
        "en": "This button has expired. Open the panel again.",
    },
    "ta_permission_denied": {
        "fa": "حساب شما اجازهٔ انجام این عملیات را ندارد.",
        "en": "Your account does not have permission for this action.",
    },
    "ta_failed": {
        "fa": "عملیات انجام نشد. وضعیت را بررسی کنید و دوباره تلاش کنید.",
        "en": "The operation did not go through. Check its status and try again.",
    },
    "ta_expiry": {"fa": "مهلت دسترسی تا {{ time }}", "en": "Access expires {{ time }}"},
    "ta_owner_access_active": {
        "fa": "دسترسی مالک در این گفت‌وگو تا زمان لغو فعال است.",
        "en": "Owner access in this chat stays active until revoked.",
    },
    "ta_link_delivery": {"fa": "نوع لینک اتصال", "en": "Connection link format"},
    "ta_setting_subscription": {"fa": "لینک اشتراک", "en": "Subscription link"},
    "ta_setting_config": {"fa": "فقط لینک تکی کانفیگ", "en": "Single config link only"},
    "ta_metrics": {
        "fa": "کاربران {{ users }}  ·  سرویس فعال {{ services }}\n"
        "رسید در انتظار {{ receipts }}  ·  کار ناموفق {{ jobs }}",
        "en": "Users {{ users }}  ·  Active services {{ services }}\n"
        "Pending receipts {{ receipts }}  ·  Failed jobs {{ jobs }}",
    },
    "ta_plans": {"fa": "پلن‌ها", "en": "Plans"},
    "ta_plan_edit_price": {"fa": "تغییر قیمت", "en": "Change price"},
    "ta_plan_price_prompt": {
        "fa": "مبلغ را به تومان بفرستید. نمونه:\n/admin_text ۵۰٬۰۰۰",
        "en": "Send the amount in tomans. Example:\n/admin_text 50,000",
    },
    "ta_plan_price_invalid": {
        "fa": "مبلغ تومان را با حداکثر یک رقم اعشار وارد کنید.",
        "en": "Enter the toman amount with at most one decimal digit.",
    },
    "ta_plan_trial_price": {
        "fa": "قیمت پلن آزمایشی باید صفر تومان باشد.",
        "en": "A trial plan must cost zero tomans.",
    },
    "ta_plan_price_confirm": {
        "fa": "قیمت «{{ name }}» برای سفارش‌های بعدی به {{ price }} تغییر کند؟",
        "en": "Set the price of {{ name }} to {{ price }} for new orders?",
    },
    "ta_panels": {"fa": "پنل‌های اتصال", "en": "Connection panels"},
    "ta_panel_scanned": {"fa": "آخرین همگام‌سازی {{ date }}", "en": "Last synced {{ date }}"},
    "ta_panel_subscription_missing": {
        "fa": "نشانی پایهٔ اشتراک ثبت نشده. آن را در پنل وب وارد کنید "
        "تا اینباند برای فروش آماده شود.",
        "en": "Set the subscription base URL in the web dashboard to prepare this panel for sales.",
    },
    "ta_panel_sync": {"fa": "همگام‌سازی اینباندها", "en": "Sync inbounds"},
    "ta_panel_sync_confirm": {
        "fa": "فهرست اینباندهای «{{ name }}» همگام شود؟",
        "en": "Sync the inbound list for {{ name }}?",
    },
    "ta_services": {"fa": "سرویس‌ها", "en": "Services"},
    "ta_service_name": {"fa": "سرویس #{{ id }}", "en": "Service #{{ id }}"},
    "ta_service_expires": {"fa": "انقضا {{ date }}", "en": "Expires {{ date }}"},
    "ta_service_quota": {"fa": "حجم {{ quota }} گیگابایت", "en": "Quota {{ quota }} GB"},
    "ta_user_assign_service": {"fa": "➕ اتصال کانفیگ به کاربر", "en": "➕ Link config to user"},
    "ta_assign_prompt": {
        "fa": "لینک کانفیگ (vless://)، UUID یا لینک اشتراک را بفرستید تا به {{ user }} وصل شود.",
        "en": "Send the vless:// link, UUID, or subscription URL to attach to {{ user }}.",
    },
    "ta_assign_done": {
        "fa": "✅ سرویس #{{ id }} به کاربر متصل و پیام تحویل برایش ارسال شد.",
        "en": "✅ Service #{{ id }} was linked and sent to the user.",
    },
    "ta_assign_failed": {
        "fa": "❌ اتصال انجام نشد: کانفیگ پیدا نشد یا به کاربر دیگری متصل است.",
        "en": "❌ Could not attach: configuration was not found or belongs to another user.",
    },
    "ta_service_delete": {"fa": "🗑 حذف سرویس", "en": "🗑 Delete service"},
    "ta_service_delete_confirm": {
        "fa": "آیا از حذف سرویس #{{ id }} از پنل و ربات مطمئن هستید؟",
        "en": "Delete service #{{ id }} from both the panel and bot?",
    },
    "ta_unknown": {"fa": "وضعیت نامشخص", "en": "Unknown status"},
    "ta_menu": {"fa": "دکمه‌های منو", "en": "Menu buttons"},
    "ta_texts": {"fa": "متن‌های ربات", "en": "Bot messages"},
    "ta_users": {"fa": "کاربران", "en": "Users"},
    "ta_orders": {"fa": "سفارش‌ها", "en": "Orders"},
    "ta_payments": {"fa": "رسیدهای در انتظار", "en": "Pending receipts"},
    "ta_jobs": {"fa": "صف عملیات", "en": "Job queue"},
    "ta_maintenance": {"fa": "حالت نگهداری", "en": "Maintenance"},
    "ta_logout": {"fa": "پایان دسترسی", "en": "End access"},
    "ta_logged_out": {
        "fa": "دسترسی مدیریت در تلگرام پایان یافت.",
        "en": "Telegram admin access ended.",
    },
    "ta_empty": {"fa": "موردی در این صفحه نیست.", "en": "Nothing on this page."},
    "ta_page": {"fa": "صفحهٔ {{ page }}", "en": "Page {{ page }}"},
    "ta_prev": {"fa": "‹ قبلی", "en": "‹ Previous"},
    "ta_next": {"fa": "بعدی ›", "en": "Next ›"},
    "ta_back": {"fa": "برگشت", "en": "Back"},
    "ta_enabled": {"fa": "فعال", "en": "Enabled"},
    "ta_disabled": {"fa": "غیرفعال", "en": "Disabled"},
    "ta_blocked": {"fa": "مسدود", "en": "Blocked"},
    "ta_enable": {"fa": "فعال‌کردن", "en": "Enable"},
    "ta_disable": {"fa": "غیرفعال‌کردن", "en": "Disable"},
    "ta_block": {"fa": "مسدودکردن", "en": "Block"},
    "ta_unblock": {"fa": "رفع مسدودی", "en": "Unblock"},
    "ta_amount": {"fa": "{{ amount }} ریال", "en": "{{ amount }} Rial"},
    "ta_confirm": {"fa": "تأیید و اعمال", "en": "Confirm change"},
    "ta_cancel": {"fa": "انصراف", "en": "Cancel"},
    "ta_propose": {"fa": "{{ action }} · {{ name }}", "en": "{{ action }} · {{ name }}"},
    "ta_saved": {"fa": "تغییر ثبت شد.", "en": "Change saved."},
    "ta_welcome": {"fa": "خوشامدگویی", "en": "Welcome"},
    "ta_rules": {"fa": "قوانین", "en": "Rules"},
    "ta_guide": {"fa": "راهنمای سرویس", "en": "Service guide"},
    "ta_connection_guide": {"fa": "راهنمای اتصال", "en": "Connection guide"},
    "ta_text_maintenance": {"fa": "پیام نگهداری", "en": "Maintenance message"},
    "ta_fa": {"fa": "فارسی", "en": "Persian"},
    "ta_en": {"fa": "انگلیسی", "en": "English"},
    "ta_edit": {"fa": "ویرایش متن", "en": "Edit message"},
    "ta_enter_text": {
        "fa": "در پیام بعدی دستور /admin_text و سپس متن جدید را وارد کنید.",
        "en": "Send /admin_text followed by the new message.",
    },
    "ta_text_invalid": {
        "fa": "متن باید ۱ تا ۴۰۹۶ نویسه داشته باشد.",
        "en": "Enter a message between 1 and 4,096 characters.",
    },
    "ta_preview_truncated": {
        "fa": "… (پیش‌نمایش کوتاه شده است.)",
        "en": "… (Preview shortened.)",
    },
    "ta_open_payment": {
        "fa": "مشاهدهٔ تصویر رسید",
        "en": "View receipt image",
    },
    "ta_approve": {"fa": "تأیید رسید", "en": "Approve receipt"},
    "ta_reject": {"fa": "رد رسید", "en": "Reject receipt"},
    "ta_review_result": {
        "fa": "رسید #{{ id }} · {{ state }}",
        "en": "Receipt #{{ id }} · {{ state }}",
    },
    "ta_retry": {"fa": "تلاش دوباره", "en": "Retry job"},
    "ta_rate": {"fa": "چند ثانیه صبر کنید.", "en": "Wait a few seconds."},
    "ta_job_pending": {"fa": "در صف", "en": "Queued"},
    "ta_job_running": {"fa": "در حال اجرا", "en": "Running"},
    "ta_job_completed": {"fa": "انجام‌شده", "en": "Completed"},
    "ta_job_dead_letter": {"fa": "ناموفق", "en": "Failed"},
}
