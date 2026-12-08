"""Store private Telegram owner assignments and bot credential versions."""

import sqlalchemy as sa
from alembic import op

revision = "0020_storefront_owners"
down_revision = "0019_link_delivery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("storefronts", sa.Column("owner_telegram_id", sa.BigInteger(), nullable=True))
    op.add_column("storefronts", sa.Column("telegram_name", sa.String(64), nullable=True))
    op.add_column(
        "storefronts",
        sa.Column(
            "credential_version", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "admins",
        sa.Column("telegram_only", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.drop_column("admin_sessions", "elevated_until")
    op.drop_column("telegram_admin_access", "confirmed_until")


def downgrade() -> None:
    op.add_column("admin_sessions", sa.Column("elevated_until", sa.DateTime(timezone=True)))
    op.add_column(
        "telegram_admin_access",
        sa.Column(
            "confirmed_until",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.alter_column("telegram_admin_access", "confirmed_until", server_default=None)
    op.drop_column("admins", "telegram_only")
    op.drop_column("storefronts", "credential_version")
    op.drop_column("storefronts", "telegram_name")
    op.drop_column("storefronts", "owner_telegram_id")
