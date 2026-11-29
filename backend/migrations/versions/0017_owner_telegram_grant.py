"""Keep an activated owner Telegram grant independent of its web session."""

import sqlalchemy as sa
from alembic import op

revision = "0017_owner_telegram_grant"
down_revision = "0016_retail_copy"
branch_labels = None
depends_on = None

TABLE = "telegram_admin_access"
FK = "fk_telegram_admin_access_web_session_hash_admin_sessions"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column("persistent_owner", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_constraint(op.f(FK), TABLE, type_="foreignkey")
    op.alter_column(TABLE, "web_session_hash", existing_type=sa.String(64), nullable=True)
    op.create_foreign_key(
        op.f(FK), TABLE, "admin_sessions", ["web_session_hash"], ["token_hash"], ondelete="SET NULL"
    )
    op.create_check_constraint(
        op.f("ck_telegram_admin_access_persistent_owner"),
        TABLE,
        "NOT persistent_owner OR (code_hash IS NULL AND active_until IS NULL)",
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM telegram_admin_access WHERE persistent_owner OR web_session_hash IS NULL"
        )
    )
    op.drop_constraint(op.f("ck_telegram_admin_access_persistent_owner"), TABLE, type_="check")
    op.drop_constraint(op.f(FK), TABLE, type_="foreignkey")
    op.alter_column(TABLE, "web_session_hash", existing_type=sa.String(64), nullable=False)
    op.create_foreign_key(
        op.f(FK), TABLE, "admin_sessions", ["web_session_hash"], ["token_hash"], ondelete="CASCADE"
    )
    op.drop_column(TABLE, "persistent_owner")
