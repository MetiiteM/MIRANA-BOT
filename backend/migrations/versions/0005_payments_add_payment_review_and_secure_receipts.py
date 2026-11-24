"""Add payment review and secure receipts"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_payments"
down_revision: str | Sequence[str] | None = "0004_commerce"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("admins", sa.Column("telegram_id", sa.BigInteger(), nullable=True))
    op.add_column("admins", sa.Column("totp_last_counter", sa.BigInteger(), nullable=True))
    op.create_unique_constraint(op.f("uq_admins_telegram_id"), "admins", ["telegram_id"])
    op.add_column("payments", sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_payments_card_created", "payments", ["bank_card_id", "created_at"], unique=False
    )
    op.create_index(
        "uq_payments_reserved_amount",
        "payments",
        ["unique_amount"],
        unique=True,
        postgresql_where=sa.text(
            "provider = 'card_to_card' AND bank_card_id IS NOT NULL AND "
            "status IN ('pending', 'receipt_submitted', 'verifying', 'needs_review')"
        ),
    )
    op.add_column("receipts", sa.Column("image_enc", sa.LargeBinary(), nullable=True))
    op.create_index(
        "uq_receipts_private_sha256",
        "receipts",
        ["sha256"],
        unique=True,
        postgresql_where=sa.text("image_enc IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_receipts_private_sha256", table_name="receipts")
    op.drop_column("receipts", "image_enc")
    op.drop_index("uq_payments_reserved_amount", table_name="payments")
    op.drop_index("ix_payments_card_created", table_name="payments")
    op.drop_column("payments", "captured_at")
    op.drop_constraint(op.f("uq_admins_telegram_id"), "admins", type_="unique")
    op.drop_column("admins", "totp_last_counter")
    op.drop_column("admins", "telegram_id")
