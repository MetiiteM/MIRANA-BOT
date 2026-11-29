"""Migrate and seed the database for development and deployment."""

import re
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.util.exc import CommandError
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.db import DATABASE_ERRORS, create_engine, create_session_factory
from app.core.errors import ConfigurationError, InvalidOperation
from app.services.seed import seed


def migrate_database() -> None:
    if not Path("alembic.ini").is_file():
        raise InvalidOperation("Run miranabot migrate from the project root.")
    migration_errors = (ConfigurationError, ValidationError, CommandError) + DATABASE_ERRORS
    try:
        command.upgrade(Config("alembic.ini"), "head")
    except migration_errors as error:
        original = error.orig if isinstance(error, DBAPIError) else error
        state = getattr(original, "sqlstate", None)
        identifier = type(error).__name__
        if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state):
            identifier += f", PostgreSQL {state}"
        reason = (
            "PostgreSQL rejected the database password."
            if state == "28P01"
            else "Check PostgreSQL and DATABASE_URL."
        )
        raise InvalidOperation(f"Migration failed ({identifier}). {reason}") from None


async def seed_database(settings: Settings) -> bool:
    engine = create_engine(settings, pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            return await seed(session)
    finally:
        await engine.dispose()
