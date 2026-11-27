"""Refresh untouched customer menu layouts and stock message copy."""

import sqlalchemy as sa
from alembic import op

revision = "0012_customer_menu"
down_revision = "0011_telegram_admin"
branch_labels = None
depends_on = None

OLD = "buy,my_services,wallet,guide,support,trial,profile,language,rules"
NEW = "buy,my_services,wallet,trial,support,guide,profile,rules,language"
OLD_PAIRS = "wallet,support,language"
NEW_PAIRS = "trial,guide,rules"

COPY = {
    "welcome": {
        "fa": (
            "به میرانا خوش آمدید!\nاز اینجا می‌توانید اشتراک بگیرید یا سرویس‌هایتان را مدیریت کنید.",
            "به میرانا خوش آمدید\n\nاشتراک بگیرید، وصل شوید یا سرویس‌تان را تمدید کنید.",
        ),
        "en": (
            "Welcome to Mirana!\nBuy a subscription or manage your existing services here.",
            "Welcome to Mirana\n\nBuy a subscription, get connected or renew your service.",
        ),
    },
    "choose_plan": {
        "fa": (
            "خرید اشتراک\nپلن دلخواهتان را انتخاب کنید. مدت، حجم و قیمت روی هر دکمه آمده است.",
            "خرید اشتراک\n\nپلن دلخواهتان را انتخاب کنید.",
        ),
        "en": (
            "Buy a subscription\nChoose a plan by duration, data allowance and price.",
            "Buy a subscription\n\nChoose your plan.",
        ),
    },
    "plan_choice": {
        "fa": (
            "{{ days }} روز · {{ quota }} · {{ price }} | {{ name }}",
            "{{ name }} · {{ days }} روز · {{ quota }} · {{ price }}",
        ),
        "en": (
            "{{ days }} days · {{ quota }} · {{ price }} | {{ name }}",
            "{{ name }} · {{ days }} days · {{ quota }} · {{ price }}",
        ),
    },
    "choose_location": {
        "fa": (
            "{{ name }}\n{{ description }}\n\nلوکیشن اشتراک را انتخاب کنید.",
            "{{ name }}\n{{ days }} روز · {{ quota }} · {{ price }}\n{{ description }}\n"
            "\nموقعیت سرور را انتخاب کنید.",
        ),
        "en": (
            "{{ name }}\n{{ description }}\n\nChoose the subscription location.",
            "{{ name }}\n{{ days }} days · {{ quota }} · {{ price }}\n{{ description }}\n"
            "\nChoose a server location.",
        ),
    },
    "wallet_summary": {
        "fa": ("موجودی کیف پول {{ amount }}", "کیف پول\n\nموجودی {{ amount }}"),
        "en": ("Wallet balance {{ amount }}", "Wallet\n\nBalance {{ amount }}"),
    },
}


def _layout(source: str, target: str, pairs: str, next_pairs: str) -> None:
    op.execute(
        sa.text("""
        WITH stock_root AS (
            SELECT root.id
            FROM menu_nodes AS root
            JOIN menu_nodes AS child ON child.parent_id = root.id
            WHERE root.key = 'main' AND root.parent_id IS NULL
            GROUP BY root.id
            HAVING string_agg(child.key, ',' ORDER BY child.sort, child.id) = :source
              AND array_agg(child.sort ORDER BY child.sort, child.id)
                    = ARRAY(SELECT generate_series(1, cardinality(string_to_array(:source, ','))))
              AND string_agg(child.key, ',' ORDER BY child.sort, child.id)
                    FILTER (WHERE child.same_row) = :pairs
        )
        UPDATE menu_nodes AS node
        SET sort = array_position(string_to_array(:target, ','), CAST(node.key AS text)),
            same_row = node.key = ANY(string_to_array(:next_pairs, ','))
        FROM stock_root WHERE node.parent_id = stock_root.id
    """).bindparams(source=source, target=target, pairs=pairs, next_pairs=next_pairs)
    )


def _copy(*, reverse: bool = False) -> None:
    for key, languages in COPY.items():
        for lang, (old, new) in languages.items():
            source, target = (new, old) if reverse else (old, new)
            op.execute(
                sa.text("""
                UPDATE texts SET value = :target
                WHERE key = :key AND lang = :lang AND updated_by IS NULL AND value = :source
            """).bindparams(key=key, lang=lang, source=source, target=target)
            )


def upgrade() -> None:
    _layout(OLD, NEW, OLD_PAIRS, NEW_PAIRS)
    _layout(f"{OLD},referral", f"{NEW},referral", OLD_PAIRS, f"{NEW_PAIRS},referral")
    _copy()


def downgrade() -> None:
    _layout(NEW, OLD, NEW_PAIRS, OLD_PAIRS)
    _layout(f"{NEW},referral", f"{OLD},referral", f"{NEW_PAIRS},referral", OLD_PAIRS)
    _copy(reverse=True)
