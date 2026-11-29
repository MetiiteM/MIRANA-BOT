"""Refresh the installed storefront defaults while preserving edited texts."""

import sqlalchemy as sa
from alembic import op

revision = "0016_retail_copy"
down_revision = "0015_inbound_ports"
branch_labels = None
depends_on = None

COPIES = (
    ("quantity_gib", "fa", "{{ amount }} گیبی‌بایت", "{{ amount }} گیگابایت"),
    ("quantity_gib", "en", "{{ amount }} GiB", "{{ amount }} GB"),
    ("ta_service_quota", "fa", "حجم {{ quota }} گیبی‌بایت", "حجم {{ quota }} گیگابایت"),
    ("ta_service_quota", "en", "Quota {{ quota }} GiB", "Quota {{ quota }} GB"),
    (
        "choose_plan",
        "fa",
        "🛒 خرید اشتراک\n\nمدت، حجم و قیمت پلن‌ها را روی دکمه‌ها ببینید و یکی را انتخاب کنید.",
        "🛒 خرید اشتراک\n\nبرای دیدن جزئیات و انتخاب موقعیت، یک پلن را بزنید.",
    ),
    (
        "choose_plan",
        "en",
        "🛒 Buy a subscription\n\nCompare duration, data, and price on the buttons below.",
        "🛒 Buy a subscription\n\nChoose a plan to see its details and available locations.",
    ),
)


def _apply(reverse: bool) -> None:
    for key, lang, old, new in COPIES:
        source, target = (new, old) if reverse else (old, new)
        op.execute(
            sa.text(
                "UPDATE texts SET value = :target "
                "WHERE key = :key AND lang = :lang AND value = :source AND updated_by IS NULL"
            ).bindparams(key=key, lang=lang, source=source, target=target)
        )


def upgrade() -> None:
    _apply(False)


def downgrade() -> None:
    _apply(True)
