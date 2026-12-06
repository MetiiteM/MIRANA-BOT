from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    LargeBinary,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin


class AdminSession(CreatedMixin, Base):
    __tablename__ = "admin_sessions"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id", ondelete="CASCADE"), index=True
    )
    security_version: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    elevated_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request_window_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    request_count: Mapped[int] = mapped_column(server_default=text("0"))


class AdminChallenge(Base):
    __tablename__ = "admin_challenges"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id", ondelete="CASCADE"), index=True
    )
    security_version: Mapped[int] = mapped_column(BigInteger)
    session_hash: Mapped[str | None] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admin_sessions.token_hash", ondelete="CASCADE"),
        index=True,
    )
    purpose: Mapped[str] = mapped_column(String(24))
    client_ip: Mapped[str] = mapped_column(String(45))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    challenge: Mapped[bytes] = mapped_column(LargeBinary)
    setup_secret_enc: Mapped[str | None] = mapped_column(Text)


class AdminRecoveryCode(Base):
    __tablename__ = "admin_recovery_codes"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id", ondelete="CASCADE"), index=True
    )


class AdminPasskey(CreatedMixin, Base):
    __tablename__ = "admin_passkeys"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    credential_id: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    admin_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id", ondelete="CASCADE"), index=True
    )
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(BigInteger)
    label: Mapped[str] = mapped_column(String(80))


class AdminRateLimit(Base):
    __tablename__ = "admin_rate_limits"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    resets_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(server_default=text("0"))


class TelegramAdminAccess(Base):
    __tablename__ = "telegram_admin_access"
    __table_args__ = (
        CheckConstraint(
            "NOT persistent_owner OR (code_hash IS NULL AND active_until IS NULL)",
            name="persistent_owner",
        ),
    )

    admin_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id", ondelete="CASCADE"), primary_key=True
    )
    web_session_hash: Mapped[str | None] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admin_sessions.token_hash", ondelete="SET NULL"), index=True
    )
    security_version: Mapped[int] = mapped_column(BigInteger)
    telegram_id: Mapped[int] = mapped_column(BigInteger)
    bot_id: Mapped[int] = mapped_column(BigInteger)
    generation: Mapped[str] = mapped_column(String(12))
    code_hash: Mapped[str | None] = mapped_column(String(64))
    code_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    active_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    intent: Mapped[dict[str, str] | None] = mapped_column(JSONB(none_as_null=True))
    persistent_owner: Mapped[bool] = mapped_column(server_default=text("false"))
