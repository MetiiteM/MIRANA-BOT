from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class User(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'blocked')", name="status"),
        CheckConstraint("balance_cached >= 0", name="balance_nonnegative"),
        CheckConstraint("trust_level >= 0", name="trust_nonnegative"),
        CheckConstraint("receipt_strikes >= 0", name="receipt_strikes_nonnegative"),
    )

    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    username: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(256))
    admin_note: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(12), server_default="fa")
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    balance_cached: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    trust_level: Mapped[int] = mapped_column(server_default=text("0"))
    receipt_strikes: Mapped[int] = mapped_column(server_default=text("0"))
    receipt_restricted_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    referred_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    invite_code: Mapped[str | None] = mapped_column(String(32), unique=True)
    operator_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"), index=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Role(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "roles"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    key: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(128))


class Permission(IdentityMixin, Base):
    __tablename__ = "permissions"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    key: Mapped[str] = mapped_column(String(100), unique=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    role_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[int] = mapped_column(
        ForeignKey(f"{IDENTITY_SCHEMA}.permissions.id", ondelete="CASCADE"), primary_key=True
    )


class Admin(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "admins"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'disabled')", name="status"),
        {"schema": IDENTITY_SCHEMA},
    )

    username: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    totp_secret_enc: Mapped[str | None] = mapped_column(Text)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    telegram_only: Mapped[bool] = mapped_column(server_default=text("false"))
    totp_last_counter: Mapped[int | None] = mapped_column(BigInteger)
    security_version: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    role_id: Mapped[int] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.roles.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
