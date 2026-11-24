import os
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.db import create_session_factory

ROOT = Path(__file__).resolve().parents[3]


@pytest_asyncio.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    url = os.environ.get("TEST_DATABASE_URL") or dotenv_values(ROOT / ".env").get(
        "TEST_DATABASE_URL"
    )
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated PostgreSQL test database.")
    schema = f"mirana_test_{uuid4().hex}"
    setup_engine = create_async_engine(url, hide_parameters=True)
    engine = create_async_engine(
        url,
        connect_args={"server_settings": {"search_path": schema, "timezone": "UTC"}},
        hide_parameters=True,
    )
    try:
        async with setup_engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
        try:
            async with engine.begin() as connection:
                await connection.run_sync(_upgrade)
            yield create_session_factory(engine)
        finally:
            await engine.dispose()
            async with setup_engine.begin() as connection:
                await connection.execute(DropSchema(schema, cascade=True))
    finally:
        await setup_engine.dispose()


def _upgrade(connection: Connection) -> None:
    config = Config(str(ROOT / "alembic.ini"), attributes={"connection": connection})
    command.upgrade(config, "head")
