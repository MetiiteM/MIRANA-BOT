"""Store the public port reported by each panel inbound."""

import sqlalchemy as sa
from alembic import op

revision = "0015_inbound_ports"
down_revision = "0014_external_subscriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("panel_inbounds_map", sa.Column("port", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_panel_inbounds_map_port_range"), "panel_inbounds_map", "port BETWEEN 1 AND 65535"
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_panel_inbounds_map_port_range"), "panel_inbounds_map", type_="check"
    )
    op.drop_column("panel_inbounds_map", "port")
