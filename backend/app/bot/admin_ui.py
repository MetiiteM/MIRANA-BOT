from collections.abc import Mapping
from dataclasses import dataclass, field
from html import escape
from typing import Self

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BotText
from app.services import defaults, telegram_admin
from app.services.bot_content import clip_text, default_text, format_text

type Link = tuple[str, str]


@dataclass(slots=True)
class Screen:
    title: str
    lines: list[str] = field(default_factory=list)
    rows: list[list[Link]] = field(default_factory=list)
    receipt_id: int | None = None
    url: Link | None = None
    update_request: tuple[str, str] | None = None

    def render(self) -> str:
        body = clip_text("\n".join(self.lines), 3600)
        return f"<b>{escape(clip_text(self.title, 120))}</b>\n\n{escape(body)}".strip()

    def add(self, label: str, action: str) -> None:
        self.rows.append([(label, action)])


class Copy:
    def __init__(self, language: defaults.Language, values: Mapping[tuple[str, str], str]) -> None:
        self.language = language
        self.values = values

    @classmethod
    async def load(cls, db: AsyncSession, language: defaults.Language) -> Self:
        rows = await db.execute(
            select(BotText.key, BotText.lang, BotText.value).where(
                BotText.key.in_(
                    [
                        key
                        for key in defaults.TEXTS
                        if key.startswith(
                            (
                                "ta_",
                                "currency_",
                                "order_status_",
                                "service_status_",
                                "payment_reason_",
                                "payment_state_",
                                "receipt_flag_",
                            )
                        )
                    ]
                ),
                BotText.lang == language,
            )
        )
        return cls(language, {(key, lang): value for key, lang, value in rows})

    def __call__(self, key: str, **values: str | int) -> str:
        source = self.values.get((key, self.language))
        default = default_text(key, self.language)
        return format_text(source or default, values, html=False).strip() or format_text(
            default, values, html=False
        )


def confirmation(
    copy: Copy,
    access: telegram_admin.Access,
    action: str,
    summary: str,
    cancel: str,
    *,
    value: str = "",
    title: str = "ta_confirm_title",
) -> Screen:
    nonce = access.stage(action, value=value)
    screen = Screen(copy(title), [summary])
    screen.rows.append([(copy("ta_confirm"), f"y:{nonce}"), (copy("ta_cancel"), cancel)])
    return screen
