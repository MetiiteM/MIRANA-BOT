from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import LinkDelivery
from app.core.config_name import FULL_LIMIT
from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class Service(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "services"
    __table_args__ = (
        UniqueConstraint("panel_id", "remote_ref"),
        CheckConstraint(
            "status IN ('provisioning', 'active', 'expired', 'disabled', 'deleted', 'failed')",
            name="status",
        ),
        CheckConstraint("traffic_used_cached >= 0", name="traffic_used_nonnegative"),
        CheckConstraint("source IN ('bot', 'external')", name="source"),
        CheckConstraint("link_delivery IN ('subscription', 'config')", name="link_delivery"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    panel_id: Mapped[int] = mapped_column(ForeignKey("panels.id"))
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))
    remote_ref: Mapped[str] = mapped_column(String(190))
    plan_snapshot: Mapped[dict[str, object]] = mapped_column(JSONB)
    sub_url_token: Mapped[str | None] = mapped_column(Text)
    link_delivery: Mapped[LinkDelivery | None] = mapped_column(String(16))
    client_ref_enc: Mapped[str | None] = mapped_column(Text)
    deletion_requested: Mapped[bool] = mapped_column(server_default=text("false"))
    status: Mapped[str] = mapped_column(String(24), server_default="provisioning")
    config_name: Mapped[str | None] = mapped_column(String(FULL_LIMIT))
    source: Mapped[str] = mapped_column(String(16), server_default="bot")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    traffic_total: Mapped[int | None] = mapped_column(BigInteger)
    traffic_used_cached: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Order(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_service_status", "service_id", "status"),
        CheckConstraint("kind IN ('new', 'renew', 'add_traffic', 'add_days')", name="kind"),
        CheckConstraint(
            "status IN ('created', 'awaiting_payment', 'paid', 'provisioning', 'completed', "
            "'expired', 'cancelled', 'failed')",
            name="status",
        ),
        CheckConstraint(
            "amount >= 0 AND discount BETWEEN 0 AND amount AND final_amount = amount - discount",
            name="amounts",
        ),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"))
    kind: Mapped[str] = mapped_column(String(24))
    amount: Mapped[int] = mapped_column(BigInteger)
    discount: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    final_amount: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(24), server_default="created")
    idempotency_key: Mapped[str] = mapped_column(String(190), unique=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_trial: Mapped[bool] = mapped_column(server_default=text("false"))
    intent: Mapped[dict[str, object]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class ServiceEvent(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "service_events"

    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    kind: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    idempotency_key: Mapped[str] = mapped_column(String(190), unique=True)


class WalletEntry(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "wallet_ledger"
    __table_args__ = (
        CheckConstraint("delta <> 0", name="delta_nonzero"),
        CheckConstraint("balance_after >= 0", name="balance_nonnegative"),
        CheckConstraint("(ref_type IS NULL) = (ref_id IS NULL)", name="reference_complete"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    delta: Mapped[int] = mapped_column(BigInteger)
    balance_after: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(100))
    ref_type: Mapped[str | None] = mapped_column(String(64))
    ref_id: Mapped[int | None] = mapped_column(BigInteger)
    idempotency_key: Mapped[str] = mapped_column(String(190), unique=True)


class BankCard(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "bank_cards"
    __table_args__ = (
        CheckConstraint("daily_limit IS NULL OR daily_limit > 0", name="daily_limit_positive"),
    )

    label: Mapped[str] = mapped_column(String(128))
    number_enc: Mapped[str] = mapped_column(Text)
    holder: Mapped[str] = mapped_column(String(128))
    bank: Mapped[str] = mapped_column(String(128))
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    daily_limit: Mapped[int | None] = mapped_column(BigInteger)
    priority: Mapped[int] = mapped_column(server_default=text("0"))


class Payment(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("kind IN ('order', 'wallet_topup')", name="kind"),
        CheckConstraint("(kind = 'order') = (order_id IS NOT NULL)", name="order_reference"),
        CheckConstraint("resume_order_id IS NULL OR kind = 'wallet_topup'", name="resume_topup"),
        CheckConstraint(
            "amount > 0 AND (unique_amount IS NULL OR unique_amount >= amount)", name="amounts"
        ),
        CheckConstraint(
            "status IN ('pending', 'receipt_submitted', 'verifying', 'auto_approved', "
            "'needs_review', 'approved', 'rejected', 'expired')",
            name="status",
        ),
        UniqueConstraint("provider", "provider_ref"),
        Index(
            "uq_payments_reserved_amount",
            "unique_amount",
            unique=True,
            postgresql_where=text(
                "provider = 'card_to_card' AND bank_card_id IS NOT NULL AND "
                "status IN ('pending', 'receipt_submitted', 'verifying', 'needs_review')"
            ),
        ),
        Index("ix_payments_card_created", "bank_card_id", "created_at"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), index=True)
    resume_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), index=True
    )
    bank_card_id: Mapped[int | None] = mapped_column(ForeignKey("bank_cards.id"))
    kind: Mapped[str] = mapped_column(String(24))
    provider: Mapped[str] = mapped_column(String(32))
    amount: Mapped[int] = mapped_column(BigInteger)
    unique_amount: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(24), server_default="pending")
    provider_ref: Mapped[str | None] = mapped_column(String(190))
    idempotency_key: Mapped[str] = mapped_column(String(190), unique=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Receipt(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "receipts"
    __table_args__ = (
        CheckConstraint("risk_score IS NULL OR risk_score BETWEEN 0 AND 100", name="risk_score"),
        Index(
            "uq_receipts_private_sha256",
            "sha256",
            unique=True,
            postgresql_where=text("image_enc IS NOT NULL"),
        ),
        Index("ix_receipts_transfer_amount_time", "observed_amount", "transferred_at"),
        Index(
            "uq_receipts_auto_tracking",
            "tracking_digest",
            unique=True,
            postgresql_where=text("verdict = 'auto_approved' AND tracking_digest IS NOT NULL"),
        ),
    )

    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    file_path: Mapped[str] = mapped_column(Text)
    image_enc: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    phash: Mapped[str | None] = mapped_column(String(64), index=True)
    tracking_digest: Mapped[str | None] = mapped_column(String(64), index=True)
    observed_amount: Mapped[int | None] = mapped_column(BigInteger)
    transferred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_signals: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    extracted_json: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
    risk_score: Mapped[int | None]
    risk_flags: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    verdict: Mapped[str | None] = mapped_column(String(32))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"))
