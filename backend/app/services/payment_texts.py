PAYMENT_TEXTS = {
    "pay_card": {"fa": "کارت‌به‌کارت", "en": "Card transfer"},
    "pay_wallet": {"fa": "پرداخت از کیف پول", "en": "Pay from wallet"},
    "wallet_summary": {
        "fa": "کیف پول\n\nموجودی {{ amount }}",
        "en": "Wallet\n\nBalance {{ amount }}",
    },
    "wallet_topup": {"fa": "افزایش موجودی", "en": "Top up wallet"},
    "wallet_history": {"fa": "تاریخچهٔ کیف پول", "en": "Wallet history"},
    "wallet_history_list": {
        "fa": "تاریخچهٔ کیف پول\n\n{{ entries }}",
        "en": "Wallet history\n\n{{ entries }}",
    },
    "wallet_history_empty": {
        "fa": "هنوز تراکنشی ثبت نشده است.",
        "en": "No wallet transactions yet.",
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
        "fa": "موجودی کیف پول کافی نیست.",
        "en": "Your wallet balance is too low.",
    },
    "wallet_mismatch_notice": {
        "fa": "ماندهٔ ثبت‌شدهٔ {{ count }} کیف پول با دفترکل تفاوت دارد. گزارش رسیدگی را بررسی کنید.",
        "en": "{{ count }} wallet balances differ from the ledger. Check the audit log.",
    },
    "wallet_confirm": {
        "fa": "برای سفارش #{{ order }} مبلغ {{ amount }} از کیف پول کسر شود؟",
        "en": "Pay {{ amount }} from your wallet for order #{{ order }}?",
    },
    "wallet_pay_done": {
        "fa": "پرداخت سفارش #{{ order }} از کیف پول ثبت شد.",
        "en": "Wallet payment for order #{{ order }} confirmed.",
    },
    "topup_amount": {
        "fa": "مبلغ شارژ کیف پول را انتخاب کنید.",
        "en": "Choose a wallet top-up amount.",
    },
    "payment_open": {"fa": "پرداخت‌های در انتظار", "en": "Pending payments"},
    "payment_open_empty": {
        "fa": "پرداختی در انتظار ندارید.",
        "en": "You have no pending payments.",
    },
    "payment_item": {
        "fa": "پرداخت #{{ id }} · {{ amount }}",
        "en": "Payment #{{ id }} · {{ amount }}",
    },
    "payment_instructions": {
        "fa": "پرداخت #{{ id }}\nمبلغ دقیق {{ amount }} ({{ toman }})\nکارت {{ card }}\n"
        "{{ holder }} · {{ bank }}\nمهلت {{ deadline }}\n\n"
        "همین مبلغ را انتقال دهید و تصویر رسید را در همین گفتگو بفرستید.",
        "en": "Payment #{{ id }}\nExact amount {{ amount }} ({{ toman }})\nCard {{ card }}\n"
        "{{ holder }} · {{ bank }}\nDeadline {{ deadline }}\n\n"
        "Transfer this exact amount and send the receipt image in this chat.",
    },
    "payment_waiting_review": {
        "fa": "رسید پرداخت #{{ id }} ثبت شد و در انتظار بررسی است.",
        "en": "Receipt for payment #{{ id }} is waiting for review.",
    },
    "payment_receipt_invalid": {
        "fa": "رسید پذیرفته نشد. تصویر JPEG، PNG یا WebP تا ۵ مگابایت و مهلت پرداخت را بررسی کنید.",
        "en": "Receipt could not be accepted. Check the deadline and use "
        "a JPEG, PNG or WebP up to 5 MiB.",
    },
    "payment_notice_approved": {
        "fa": "پرداخت #{{ id }} به مبلغ {{ amount }} تأیید شد.",
        "en": "Payment #{{ id }} of {{ amount }} was approved.",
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
        "fa": "رسید پرداخت #{{ id }} رد شد. دلیل {{ reason }}",
        "en": "Receipt for payment #{{ id }} was rejected. Reason {{ reason }}",
    },
    "payment_notice_expired": {
        "fa": "مهلت پرداخت #{{ id }} تمام شد.",
        "en": "Payment #{{ id }} expired.",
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
