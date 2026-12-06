import argparse
import asyncio

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.errors import AppError
from app.services import femify


async def apply() -> int:
    engine = create_engine(Settings(), pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            return await femify.prepare(session)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare the Femify storefront on its own database."
    )
    parser.add_argument(
        "--apply", action="store_true", help="Write branding and disabled plan drafts."
    )
    args = parser.parse_args()
    for family, days, volumes in femify.FAMILIES:
        print(f"{family.title.split(' ', 1)[1]}: {days} days / {', '.join(map(str, volumes))} GB")
    if not args.apply:
        return 0
    try:
        answer = input("Prepare Femify on the configured database? [1 Yes / 2 No] ")
    except EOFError:
        return 0
    if answer.strip() != "1":
        return 0
    try:
        count = asyncio.run(apply())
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
