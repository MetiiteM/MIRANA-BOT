"""Store the customer-facing configuration name on provisioned services."""

import sqlalchemy as sa
from alembic import op

revision = "0021_service_config_name"
down_revision = "0020_storefront_owners"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("services", sa.Column("config_name", sa.String(66), nullable=True))


def downgrade() -> None:
    op.drop_column("services", "config_name")
