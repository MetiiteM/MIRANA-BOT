from pydantic import JsonValue
from sqlalchemy import CheckConstraint, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.storefront import IDENTITY_SCHEMA
from app.models.common import CreatedMixin, IdentityMixin


class BotText(Base):
    __tablename__ = "texts"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    lang: Mapped[str] = mapped_column(String(12), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey(f"{IDENTITY_SCHEMA}.admins.id"))


class BotFSM(Base):
    __tablename__ = "bot_fsm"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    state: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, JsonValue]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class MenuNode(IdentityMixin, CreatedMixin, Base):
    __tablename__ = "menu_nodes"
    __table_args__ = (
        CheckConstraint("type IN ('submenu', 'action', 'page', 'url', 'webapp')", name="type"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="parent_not_self"),
        CheckConstraint("(type = 'action') = (action_ref IS NOT NULL)", name="action_ref"),
    )

    parent_id: Mapped[int | None] = mapped_column(ForeignKey("menu_nodes.id"), index=True)
    key: Mapped[str] = mapped_column(String(128), unique=True)
    type: Mapped[str] = mapped_column(String(16))
    action_ref: Mapped[str | None] = mapped_column(String(128))
    payload_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    sort: Mapped[int] = mapped_column(server_default=text("0"))
    same_row: Mapped[bool] = mapped_column(server_default=text("false"))
    enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    visibility_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    icon: Mapped[str | None] = mapped_column(String(32))


class MenuLabel(Base):
    __tablename__ = "menu_labels"

    node_id: Mapped[int] = mapped_column(
        ForeignKey("menu_nodes.id", ondelete="CASCADE"), primary_key=True
    )
    lang: Mapped[str] = mapped_column(String(12), primary_key=True)
    label: Mapped[str] = mapped_column(String(128))
