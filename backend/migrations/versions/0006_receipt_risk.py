"""Add receipt verification evidence and abuse limits"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_receipt_risk"
down_revision: str | Sequence[str] | None = "0005_payments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("receipts", sa.Column("tracking_digest", sa.String(length=64), nullable=True))
    op.add_column("receipts", sa.Column("observed_amount", sa.BigInteger(), nullable=True))
    op.add_column(
        "receipts", sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "receipts",
        sa.Column(
            "source_signals",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_receipts_tracking_digest"), "receipts", ["tracking_digest"], unique=False
    )
    op.create_index(
        "ix_receipts_transfer_amount_time",
        "receipts",
        ["observed_amount", "transferred_at"],
        unique=False,
    )
    op.create_index(
        "uq_receipts_auto_tracking",
        "receipts",
        ["tracking_digest"],
        unique=True,
        postgresql_where=sa.text("verdict = 'auto_approved' AND tracking_digest IS NOT NULL"),
    )
    op.add_column(
        "users",
        sa.Column("receipt_strikes", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "users", sa.Column("receipt_restricted_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_users_receipt_strikes_nonnegative"), "users", "receipt_strikes >= 0"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_receipt_strikes_nonnegative"), "users", type_="check")
    op.drop_column("users", "receipt_restricted_until")
    op.drop_column("users", "receipt_strikes")
    op.drop_index("uq_receipts_auto_tracking", table_name="receipts")
    op.drop_index("ix_receipts_transfer_amount_time", table_name="receipts")
    op.drop_index(op.f("ix_receipts_tracking_digest"), table_name="receipts")
    op.drop_column("receipts", "source_signals")
    op.drop_column("receipts", "transferred_at")
    op.drop_column("receipts", "observed_amount")
    op.drop_column("receipts", "tracking_digest")
