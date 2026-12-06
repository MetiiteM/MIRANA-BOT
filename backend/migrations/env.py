import asyncio
from contextlib import nullcontext

from alembic import context
from sqlalchemy import text
from sqlalchemy.engine import Connection, make_url

import app.models  # noqa: F401
from app.core.config import Settings
from app.core.db import Base, create_engine
from app.core.errors import ConfigurationError
from app.core.storefront import StorefrontScope
from app.core.storefront_migrations import bind_shared_identity, set_search_path


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def upgrade_installation(connection: Connection) -> None:
    with nullcontext() if connection.in_transaction() else connection.begin():
        installation_schema = connection.scalar(text("SELECT current_schema()"))
        connection.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended('storefronts:registry', 0))")
        )
        run_migrations(connection)
        registry = connection.scalar(text("SELECT to_regclass('storefronts')"))
        if not installation_schema or not registry:
            return
        ids = connection.scalars(text("SELECT bot_id FROM storefronts ORDER BY bot_id")).all()
        for bot_id in ids:
            scope = StorefrontScope(bot_id, installation_schema)
            set_search_path(connection, scope.schema)
            if connection.scalar(text("SELECT current_schema()")) != scope.schema:
                raise ConfigurationError("A registered storefront schema is missing.")
            run_migrations(connection)
            bind_shared_identity(connection, scope)
        set_search_path(connection, installation_schema)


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
            await connection.run_sync(upgrade_installation)
    finally:
        await engine.dispose()


existing_connection = context.config.attributes.get("connection")
if isinstance(existing_connection, Connection):
    if context.config.attributes.get("upgrade_installation"):
        upgrade_installation(existing_connection)
    else:
        run_migrations(existing_connection)
elif context.is_offline_mode():
    run_migrations_offline(Settings())
else:
    asyncio.run(run_migrations_online(Settings()))
