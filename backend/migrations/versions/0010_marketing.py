"""Add marketing discounts, referral rewards and operator scopes."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_marketing"
down_revision: str | Sequence[str] | None = "0009_menu_layout"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def _ref(name: str, target: str, *, nullable: bool = True, primary: bool = False) -> sa.Column:
    return sa.Column(
        name, sa.BigInteger(), sa.ForeignKey(target), nullable=nullable, primary_key=primary
    )


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.add_column("users", sa.Column("invite_code", sa.String(32)))
    op.create_unique_constraint("uq_users_invite_code", "users", ["invite_code"])
    op.add_column("users", sa.Column("operator_id", sa.BigInteger()))
    op.create_foreign_key("fk_users_operator_id_admins", "users", "admins", ["operator_id"], ["id"])
    op.create_index("ix_users_operator_id", "users", ["operator_id"])
    op.create_table(
        "operator_scopes",
        _ref("admin_id", "admins.id", nullable=False, primary=True),
        sa.Column("max_discount_rial", sa.BigInteger()),
        sa.Column("min_price_rial", sa.BigInteger()),
        sa.Column("budget_rial", sa.BigInteger()),
        sa.CheckConstraint(
            "max_discount_rial IS NULL OR max_discount_rial >= 0", name="discount_min"
        ),
        sa.CheckConstraint("min_price_rial IS NULL OR min_price_rial >= 0", name="price_min"),
        sa.CheckConstraint("budget_rial IS NULL OR budget_rial >= 0", name="budget_min"),
    )
    op.create_table(
        "discount_codes",
        _id(),
        _created(),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("value", sa.BigInteger(), nullable=False),
        _ref("plan_id", "plans.id"),
        _ref("operator_id", "admins.id"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("welcome_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("usage_limit", sa.Integer()),
        sa.Column("per_user", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("kind IN ('fixed', 'percent')", name="kind"),
        sa.CheckConstraint("value > 0 AND (kind <> 'percent' OR value <= 100)", name="value"),
        sa.CheckConstraint(
            "per_user > 0 AND (usage_limit IS NULL OR usage_limit >= per_user)", name="limits"
        ),
    )
    op.create_index("ix_discount_codes_operator_id", "discount_codes", ["operator_id"])
    op.create_table(
        "discount_redemptions",
        sa.Column(
            "order_id",
            sa.BigInteger(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        _ref("code_id", "discount_codes.id", nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        _created(),
    )
    op.create_index("ix_discount_redemptions_code_id", "discount_redemptions", ["code_id"])
    op.create_table(
        "referral_rewards",
        _ref("referred_id", "users.id", nullable=False, primary=True),
        _ref("referrer_id", "users.id", nullable=False),
        _ref("purchase_id", "orders.id", nullable=False),
        _ref("claim_order_id", "orders.id"),
        sa.UniqueConstraint("purchase_id"),
        sa.UniqueConstraint("claim_order_id"),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("value", sa.BigInteger(), nullable=False),
        _created(),
        sa.CheckConstraint("kind IN ('wallet', 'days') AND value > 0", name="reward"),
    )
    op.create_index("ix_referral_rewards_referrer_id", "referral_rewards", ["referrer_id"])


def downgrade() -> None:
    op.drop_table("referral_rewards")
    op.drop_table("discount_redemptions")
    op.drop_table("discount_codes")
    op.drop_table("operator_scopes")
    op.drop_index("ix_users_operator_id", table_name="users")
    op.drop_constraint("fk_users_operator_id_admins", "users", type_="foreignkey")
    op.drop_constraint("uq_users_invite_code", "users", type_="unique")
    op.drop_column("users", "operator_id")
    op.drop_column("users", "invite_code")
