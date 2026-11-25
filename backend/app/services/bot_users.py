from dataclasses import dataclass

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import defaults


@dataclass(frozen=True, slots=True)
class BotUser:
    telegram_id: int
    name: str
    language: defaults.Language
    trust: int
    blocked: bool


def language_code(value: str) -> defaults.Language:
    return "en" if value == "en" else "fa"


async def upsert_user(
    session: AsyncSession,
    *,
    telegram_id: int,
    name: str,
    username: str | None,
    default_language: defaults.Language,
    referrer_id: int | None = None,
) -> BotUser:
    identity = {
        "name": name[:256],
        "username": username[:64] if username else None,
        "last_seen_at": func.clock_timestamp(),
    }
    statement = insert(User).values(
        telegram_id=telegram_id, lang=default_language, referred_by=referrer_id, **identity
    )
    stored = (
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[User.telegram_id], set_=identity
            ).returning(User)
        )
    ).scalar_one()
    return BotUser(
        stored.telegram_id,
        stored.name or "",
        language_code(stored.lang),
        stored.trust_level,
        stored.status == "blocked",
    )


async def set_language(
    session: AsyncSession, telegram_id: int, language: defaults.Language
) -> None:
    await session.execute(update(User).where(User.telegram_id == telegram_id).values(lang=language))
