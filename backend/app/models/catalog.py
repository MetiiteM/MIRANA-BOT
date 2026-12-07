from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import LinkDelivery
from app.core.db import Base
from app.models.common import CreatedMixin, IdentityMixin


class Panel(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "panels"

    name: Mapped[str] = mapped_column(String(128), unique=True)
    type: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(Text)
    auth_mode: Mapped[str] = mapped_column(String(32))
    credentials_enc: Mapped[str] = mapped_column(Text)
    is_staging: Mapped[bool] = mapped_column(server_default=text("false"))
    status: Mapped[str] = mapped_column(String(24), server_default="unknown")
    version: Mapped[str | None] = mapped_column(String(64))
    capabilities_json: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    health_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    health_state: Mapped[str] = mapped_column(String(16), server_default="unknown")
    health_failures: Mapped[int] = mapped_column(server_default=text("0"))
    health_successes: Mapped[int] = mapped_column(server_default=text("0"))
    health_latency_ms: Mapped[int | None]


class PanelInbound(IdentityMixin, Base):
    __tablename__ = "panel_inbounds_map"
    __table_args__ = (
        UniqueConstraint("panel_id", "inbound_ref"),
        CheckConstraint("port BETWEEN 1 AND 65535", name="port_range"),
    )

    panel_id: Mapped[int] = mapped_column(ForeignKey("panels.id"), index=True)
    inbound_ref: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(128))
    protocol_notes: Mapped[str | None] = mapped_column(Text)
    port: Mapped[int | None]
    enabled: Mapped[bool] = mapped_column(server_default=text("true"))


class Location(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "locations"

    name: Mapped[str] = mapped_column(String(128), unique=True)
    flag: Mapped[str | None] = mapped_column(String(32))
    panel_id: Mapped[int] = mapped_column(ForeignKey("panels.id"), index=True)
    panel_inbound_id: Mapped[int | None] = mapped_column(ForeignKey("panel_inbounds_map.id"))
    priority: Mapped[int] = mapped_column(server_default=text("0"))
    enabled: Mapped[bool] = mapped_column(server_default=text("true"))


class Plan(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("duration_days > 0", name="duration_positive"),
        CheckConstraint("traffic_bytes IS NULL OR traffic_bytes > 0", name="traffic_positive"),
        CheckConstraint("device_limit IS NULL OR device_limit > 0", name="device_limit_positive"),
        CheckConstraint("price >= 0", name="price_nonnegative"),
        CheckConstraint("link_delivery IN ('subscription', 'config')", name="link_delivery"),
    )

    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text)
    duration_days: Mapped[int]
    traffic_bytes: Mapped[int | None] = mapped_column(BigInteger)
    device_limit: Mapped[int | None]
    price: Mapped[int] = mapped_column(BigInteger)
    tags: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    sort: Mapped[int] = mapped_column(server_default=text("0"))
    enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    is_test: Mapped[bool] = mapped_column(server_default=text("false"))
    link_delivery: Mapped[LinkDelivery | None] = mapped_column(String(16))
    visibility_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )


class PlanLocation(Base):
    __tablename__ = "plan_locations"

    plan_id: Mapped[int] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True
    )
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id"), primary_key=True)
