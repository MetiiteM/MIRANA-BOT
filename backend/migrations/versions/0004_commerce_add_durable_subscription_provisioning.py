"""Add durable subscription provisioning"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_commerce"
down_revision: str | Sequence[str] | None = "0003_bot_fsm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("locations", sa.Column("panel_inbound_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_locations_panel_inbound_id_panel_inbounds_map"),
        "locations",
        "panel_inbounds_map",
        ["panel_inbound_id"],
        ["id"],
    )
    op.add_column(
        "orders",
        sa.Column("is_trial", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "orders",
        sa.Column(
            "intent",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_index("ix_orders_service_status", "orders", ["service_id", "status"], unique=False)
    op.add_column(
        "panels",
        sa.Column("is_staging", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("services", sa.Column("location_id", sa.BigInteger(), nullable=True))
    op.add_column("services", sa.Column("client_ref_enc", sa.Text(), nullable=True))
    op.add_column(
        "services",
        sa.Column(
            "deletion_requested", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.create_foreign_key(
        op.f("fk_services_location_id_locations"), "services", "locations", ["location_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_services_location_id_locations"), "services", type_="foreignkey")
    op.drop_column("services", "deletion_requested")
    op.drop_column("services", "client_ref_enc")
    op.drop_column("services", "location_id")
    op.drop_column("panels", "is_staging")
    op.drop_index("ix_orders_service_status", table_name="orders")
    op.drop_column("orders", "intent")
    op.drop_column("orders", "is_trial")
    op.drop_constraint(
        op.f("fk_locations_panel_inbound_id_panel_inbounds_map"), "locations", type_="foreignkey"
    )
    op.drop_column("locations", "panel_inbound_id")
