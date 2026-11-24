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
    options = {"timeout": 5, "server_settings": {"timezone": "UTC"}}
    if pooled:
        return create_async_engine(
            url, pool_pre_ping=True, hide_parameters=True, connect_args=options
        )
    return create_async_engine(url, poolclass=NullPool, hide_parameters=True, connect_args=options)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def lock_key(session: AsyncSession, namespace: str, key: str) -> None:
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
