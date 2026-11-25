import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import BotText, MenuLabel, MenuNode
from app.services import defaults

_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*}}")
_KEY = re.compile(r"[a-z][a-z0-9_.-]{0,127}")


@lru_cache(maxsize=256)
def _template(source: str) -> tuple[str, ...]:
    return tuple(_PLACEHOLDER.split(source))


def clip_text(text: str, length: int) -> str:
    return text.encode("utf-16-le")[: length * 2].decode("utf-16-le", errors="ignore")


def format_text(
    source: str, values: Mapping[str, str | int] | None = None, *, html: bool = True
) -> str:
    available = values or {}
    parts = _template(clip_text(source, 4096))
    plain = "".join(
        str(available.get(part, "")) if index % 2 else part for index, part in enumerate(parts)
    )
    limited = clip_text(plain, 4096)
    return escape(limited) if html else limited


def default_text(key: str, language: defaults.Language) -> str:
    defaults_for_key = defaults.TEXTS.get(key) or defaults.TEXTS["unavailable"]
    return defaults_for_key.get(language) or defaults_for_key["fa"]


class TextCatalog:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def render(
        self,
        key: str,
        language: defaults.Language,
        values: Mapping[str, str | int] | None = None,
        *,
        html: bool = True,
    ) -> str:
        async with self._sessions() as session:
            return await render_text(session, key, language, values, html=html)


async def render_text(
    session: AsyncSession,
    key: str,
    language: defaults.Language,
    values: Mapping[str, str | int] | None = None,
    *,
    html: bool = True,
) -> str:
    if not _KEY.fullmatch(key):
        key = "unavailable"
    rows = await session.execute(
        select(BotText.lang, BotText.value).where(
            BotText.key == key, BotText.lang.in_({language, "fa"})
        )
    )
    translations = {lang: value for lang, value in rows}
    source = translations.get(language) or translations.get("fa") or default_text(key, language)
    return format_text(source, values, html=html) or format_text(
        default_text("unavailable", language), html=html
    )


class Visibility(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    roles: list[str] = Field(default_factory=list)
    trust: int = Field(default=0, ge=0)
    flags: list[str] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Audience:
    trust: int
    flags: frozenset[str]
    roles: frozenset[str] = frozenset({"user"})


@dataclass(slots=True)
class MenuItem:
    id: int
    parent_id: int | None
    key: str
    kind: str
    action: str | None
    payload: dict[str, object]
    visibility: Visibility | None
    enabled: bool
    labels: dict[str, str] = field(default_factory=dict)
    same_row: bool = False
    icon: str | None = None

    def label(self, language: defaults.Language) -> str:
        return clip_text(self.labels.get(language) or self.labels.get("fa") or "", 64)

    def button_label(self, language: defaults.Language) -> str:
        label = self.label(language)
        return clip_text(f"{self.icon} {label}", 64) if self.icon and label else label

    def page_key(self) -> str | None:
        candidate = self.payload.get("text_key")
        return candidate if isinstance(candidate, str) and _KEY.fullmatch(candidate) else None

    def url(self) -> str | None:
        value = self.payload.get("url")
        if (
            not isinstance(value, str)
            or len(value) > 2048
            or "\\" in value
            or any(char.isspace() or ord(char) < 32 for char in value)
        ):
            return None
        try:
            url = urlsplit(value)
            if (
                url.scheme in {"https", "http"}
                and url.hostname
                and url.username is None
                and url.password is None
                and url.port != 0
            ):
                return value
        except ValueError:
            pass
        return None


@dataclass(slots=True)
class MenuTree:
    items: dict[int, MenuItem]
    root_id: int | None

    def resolve(self, node_id: int, audience: Audience) -> MenuItem | None:
        target = self.items.get(node_id)
        seen: set[int] = set()
        node = target
        while node is not None and node.id not in seen:
            rules = node.visibility
            if not node.enabled or rules is None or audience.trust < rules.trust:
                break
            if (
                rules.roles and not audience.roles.intersection(rules.roles)
            ) or not audience.flags.issuperset(rules.flags):
                break
            if node.id == self.root_id:
                return target if node.parent_id is None and node.kind == "submenu" else None
            seen.add(node.id)
            parent = self.items.get(node.parent_id) if node.parent_id is not None else None
            node = parent if parent is not None and parent.kind == "submenu" else None
        return None

    def children(self, parent_id: int, audience: Audience) -> list[MenuItem]:
        return [
            node
            for node in self.items.values()
            if node.parent_id == parent_id and self.resolve(node.id, audience) is not None
        ]

    def button_rows(self, parent_id: int) -> list[list[MenuItem]]:
        rows: list[list[MenuItem]] = []
        for node in self.items.values():
            if node.parent_id != parent_id:
                continue
            if node.same_row and rows and len(rows[-1]) == 1:
                rows[-1].append(node)
            else:
                rows.append([node])
        return rows


async def load_menu(session: AsyncSession) -> MenuTree:
    result = await session.execute(
        select(MenuNode, MenuLabel)
        .outerjoin(
            MenuLabel,
            MenuLabel.node_id == MenuNode.id,
        )
        .order_by(MenuNode.sort, MenuNode.id, MenuLabel.lang)
    )
    items: dict[int, MenuItem] = {}
    root_id = None
    for node, label in result:
        if node.id not in items:
            try:
                rules = Visibility.model_validate(node.visibility_json)
            except ValidationError:
                rules = None
            items[node.id] = MenuItem(
                node.id,
                node.parent_id,
                node.key,
                node.type,
                node.action_ref,
                node.payload_json,
                rules,
                node.enabled,
                same_row=node.same_row,
                icon=node.icon,
            )
            if node.key == "main":
                root_id = node.id
        if label is not None:
            items[node.id].labels[label.lang] = label.label
    return MenuTree(items, root_id)
