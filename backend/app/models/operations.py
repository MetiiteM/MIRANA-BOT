from datetime import datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class AuditLog(IdentityMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint("actor_type IN ('admin', 'user', 'system')", name="actor_type"),
        CheckConstraint("(actor_type = 'system') = (actor_id IS NULL)", name="actor_id"),
        Index("ix_audit_logs_entity", "entity", "entity_id"),
    )

    actor_type: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[str | None] = mapped_column(String(190))
    before: Mapped[JsonValue] = mapped_column(JSONB(none_as_null=True), nullable=True)
    after: Mapped[JsonValue] = mapped_column(JSONB(none_as_null=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    correlation_id: Mapped[str | None] = mapped_column(String(64), index=True)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[JsonValue] = mapped_column(JSONB, nullable=False)
    type: Mapped[str] = mapped_column(String(32))
    revision: Mapped[UUID]
    updated_by: Mapped[int | None] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'dead_letter')", name="status"
        ),
        CheckConstraint(
            "max_attempts BETWEEN 1 AND 100 AND attempts BETWEEN 0 AND max_attempts",
            name="attempts",
        ),
        CheckConstraint(
            "(status = 'running' AND locked_by IS NOT NULL AND locked_until IS NOT NULL "
            "AND lease_token IS NOT NULL) OR (status <> 'running' AND locked_by IS NULL "
            "AND locked_until IS NULL AND lease_token IS NULL)",
            name="lease",
        ),
        Index("ix_jobs_ready", "type", "run_at", "id", postgresql_where=text("status = 'pending'")),
        Index("ix_jobs_expired", "locked_until", postgresql_where=text("status = 'running'")),
    )

    type: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict[str, JsonValue]] = mapped_column(JSONB)
    dedupe_key: Mapped[str | None] = mapped_column(String(190), unique=True)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(server_default=text("5"))
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    locked_by: Mapped[str | None] = mapped_column(String(128))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    last_error: Mapped[str | None] = mapped_column(Text)
