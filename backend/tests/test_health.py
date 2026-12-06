import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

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
    monkeypatch.setattr(main, "create_session_factory", lambda _: async_sessionmaker())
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


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.asyncio
async def test_embedded_polling_respects_release_pause_and_web_lifespan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, paused: bool
) -> None:
    pause_file = tmp_path / "paused"
    monkeypatch.setenv("MIRANA_PAUSE_FILE", str(pause_file))
    if paused:
        pause_file.touch()
    engine = SimpleNamespace(dispose=AsyncMock())
    monkeypatch.setattr(main, "create_engine", lambda settings: engine)
    monkeypatch.setattr(main, "create_session_factory", lambda _: async_sessionmaker())
    monkeypatch.setattr(main, "database_is_ready", AsyncMock(return_value=True))
    started = asyncio.Event()
    stopped = asyncio.Event()
    closed = asyncio.Event()

    @asynccontextmanager
    async def bot_session():
        yield
        closed.set()

    async def start_polling(bot, **options):
        assert options["handle_signals"] is False
        assert options["close_bot_session"] is False
        started.set()
        await stopped.wait()

    dispatcher = SimpleNamespace(
        resolve_used_update_types=lambda: ["message"],
        start_polling=start_polling,
        stop_polling=AsyncMock(side_effect=stopped.set),
    )
    bot = SimpleNamespace(
        session=bot_session(),
        get_webhook_info=AsyncMock(return_value=SimpleNamespace(url="")),
    )
    monkeypatch.setattr(
        main,
        "build_bot",
        lambda settings, sessions: SimpleNamespace(bot=bot, dispatcher=dispatcher),
    )
    app = main.create_app(
        Settings(
            database_url="postgresql+asyncpg://localhost/test_db", telegram_polling_in_web=True
        )
    )
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/readyz")).status_code == 200
        assert (await client.post("/tg/webhook")).status_code == 404
        if paused:
            assert not started.is_set()
        else:
            await asyncio.wait_for(started.wait(), timeout=2)
    assert dispatcher.stop_polling.await_count == int(not paused)
    assert closed.is_set()
    engine.dispose.assert_awaited_once()
