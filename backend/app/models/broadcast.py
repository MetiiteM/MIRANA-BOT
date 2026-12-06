from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class Broadcast(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "broadcasts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'sending', 'completed', 'cancelled')", name="status"
        ),
        CheckConstraint(
            "segment IN ('all', 'expiring', 'expired', 'inactive', 'plan', 'location')",
            name="segment",
        ),
    )

    admin_id: Mapped[int] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"))
    body: Mapped[str] = mapped_column(Text)
    segment: Mapped[str] = mapped_column(String(16))
    filter_value: Mapped[int | None] = mapped_column(BigInteger)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), server_default="scheduled")
    request_key: Mapped[str] = mapped_column(String(80), unique=True)


class BroadcastTarget(Base):
    __tablename__ = "broadcast_targets"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled')",
            name="status",
        ),
        Index(
            "ix_broadcast_targets_ready",
            "run_at",
            "broadcast_id",
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_broadcast_targets_chat_rate", "user_id", "attempted_at"),
        Index(
            "ix_broadcast_targets_in_flight",
            "attempted_at",
            postgresql_where=text("status = 'sending'"),
        ),
    )

    broadcast_id: Mapped[int] = mapped_column(
        ForeignKey("broadcasts.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    failure: Mapped[str | None] = mapped_column(String(32))


class BroadcastClock(Base):
    __tablename__ = "broadcast_clock"

    id: Mapped[int] = mapped_column(primary_key=True)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
