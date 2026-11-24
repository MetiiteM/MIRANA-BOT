import asyncio

from alembic import context
from sqlalchemy.engine import Connection, make_url

import app.models  # noqa: F401
from app.core.config import Settings
from app.core.db import Base, create_engine
from app.core.errors import ConfigurationError


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline(settings: Settings) -> None:
    database_url = settings.database_url
    if database_url is None:
        raise ConfigurationError("Set DATABASE_URL before running migrations.")
    context.configure(
        url=make_url(database_url.get_secret_value()),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online(settings: Settings) -> None:
    engine = create_engine(settings, pooled=False)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


existing_connection = context.config.attributes.get("connection")
if isinstance(existing_connection, Connection):
    run_migrations(existing_connection)
elif context.is_offline_mode():
    run_migrations_offline(Settings())
else:
    asyncio.run(run_migrations_online(Settings()))
