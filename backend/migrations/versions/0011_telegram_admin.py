"""Add web-authorized private Telegram administrator sessions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011_telegram_admin"
down_revision = "0010_marketing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_admin_access",
        sa.Column(
            "admin_id",
            sa.BigInteger(),
            sa.ForeignKey("admins.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "web_session_hash",
            sa.String(64),
            sa.ForeignKey("admin_sessions.token_hash", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("security_version", sa.BigInteger(), nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("bot_id", sa.BigInteger(), nullable=False),
        sa.Column("generation", sa.String(12), nullable=False),
        sa.Column("code_hash", sa.String(64)),
        sa.Column("code_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active_until", sa.DateTime(timezone=True)),
        sa.Column("confirmed_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("intent", JSONB(none_as_null=True)),
    )
    op.create_index(
        "ix_telegram_admin_access_web_session_hash",
        "telegram_admin_access",
        ["web_session_hash"],
    )


def downgrade() -> None:
    op.drop_table("telegram_admin_access")
