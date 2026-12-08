from sqlalchemy import BigInteger, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin


class Storefront(CreatedMixin, Base):
    __tablename__ = "storefronts"
    __table_args__ = {"schema": IDENTITY_SCHEMA}

    bot_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    label: Mapped[str] = mapped_column(String(80))
    username: Mapped[str] = mapped_column(String(64))
    telegram_name: Mapped[str | None] = mapped_column(String(64))
    token_enc: Mapped[str] = mapped_column(Text)
    webhook_secret_enc: Mapped[str] = mapped_column(Text)
    managed_webhook: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(server_default=text("false"))
    owner_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    credential_version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
