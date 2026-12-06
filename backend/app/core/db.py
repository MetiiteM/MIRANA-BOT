import asyncio

from asyncpg import PostgresError  # type: ignore[import-untyped]
from sqlalchemy import MetaData, func, make_url, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.core.storefront import IDENTITY_SCHEMA, StorefrontScope

DATABASE_ERRORS: tuple[type[Exception], ...] = (
    SQLAlchemyError,
    PostgresError,
    OSError,
    TimeoutError,
)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def create_engine(settings: Settings, *, pooled: bool = True) -> AsyncEngine:
    if settings.database_url is None:
        raise ConfigurationError("Set DATABASE_URL before connecting to PostgreSQL.")
    url = make_url(settings.database_url.get_secret_value())
    server_settings = {"timezone": "UTC"}
    scope = settings.storefront
    if scope is not None:
        server_settings["search_path"] = scope.schema
    options = {"timeout": 5, "server_settings": server_settings}
    if pooled:
        if scope is not None:
            engine = create_async_engine(
                url,
                pool_size=2,
                max_overflow=2,
                pool_pre_ping=True,
                hide_parameters=True,
                connect_args=options,
            )
        else:
            engine = create_async_engine(
                url, pool_pre_ping=True, hide_parameters=True, connect_args=options
            )
    else:
        engine = create_async_engine(
            url, poolclass=NullPool, hide_parameters=True, connect_args=options
        )
    if scope is not None:
        engine.update_execution_options(
            schema_translate_map={IDENTITY_SCHEMA: scope.installation_schema}, storefront=scope
        )
    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    scope: StorefrontScope | None = engine.get_execution_options().get("storefront")
    if scope is None:
        engine = engine.execution_options(schema_translate_map={IDENTITY_SCHEMA: None})
    return async_sessionmaker(engine, expire_on_commit=False, info={"storefront": scope})


async def lock_key(session: AsyncSession, namespace: str, key: str) -> None:
    scope: StorefrontScope | None = session.info.get("storefront")
    if scope and namespace not in {"storefronts", "payment-card-owner", "external-service-owner"}:
        namespace = f"{scope.schema}:{namespace}"
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"{namespace}:{key}", 0)))
    )


async def database_is_ready(engine: AsyncEngine) -> bool:
    try:
        async with asyncio.timeout(5), engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except DATABASE_ERRORS:
        return False
    return True
