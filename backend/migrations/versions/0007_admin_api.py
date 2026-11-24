"""Add administrator sessions and authentication factors"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_admin_api"
down_revision: str | Sequence[str] | None = "0006_receipt_risk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "admin_rate_limits",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("resets_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_admin_rate_limits")),
    )
    op.create_index(
        op.f("ix_admin_rate_limits_resets_at"), "admin_rate_limits", ["resets_at"], unique=False
    )
    op.create_table(
        "admin_passkeys",
        sa.Column("credential_id", sa.LargeBinary(), nullable=False),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["admins.id"],
            name=op.f("fk_admin_passkeys_admin_id_admins"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("credential_id", name=op.f("pk_admin_passkeys")),
    )
    op.create_index(
        op.f("ix_admin_passkeys_admin_id"), "admin_passkeys", ["admin_id"], unique=False
    )
    op.create_table(
        "admin_recovery_codes",
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["admins.id"],
            name=op.f("fk_admin_recovery_codes_admin_id_admins"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("code_hash", name=op.f("pk_admin_recovery_codes")),
    )
    op.create_index(
        op.f("ix_admin_recovery_codes_admin_id"), "admin_recovery_codes", ["admin_id"], unique=False
    )
    op.create_table(
        "admin_sessions",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.Column("security_version", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("elevated_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("request_window_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["admins.id"],
            name=op.f("fk_admin_sessions_admin_id_admins"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_admin_sessions")),
    )
    op.create_index(
        op.f("ix_admin_sessions_admin_id"), "admin_sessions", ["admin_id"], unique=False
    )
    op.create_index(
        op.f("ix_admin_sessions_expires_at"), "admin_sessions", ["expires_at"], unique=False
    )
    op.create_table(
        "admin_challenges",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.Column("security_version", sa.BigInteger(), nullable=False),
        sa.Column("session_hash", sa.String(length=64), nullable=True),
        sa.Column("purpose", sa.String(length=24), nullable=False),
        sa.Column("client_ip", sa.String(length=45), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("challenge", sa.LargeBinary(), nullable=False),
        sa.Column("setup_secret_enc", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["admins.id"],
            name=op.f("fk_admin_challenges_admin_id_admins"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_hash"],
            ["admin_sessions.token_hash"],
            name=op.f("fk_admin_challenges_session_hash_admin_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_admin_challenges")),
    )
    op.create_index(
        op.f("ix_admin_challenges_admin_id"), "admin_challenges", ["admin_id"], unique=False
    )
    op.create_index(
        op.f("ix_admin_challenges_expires_at"), "admin_challenges", ["expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_admin_challenges_session_hash"), "admin_challenges", ["session_hash"], unique=False
    )
    op.add_column(
        "admins",
        sa.Column("security_version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column("users", sa.Column("admin_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "admin_note")
    op.drop_column("admins", "security_version")
    op.drop_index(op.f("ix_admin_challenges_session_hash"), table_name="admin_challenges")
    op.drop_index(op.f("ix_admin_challenges_expires_at"), table_name="admin_challenges")
    op.drop_index(op.f("ix_admin_challenges_admin_id"), table_name="admin_challenges")
    op.drop_table("admin_challenges")
    op.drop_index(op.f("ix_admin_sessions_expires_at"), table_name="admin_sessions")
    op.drop_index(op.f("ix_admin_sessions_admin_id"), table_name="admin_sessions")
    op.drop_table("admin_sessions")
    op.drop_index(op.f("ix_admin_recovery_codes_admin_id"), table_name="admin_recovery_codes")
    op.drop_table("admin_recovery_codes")
    op.drop_index(op.f("ix_admin_passkeys_admin_id"), table_name="admin_passkeys")
    op.drop_table("admin_passkeys")
    op.drop_index(op.f("ix_admin_rate_limits_resets_at"), table_name="admin_rate_limits")
    op.drop_table("admin_rate_limits")
