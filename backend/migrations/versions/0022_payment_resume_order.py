"""Remember the order a wallet top-up can return to."""

import sqlalchemy as sa
from alembic import op

revision = "0022_payment_resume_order"
down_revision = "0021_service_config_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("resume_order_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_payments_resume_order_id_orders",
        "payments",
        "orders",
        ["resume_order_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        op.f("ck_payments_resume_topup"),
        "payments",
        "resume_order_id IS NULL OR kind = 'wallet_topup'",
    )
    op.create_index("ix_payments_resume_order_id", "payments", ["resume_order_id"])


def downgrade() -> None:
    op.drop_index("ix_payments_resume_order_id", table_name="payments")
    op.drop_constraint(op.f("ck_payments_resume_topup"), "payments", type_="check")
    op.drop_constraint("fk_payments_resume_order_id_orders", "payments", type_="foreignkey")
    op.drop_column("payments", "resume_order_id")
