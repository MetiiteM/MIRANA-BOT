"""Register additional Telegram storefronts in the installation schema."""

import sqlalchemy as sa
from alembic import op

revision = "0018_storefronts"
down_revision = "0017_owner_telegram_grant"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "storefronts",
        sa.Column("bot_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("token_enc", sa.Text(), nullable=False),
        sa.Column("webhook_secret_enc", sa.Text(), nullable=False),
        sa.Column("managed_webhook", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM storefronts)")):
        raise RuntimeError("Export the additional storefronts before downgrading the installation.")
    op.drop_table("storefronts")
