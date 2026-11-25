"""Add operational monitoring, ticket threads and broadcasts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_operations"
down_revision: str | Sequence[str] | None = "0007_admin_api"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_PERMISSIONS = ("broadcasts.read", "broadcasts.write", "backups.read", "backups.write")


def _time(name: str, *, nullable: bool = False, default: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.func.now() if default else None,
    )


def _id() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def upgrade() -> None:
    op.add_column("users", _time("last_seen_at", nullable=True))
    op.add_column("payments", _time("decided_at", nullable=True))
    op.execute(
        sa.text("""
        UPDATE payments p SET decided_at=coalesce(
            (SELECT max(a.at) FROM audit_logs a
             WHERE a.action='payment.transition' AND a.entity='payment'
               AND a.entity_id=CAST(p.id AS text) AND a.after->>'status'=p.status),
            p.captured_at)
        WHERE p.status IN ('approved', 'auto_approved', 'rejected')
    """)
    )
    op.add_column("panels", _time("health_at", nullable=True))
    op.add_column(
        "panels", sa.Column("health_state", sa.String(16), server_default="unknown", nullable=False)
    )
    for name in ("health_failures", "health_successes"):
        op.add_column("panels", sa.Column(name, sa.Integer(), server_default="0", nullable=False))
    op.add_column("panels", sa.Column("health_latency_ms", sa.Integer()))
    op.create_table(
        "tickets",
        _id(),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        _time("created_at", default=True),
        _time("updated_at", default=True),
        sa.CheckConstraint("status IN ('open', 'closed')", name="status"),
    )
    op.create_index("ix_tickets_user_id", "tickets", ["user_id"])
    op.create_index("ix_tickets_status", "tickets", ["status"])
    op.create_table(
        "ticket_messages",
        _id(),
        sa.Column(
            "ticket_id",
            sa.BigInteger(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("admin_id", sa.BigInteger(), sa.ForeignKey("admins.id")),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("request_key", sa.String(128), unique=True, nullable=False),
        _time("created_at", default=True),
    )
    op.create_index("ix_ticket_messages_thread", "ticket_messages", ["ticket_id", "id"])
    op.create_table(
        "broadcasts",
        _id(),
        sa.Column("admin_id", sa.BigInteger(), sa.ForeignKey("admins.id"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("segment", sa.String(16), nullable=False),
        sa.Column("filter_value", sa.BigInteger()),
        _time("run_at"),
        sa.Column("status", sa.String(16), nullable=False, server_default="scheduled"),
        sa.Column("request_key", sa.String(80), unique=True, nullable=False),
        _time("created_at", default=True),
        sa.CheckConstraint(
            "status IN ('scheduled', 'sending', 'completed', 'cancelled')", name="status"
        ),
        sa.CheckConstraint(
            "segment IN ('all', 'expiring', 'expired', 'inactive', 'plan', 'location')",
            name="segment",
        ),
    )
    op.create_table(
        "broadcast_targets",
        sa.Column(
            "broadcast_id",
            sa.BigInteger(),
            sa.ForeignKey("broadcasts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        _time("run_at"),
        _time("attempted_at", nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure", sa.String(32)),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled')",
            name="status",
        ),
    )
    op.create_index(
        "ix_broadcast_targets_ready",
        "broadcast_targets",
        ["run_at", "broadcast_id"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_broadcast_targets_chat_rate", "broadcast_targets", ["user_id", "attempted_at"]
    )
    op.create_index(
        "ix_broadcast_targets_in_flight",
        "broadcast_targets",
        ["attempted_at"],
        postgresql_where=sa.text("status = 'sending'"),
    )
    op.create_table(
        "broadcast_clock", sa.Column("id", sa.Integer(), primary_key=True), _time("next_at")
    )
    for key in _NEW_PERMISSIONS:
        op.execute(
            sa.text("INSERT INTO permissions(key) VALUES (:key) ON CONFLICT DO NOTHING").bindparams(
                key=key
            )
        )
        op.execute(
            sa.text("""
            INSERT INTO role_permissions(role_id, permission_id)
            SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
            WHERE r.key='owner' AND p.key=:key ON CONFLICT DO NOTHING
        """).bindparams(key=key)
        )
    op.execute(
        sa.text("""
        UPDATE menu_nodes SET type='action', action_ref='support', payload_json='{}'::jsonb
        WHERE key='support' AND type='page' AND payload_json='{"text_key":"support"}'::jsonb
    """)
    )


def downgrade() -> None:
    op.execute(
        sa.text("""
        UPDATE menu_nodes SET type='page', action_ref=NULL,
            payload_json='{"text_key":"support"}'::jsonb
        WHERE key='support' AND type='action' AND action_ref='support'
    """)
    )
    for key in _NEW_PERMISSIONS:
        op.execute(sa.text("DELETE FROM permissions WHERE key=:key").bindparams(key=key))
    for table in (
        "broadcast_clock",
        "broadcast_targets",
        "broadcasts",
        "ticket_messages",
        "tickets",
    ):
        op.drop_table(table)
    for name in (
        "health_latency_ms",
        "health_successes",
        "health_failures",
        "health_state",
        "health_at",
    ):
        op.drop_column("panels", name)
    op.drop_column("payments", "decided_at")
    op.drop_column("users", "last_seen_at")
