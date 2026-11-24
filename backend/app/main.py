from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.telegram import router as telegram_router
from app.bot.dispatcher import BotRuntime, build_bot
from app.core.config import Settings
from app.core.db import create_engine, create_session_factory, database_is_ready
from app.core.errors import ConfigurationError
from app.core.logging import configure_logging, correlation_id


class CorrelationMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(uuid4())
        context = correlation_id.set(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            correlation_id.reset(context)


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runtime = settings if settings is not None else Settings()
        configure_logging(runtime)
        engine = create_engine(runtime) if runtime.database_url else None
        app.state.engine = engine
        app.state.bot_runtime = None
        try:
            if runtime.telegram_mode == "webhook":
                if engine is None or runtime.telegram_webhook_secret is None:
                    raise ConfigurationError(
                        "Webhook mode requires DATABASE_URL and TELEGRAM_WEBHOOK_SECRET."
                    )
                bot: BotRuntime = build_bot(runtime, create_session_factory(engine))
                app.state.bot_runtime = bot
                app.state.telegram_webhook_secret = runtime.telegram_webhook_secret
                async with bot.bot.session:
                    await bot.dispatcher.emit_startup(bot=bot.bot)
                    try:
                        yield
                    finally:
                        await bot.dispatcher.emit_shutdown(bot=bot.bot)
            else:
                yield
        finally:
            if engine is not None:
                await engine.dispose()

    app = FastAPI(
        title="Mirana Bot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(CorrelationMiddleware)
    app.include_router(telegram_router)

    @app.get("/healthz")
    async def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readiness(request: Request) -> JSONResponse:
        engine: AsyncEngine | None = request.app.state.engine
        if engine is not None and await database_is_ready(engine):
            return JSONResponse({"status": "ready"})
        return JSONResponse({"status": "unavailable"}, status_code=503)

    return app


app = create_app()


def main() -> None:
    settings = Settings()
    configure_logging(settings)
    uvicorn.run(create_app(settings), port=settings.api_port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
