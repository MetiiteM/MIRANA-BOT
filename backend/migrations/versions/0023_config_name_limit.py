"""Expand service config_name length for random affixes."""

import sqlalchemy as sa
from alembic import op

revision = "0023_config_name_limit"
down_revision = "0022_payment_resume_order"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "services",
        "config_name",
        existing_type=sa.String(66),
        type_=sa.String(128),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "services",
        "config_name",
        existing_type=sa.String(128),
        type_=sa.String(66),
        existing_nullable=True,
    )
