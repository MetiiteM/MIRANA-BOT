"""Allow plan and service overrides for connection link delivery."""

import sqlalchemy as sa
from alembic import op

revision = "0019_link_delivery"
down_revision = "0018_storefronts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("plans", "services"):
        op.add_column(table, sa.Column("link_delivery", sa.String(16), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{table}_link_delivery"), table, "link_delivery IN ('subscription', 'config')"
        )


def downgrade() -> None:
    for table in ("services", "plans"):
        op.drop_constraint(op.f(f"ck_{table}_link_delivery"), table, type_="check")
        op.drop_column(table, "link_delivery")
