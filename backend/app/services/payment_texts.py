PAYMENT_TEXTS = {
    "pay_card": {"fa": "کارت‌به‌کارت", "en": "Card transfer"},
    "pay_wallet": {"fa": "پرداخت از کیف پول", "en": "Pay from wallet"},
    "payment_resume_order": {"fa": "باز کردن همان سفارش", "en": "Open this order"},
    "wallet_summary": {
        "fa": "💰 کیف پول\n\nموجودی قابل استفاده: {{ amount }}\n\n"
        "از اینجا موجودی‌تان را افزایش دهید یا پرداخت‌های قبلی را ببینید.",
        "en": "💰 Wallet\n\nAvailable balance: {{ amount }}\n\n"
        "Top up your wallet or view earlier payments here.",
    },
    "wallet_topup": {"fa": "افزایش موجودی", "en": "Top up wallet"},
    "wallet_history": {"fa": "تاریخچهٔ کیف پول", "en": "Wallet history"},
    "wallet_history_list": {
        "fa": "📒 تاریخچهٔ کیف پول\n\n{{ entries }}",
        "en": "📒 Wallet history\n\n{{ entries }}",
    },
    "wallet_history_empty": {
        "fa": "📒 تاریخچهٔ کیف پول\n\nبعد از شارژ یا خرید از کیف پول، تراکنش‌ها را اینجا می‌بینید.",
        "en": "📒 Wallet history\n\nYour top-ups and wallet purchases will appear here.",
    },
    "wallet_entry": {
        "fa": "{{ date }} · {{ reason }} · {{ amount }}\nمانده {{ balance }}",
        "en": "{{ date }} · {{ reason }} · {{ amount }}\nBalance {{ balance }}",
    },
    "wallet_reason_topup": {"fa": "شارژ کیف پول", "en": "Top-up"},
    "wallet_reason_purchase": {"fa": "خرید", "en": "Purchase"},
    "wallet_reason_refund": {"fa": "بازگشت وجه", "en": "Refund"},
    "wallet_reason_other": {"fa": "تراکنش کیف پول", "en": "Wallet transaction"},
    "wallet_insufficient": {
        "fa": "💰 موجودی کافی نیست\n\nکیف پول را شارژ کنید و دوباره به سفارش برگردید.",
        "en": "💰 Insufficient balance\n\nTop up your wallet, then return to your order.",
    },
    "wallet_mismatch_notice": {
        "fa": "ماندهٔ ثبت‌شدهٔ {{ count }} کیف پول با دفترکل تفاوت دارد. گزارش رسیدگی را بررسی کنید.",
        "en": "{{ count }} wallet balances differ from the ledger. Check the audit log.",
    },
    "wallet_confirm": {
        "fa": "💰 تأیید پرداخت از کیف پول\n\nشمارهٔ سفارش: {{ order }}\n"
        "مبلغ: {{ amount }}\n\nبا «تأیید»، مبلغ از موجودی کیف پول کسر می‌شود.",
        "en": "💰 Confirm wallet payment\n\nOrder: #{{ order }}\n"
        "Amount: {{ amount }}\n\nConfirm to pay from your wallet balance.",
    },
    "wallet_confirm_funded": {
        "fa": "{{ summary }}\n\nموجودی فعلی: {{ balance }}\nمانده پس از پرداخت: {{ result }}",
        "en": "{{ summary }}\n\nBalance: {{ balance }}\nAfter payment: {{ result }}",
    },
    "wallet_confirm_short": {
        "fa": "💰 موجودی کافی نیست\n\nمبلغ سفارش: {{ amount }}\n"
        "موجودی فعلی: {{ balance }}\nکسری موجودی: {{ result }}",
        "en": "💰 Insufficient balance\n\nOrder amount: {{ amount }}\n"
        "Current balance: {{ balance }}\nShortfall: {{ result }}",
    },
    "wallet_pay_done": {
        "fa": "✅ سفارش {{ order }} ثبت شد\n\nنتیجهٔ آماده‌سازی سرویس در همین چت به شما اعلام می‌شود.",
        "en": "✅ Order #{{ order }} placed\n\nWe'll let you know here when setup is finished.",
    },
    "topup_amount": {
        "fa": "➕ افزایش موجودی\n\nیک مبلغ را انتخاب کنید تا اطلاعات پرداخت نمایش داده شود.",
        "en": "➕ Top up wallet\n\nChoose an amount to see the payment details.",
    },
    "payment_open": {"fa": "پرداخت‌های در انتظار", "en": "Pending payments"},
    "payment_open_empty": {
        "fa": "💳 پرداخت‌های در انتظار\n\nفعلاً پرداختی برای ارسال رسید ندارید.",
        "en": "💳 Pending payments\n\nThere are no payments waiting for a receipt.",
    },
    "payment_item": {
        "fa": "پرداخت #{{ id }} · {{ amount }}",
        "en": "Payment #{{ id }} · {{ amount }}",
    },
    "payment_instructions": {
        "fa": "💳 کارت‌به‌کارت · پرداخت {{ id }}\n\n"
        "مبلغ دقیق واریز\n{{ amount }} ({{ toman }})\n\n"
        "شمارهٔ کارت مقصد\n{{ card }}\n{{ holder }} · {{ bank }}\n\n"
        "⏳ مهلت پرداخت: {{ deadline }}\n\n"
        "پس از واریز همین مبلغ، تصویر رسید را قبل از پایان مهلت در همین چت بفرستید.",
        "en": "💳 Card transfer · Payment #{{ id }}\n\n"
        "Exact amount\n{{ amount }} ({{ toman }})\n\n"
        "Destination card\n{{ card }}\n{{ holder }} · {{ bank }}\n\n"
        "⏳ Deadline: {{ deadline }}\n\n"
        "Transfer this exact amount and send the receipt image here before the deadline.",
    },
    "payment_waiting_review": {
        "fa": "🧾 رسید پرداخت {{ id }} ثبت شد\n\n"
        "در انتظار بررسی است. نتیجه را همین‌جا به شما می‌گوییم.",
        "en": "🧾 Receipt #{{ id }} received\n\nIt's waiting for review. We'll update you here.",
    },
    "payment_receipt_invalid": {
        "fa": "⚠️ رسید پذیرفته نشد\n\nمهلت پرداخت را بررسی کنید و یک تصویر واضح "
        "با فرمت JPEG، PNG یا WebP و حجم حداکثر ۵ مگابایت بفرستید.",
        "en": "⚠️ Receipt could not be accepted\n\nCheck the deadline and send a clear "
        "JPEG, PNG, or WebP image up to 5 MiB.",
    },
    "payment_notice_approved": {
        "fa": "✅ پرداخت {{ id }} تأیید شد\n\nمبلغ: {{ amount }}",
        "en": "✅ Payment #{{ id }} approved\n\nAmount: {{ amount }}",
    },
    "payment_receipt_restricted": {
        "fa": "پرداخت کارت‌به‌کارت برای این حساب موقتاً محدود شده است.",
        "en": "Card transfers are temporarily limited for this account.",
    },
    "payment_review_risk": {
        "fa": "ریسک {{ score }} از ۱۰۰ · مبلغ خوانده‌شده {{ amount }} · مقصد {{ card }}\n"
        "{{ flags }}",
        "en": "Risk {{ score }}/100 · OCR amount {{ amount }} · Destination {{ card }}\n"
        "{{ flags }}",
    },
    "payment_review_risk_item": {
        "fa": "{{ item }} · ریسک {{ score }}",
        "en": "{{ item }} · Risk {{ score }}",
    },
    "payment_notice_rejected": {
        "fa": "⚠️ رسید پرداخت {{ id }} تأیید نشد\n\nدلیل: {{ reason }}\n"
        "برای پیگیری، شمارهٔ پرداخت را برای پشتیبانی بفرستید.",
        "en": "⚠️ Receipt #{{ id }} was rejected\n\nReason: {{ reason }}\n"
        "Send the payment number to support if you need help.",
    },
    "payment_notice_expired": {
        "fa": "⏳ مهلت پرداخت {{ id }} تمام شد\n\n"
        "برای ادامه، پرداخت تازه‌ای بسازید. "
        "اگر قبلاً مبلغ را واریز کرده‌اید، با پشتیبانی تماس بگیرید.",
        "en": "⏳ Payment #{{ id }} expired\n\n"
        "Start a new payment to continue. "
        "If you've already transferred the money, contact support.",
    },
    "payment_review_caption": {
        "fa": "رسید پرداخت #{{ id }}\nمبلغ {{ amount }}\nچهار رقم آخر کارت مقصد {{ card }}\n"
        "سفارش {{ order }}\nمهلت {{ deadline }}\n"
        "پیش از تأیید، واریز را در گردش حساب مقصد بررسی کنید.",
        "en": "Receipt for payment #{{ id }}\nAmount {{ amount }}\n"
        "Destination card ending {{ card }}\nOrder {{ order }}\nDeadline {{ deadline }}\n"
        "Verify the transfer in the destination account before approving.",
    },
    "payment_review_approve": {"fa": "تأیید پرداخت", "en": "Approve payment"},
    "payment_review_reject": {"fa": "رد رسید", "en": "Reject receipt"},
    "payment_review_confirm": {
        "fa": "واریز پرداخت #{{ id }} به مبلغ {{ amount }} در گردش حساب مقصد بررسی و تأیید شد؟",
        "en": "Did you verify the {{ amount }} transfer for payment #{{ id }} "
        "in the destination account?",
    },
    "payment_review_reason": {
        "fa": "دلیل رد رسید را انتخاب کنید.",
        "en": "Choose a rejection reason.",
    },
    "payment_review_result": {
        "fa": "نتیجهٔ پرداخت #{{ id }} ثبت شد. {{ status }}",
        "en": "Payment #{{ id }} was reviewed. {{ status }}",
    },
    "payment_state_approved": {"fa": "تأیید شد", "en": "Approved"},
    "payment_state_auto_approved": {"fa": "خودکار تأیید شد", "en": "Automatically approved"},
    "payment_state_rejected": {"fa": "رد شد", "en": "Rejected"},
    "payment_reason_mismatch": {
        "fa": "مبلغ یا واریز مطابقت ندارد",
        "en": "Transfer or amount does not match",
    },
    "payment_reason_unreadable": {"fa": "رسید خوانا نیست", "en": "Receipt is unreadable"},
    "payment_reason_duplicate": {"fa": "رسید تکراری است", "en": "Receipt was already used"},
    "payment_reason_forged": {"fa": "جعل رسید تأیید شد", "en": "Receipt forgery confirmed"},
    "payment_reason_other": {"fa": "نیاز به پیگیری پشتیبانی", "en": "Contact support for details"},
    "payment_review_empty": {
        "fa": "رسیدی در صف بررسی نیست.",
        "en": "There are no receipts to review.",
    },
    "payment_review_queue": {"fa": "رسیدهای در انتظار بررسی", "en": "Pending receipts"},
}
