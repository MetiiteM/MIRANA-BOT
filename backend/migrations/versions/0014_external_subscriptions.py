"""Identify subscriptions linked from outside the bot."""

import sqlalchemy as sa
from alembic import op

revision = "0014_external_subscriptions"
down_revision = "0013_customer_copy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "services", sa.Column("source", sa.String(16), server_default="bot", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_services_source"), "services", "source IN ('bot', 'external')"
    )
    op.execute(
        """
        UPDATE services
        SET source = 'external',
            status = plan_snapshot->'_external_rollback'->>'status',
            client_ref_enc = plan_snapshot->'_external_rollback'->>'client_ref_enc',
            sub_url_token = plan_snapshot->'_external_rollback'->>'sub_url_token',
            plan_snapshot = plan_snapshot - '_external_rollback'
        WHERE plan_snapshot ? '_external_rollback'
        """
    )


def downgrade() -> None:
    # Older versions must never expose or mutate imported panel clients.
    op.execute(
        """
        UPDATE services
        SET plan_snapshot = plan_snapshot || jsonb_build_object(
                '_external_rollback', jsonb_build_object(
                    'status', status,
                    'client_ref_enc', client_ref_enc,
                    'sub_url_token', sub_url_token
                )
            ),
            status = 'disabled', client_ref_enc = NULL, sub_url_token = NULL
        WHERE source = 'external'
        """
    )
    op.drop_constraint(op.f("ck_services_source"), "services", type_="check")
    op.drop_column("services", "source")
