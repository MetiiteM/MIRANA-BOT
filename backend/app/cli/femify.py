import argparse
import asyncio
import re

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import AppError, InvalidOperation
from app.core.storefront_runtime import Storefronts
from app.models import Storefront
from app.services import femify


async def apply(username: str | None = None) -> int:
    settings = Settings()
    engine = create_engine(settings, pooled=False)
    sessions = create_session_factory(engine)
    registry = Storefronts(settings, sessions)
    try:
        if username is not None:
            async with sessions() as db:
                ids = list(
                    await db.scalars(
                        select(Storefront.bot_id).where(func.lower(Storefront.username) == username)
                    )
                )
            scoped = await registry.resolve(ids[0]) if len(ids) == 1 else None
            if scoped is None:
                raise InvalidOperation("Register the additional bot using its Telegram username.")
            sessions = scoped.sessions
        async with sessions.begin() as session:
            return await femify.prepare(session)
    finally:
        await registry.close()
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare the Femify design and editable subscription drafts."
    )
    parser.add_argument(
        "--apply", action="store_true", help="Write branding and disabled plan drafts."
    )
    parser.add_argument("--bot", help="Telegram username of a registered additional bot.")
    args = parser.parse_args()
    username = args.bot.removeprefix("@").lower() if args.bot is not None else None
    if username is not None and not re.fullmatch(r"[a-z0-9_]{5,32}", username):
        parser.error("--bot requires a Telegram username.")
    for family, days, volumes in femify.FAMILIES:
        print(f"{family.title.split(' ', 1)[1]}: {days} days / {', '.join(map(str, volumes))} GB")
    if not args.apply:
        return 0
    try:
        target = f"@{username}" if username else "the main bot in the configured database"
        answer = input(f"Prepare Femify for {target}? [1 Yes / 2 No] ")
    except EOFError:
        return 0
    if answer.strip() != "1":
        return 0
    try:
        count = asyncio.run(apply(username))
    except InvalidOperation as error:
        print(f"Femify setup failed. {error}")
        return 1
    except (AppError, SQLAlchemyError, ValidationError) as error:
        print(
            f"Femify setup failed ({type(error).__name__}). "
            "Check the configured database and migrations."
        )
        return 1
    print(f"Femify is configured. Created {count} disabled plan drafts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
