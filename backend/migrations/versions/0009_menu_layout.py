"""Add editable Telegram button rows and refresh untouched stock copy."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_menu_layout"
down_revision: str | Sequence[str] | None = "0008_operations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_ORDER = "buy,my_services,wallet,profile,language,support,rules,guide,trial"
_TEMPLATE_ORDER = "buy,my_services,wallet,guide,support,trial,profile,language,rules"
_TEMPLATE_PAIRS = "wallet,support,language"

_COPY = {
    "welcome": {
        "fa": (
            "خوش آمدید.",
            "به میرانا خوش آمدید!\n"
            "از اینجا می\u200cتوانید اشتراک بگیرید یا سرویس\u200cهایتان را مدیریت "
            "کنید.",
        ),
        "en": (
            "Welcome.",
            "Welcome to Mirana!\nBuy a subscription or manage your existing services here.",
        ),
    },
    "guide": {
        "fa": (
            "راهنمای اتصال به\u200cزودی اضافه می\u200cشود.",
            "در «سرویس\u200cهای من»، سرویس دلخواه را باز کنید. لینک اشتراک را در "
            "برنامهٔ اتصال وارد کنید یا کد QR را اسکن کنید. سپس فهرست اتصال\u200cها "
            "را در برنامه به\u200cروزرسانی کنید.",
        ),
        "en": (
            "The connection guide will be added soon.",
            "Open your subscription under My services. Paste its link into your VPN "
            "app or scan the QR code, then refresh your connections.",
        ),
    },
    "choose_plan": {
        "fa": (
            "پلن موردنظرتان را انتخاب کنید.",
            "خرید اشتراک\nپلن دلخواهتان را انتخاب کنید. مدت، حجم و قیمت روی هر دکمه آمده است.",
        ),
        "en": (
            "Choose a plan.",
            "Buy a subscription\nChoose a plan by duration, data allowance and price.",
        ),
    },
    "plan_choice": {
        "fa": (
            "{{ name }} · {{ days }} روز · {{ price }}",
            "{{ days }} روز · {{ quota }} · {{ price }} | {{ name }}",
        ),
        "en": (
            "{{ name }} · {{ days }} days · {{ price }}",
            "{{ days }} days · {{ quota }} · {{ price }} | {{ name }}",
        ),
    },
    "order_quote": {
        "fa": (
            "سفارش #{{ id }} · {{ operation }}\n"
            "{{ plan }} · {{ location }}\n"
            "{{ days }} روز · {{ quota }}\n"
            "مبلغ {{ price }}\n"
            "وضعیت {{ status }}",
            "خلاصهٔ سفارش #{{ id }} · {{ operation }}\n"
            "\n"
            "{{ plan }} · {{ location }}\n"
            "{{ days }} روز · {{ quota }}\n"
            "مبلغ پرداخت: {{ price }}\n"
            "{{ status }}",
        ),
        "en": (
            "Order #{{ id }} · {{ operation }}\n"
            "{{ plan }} · {{ location }}\n"
            "{{ days }} days · {{ quota }}\n"
            "Total {{ price }}\n"
            "{{ status }}",
            "Order summary #{{ id }} · {{ operation }}\n"
            "\n"
            "{{ plan }} · {{ location }}\n"
            "{{ days }} days · {{ quota }}\n"
            "Total: {{ price }}\n"
            "{{ status }}",
        ),
    },
    "services_empty": {
        "fa": (
            "هنوز سرویسی ندارید.",
            "هنوز اشتراکی ندارید. بعد از خرید، لینک اتصال و تمدید از همین\u200cجا در دسترس است.",
        ),
        "en": (
            "You have no services yet.",
            "You have no subscriptions yet. After purchase, find your link and renew here.",
        ),
    },
    "service_summary": {
        "fa": (
            "اشتراک #{{ id }} · {{ plan }}\n"
            "لوکیشن {{ location }}\n"
            "وضعیت {{ status }}\n"
            "انقضا {{ expires }}\n"
            "مصرف {{ used }} از {{ total }}",
            "#{{ id }} · {{ plan }}\n"
            "{{ status }} · {{ location }}\n"
            "\n"
            "حجم باقی\u200cمانده: {{ remaining }}\n"
            "انقضا: {{ expires }}\n"
            "مصرف: {{ used }} از {{ total }}",
        ),
        "en": (
            "Subscription #{{ id }} · {{ plan }}\n"
            "Location {{ location }}\n"
            "Status {{ status }}\n"
            "Expiry {{ expires }}\n"
            "Usage {{ used }} of {{ total }}",
            "#{{ id }} · {{ plan }}\n"
            "{{ status }} · {{ location }}\n"
            "\n"
            "Data left: {{ remaining }}\n"
            "Expires: {{ expires }}\n"
            "Usage: {{ used }} of {{ total }}",
        ),
    },
    "show_qr": {"fa": ("لینک و کد QR", "کد اتصال QR"), "en": ("Link and QR code", "Connection QR")},
}


def _layout(source: str, target: str, pairs: str) -> None:
    op.execute(
        sa.text("""
            WITH stock_root AS (
                SELECT root.id
                FROM menu_nodes AS root
                JOIN menu_nodes AS child ON child.parent_id = root.id
                WHERE root.key = 'main' AND root.parent_id IS NULL
                GROUP BY root.id
                HAVING CAST(array_agg(child.key ORDER BY child.sort, child.id) AS text[])
                    = string_to_array(:source, ',')
                    AND array_agg(child.sort ORDER BY child.sort, child.id)
                    = ARRAY[1, 2, 3, 4, 5, 6, 7, 8, 9]
            )
            UPDATE menu_nodes AS node
            SET sort = array_position(string_to_array(:target, ','), CAST(node.key AS text)),
                same_row = node.key = ANY(string_to_array(:pairs, ','))
            FROM stock_root
            WHERE node.parent_id = stock_root.id
        """).bindparams(source=source, target=target, pairs=pairs)
    )


def _copy(*, reverse: bool = False) -> None:
    for key, languages in _COPY.items():
        for lang, (old, new) in languages.items():
            if reverse:
                old, new = new, old
            op.execute(
                sa.text("""
                    UPDATE texts SET value = :new
                    WHERE key = :key AND lang = :lang AND updated_by IS NULL AND value = :old
                """).bindparams(key=key, lang=lang, old=old, new=new)
            )


def upgrade() -> None:
    op.add_column(
        "menu_nodes", sa.Column("same_row", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    _layout(_LEGACY_ORDER, _TEMPLATE_ORDER, _TEMPLATE_PAIRS)
    _copy()


def downgrade() -> None:
    _copy(reverse=True)
    _layout(_TEMPLATE_ORDER, _LEGACY_ORDER, "")
    op.drop_column("menu_nodes", "same_row")
