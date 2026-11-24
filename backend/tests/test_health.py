from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

from app import main
from app.core.config import Settings


@pytest.mark.asyncio
async def test_liveness_without_a_database_and_request_id() -> None:
    app = main.create_app(Settings())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        health = await client.get("/healthz", headers={"X-Request-ID": "caller-controlled-value"})
        ready = await client.get("/readyz")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert UUID(health.headers["X-Request-ID"]).version == 4
    assert ready.headers["X-Request-ID"] != health.headers["X-Request-ID"]
    assert ready.status_code == 503
    assert ready.json() == {"status": "unavailable"}


@pytest.mark.parametrize(("db_ready", "status"), [(True, 200), (False, 503)])
@pytest.mark.asyncio
async def test_readiness_uses_and_disposes_lifespan_engine(
    monkeypatch: pytest.MonkeyPatch, db_ready: bool, status: int
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/test_db")
    engine = SimpleNamespace(dispose=AsyncMock())
    probe = AsyncMock(return_value=db_ready)
    monkeypatch.setattr(main, "create_engine", lambda settings: engine)
    monkeypatch.setattr(main, "database_is_ready", probe)
    app = main.create_app(Settings())
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.get("/readyz")
    assert response.status_code == status
    probe.assert_awaited_once_with(engine)
    engine.dispose.assert_awaited_once()
