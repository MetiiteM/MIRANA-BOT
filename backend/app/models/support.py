from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class Ticket(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "tickets"
    __table_args__ = (CheckConstraint("status IN ('open', 'closed')", name="status"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), server_default="open", index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TicketMessage(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "ticket_messages"
    __table_args__ = (Index("ix_ticket_messages_thread", "ticket_id", "id"),)

    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"))
    admin_id: Mapped[int | None] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"))
    body: Mapped[str] = mapped_column(Text)
    request_key: Mapped[str] = mapped_column(String(128), unique=True)
