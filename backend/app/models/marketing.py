from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class DiscountCode(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "discount_codes"
    __table_args__ = (
        CheckConstraint("kind IN ('fixed', 'percent')", name="kind"),
        CheckConstraint("value > 0 AND (kind <> 'percent' OR value <= 100)", name="value"),
        CheckConstraint(
            "per_user > 0 AND (usage_limit IS NULL OR usage_limit >= per_user)", name="limits"
        ),
    )

    code: Mapped[str] = mapped_column(String(40), unique=True)
    kind: Mapped[str] = mapped_column(String(12))
    value: Mapped[int] = mapped_column(BigInteger)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"))
    operator_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"), index=True
    )
    enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    welcome_only: Mapped[bool] = mapped_column(server_default=text("false"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    usage_limit: Mapped[int | None]
    per_user: Mapped[int] = mapped_column(server_default="1")


class DiscountRedemption(CreatedMixin, Base):
    __tablename__ = "discount_redemptions"

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    code_id: Mapped[int] = mapped_column(ForeignKey("discount_codes.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger)


class ReferralReward(CreatedMixin, Base):
    __tablename__ = "referral_rewards"
    __table_args__ = (CheckConstraint("kind IN ('wallet', 'days') AND value > 0", name="reward"),)

    referred_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    referrer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    purchase_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), unique=True)
    kind: Mapped[str] = mapped_column(String(12))
    value: Mapped[int] = mapped_column(BigInteger)
    claim_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), unique=True)


class OperatorScope(Base):
    __tablename__ = "operator_scopes"
    __table_args__ = (
        CheckConstraint("max_discount_rial IS NULL OR max_discount_rial >= 0", name="discount_min"),
        CheckConstraint("min_price_rial IS NULL OR min_price_rial >= 0", name="price_min"),
        CheckConstraint("budget_rial IS NULL OR budget_rial >= 0", name="budget_min"),
    )

    admin_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"), primary_key=True
    )
    max_discount_rial: Mapped[int | None] = mapped_column(BigInteger)
    min_price_rial: Mapped[int | None] = mapped_column(BigInteger)
    budget_rial: Mapped[int | None] = mapped_column(BigInteger)
