from asyncio import Task
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.admin.deps import PREFIX
from app.api.admin.router import router as admin_router
from app.api.admin.security import AdminHeaders
from app.api.admin.storefront_scope import StorefrontRoutes
from app.api.telegram import router as telegram_router
from app.api.web_assets import DEFAULT_DIST
from app.api.web_assets import router as web_router
from app.bot.dispatcher import BotRuntime, build_bot
from app.bot.polling import embedded_polling
from app.bot.storefronts import TelegramStorefronts
from app.core.config import Settings
from app.core.db import create_engine, create_session_factory, database_is_ready
from app.core.errors import (
    AppError,
    AuthorizationError,
    ConfigurationError,
    IdempotencyConflict,
    NotFound,
)
from app.core.logging import configure_logging, correlation_id
from app.core.storefront_runtime import Storefronts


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
        app.state.settings = runtime
        app.state.web_dist = runtime.web_dist_dir or DEFAULT_DIST
        sessions = create_session_factory(engine) if engine is not None else None
        app.state.admin_sessions = sessions
        app.state.engine = engine
        app.state.bot_runtime = None
        app.state.polling_task = None
        storefronts = Storefronts(runtime, sessions) if sessions is not None else None
        app.state.storefronts = storefronts
        app.state.telegram_storefronts = None
        try:
            async with AsyncExitStack() as stack:
                if runtime.telegram_mode == "webhook":
                    if sessions is None or runtime.telegram_webhook_secret is None:
                        raise ConfigurationError(
                            "Webhook mode requires DATABASE_URL and TELEGRAM_WEBHOOK_SECRET."
                        )
                    bot: BotRuntime = build_bot(runtime, sessions)
                    app.state.bot_runtime = bot
                    app.state.telegram_webhook_secret = runtime.telegram_webhook_secret
                    await stack.enter_async_context(bot.bot.session)
                    await bot.dispatcher.emit_startup(bot=bot.bot)
                    stack.push_async_callback(bot.dispatcher.emit_shutdown, bot=bot.bot)
                elif runtime.telegram_polling_in_web:
                    if sessions is None:
                        raise ConfigurationError("Embedded polling requires DATABASE_URL.")
                    polling_bot = build_bot(runtime, sessions)
                    app.state.polling_task = await stack.enter_async_context(
                        embedded_polling(polling_bot)
                    )
                if (
                    storefronts is not None
                    and runtime.app_encryption_key is not None
                    and (runtime.telegram_mode == "webhook" or runtime.telegram_polling_in_web)
                ):
                    telegram = TelegramStorefronts(storefronts)
                    app.state.telegram_storefronts = telegram
                    await stack.enter_async_context(telegram.running())
                yield
        finally:
            if storefronts is not None:
                await storefronts.close()
            if engine is not None:
                await engine.dispose()

    app = FastAPI(
        title="Mirana Bot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(CorrelationMiddleware)
    app.add_middleware(AdminHeaders)
    app.add_middleware(StorefrontRoutes)
    app.include_router(telegram_router)
    app.include_router(admin_router)
    app.include_router(web_router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith(PREFIX + "/"):
            return JSONResponse({"detail": "Invalid administrator request."}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(AppError)
    async def operation_error(request: Request, error: AppError) -> JSONResponse:
        if not request.url.path.startswith(PREFIX + "/"):
            raise error
        if isinstance(error, AuthorizationError):
            status, message = 403, "Administrator permission required."
        elif isinstance(error, NotFound):
            status, message = 404, "Record not found."
        elif isinstance(error, IdempotencyConflict):
            status, message = 409, "The operation key is already in use."
        else:
            status, message = 400, "The requested operation could not be applied."
        return JSONResponse({"detail": message}, status_code=status)

    @app.exception_handler(IntegrityError)
    async def database_conflict(request: Request, error: IntegrityError) -> JSONResponse:
        if not request.url.path.startswith(PREFIX + "/"):
            raise error
        return JSONResponse({"detail": "A conflicting record exists."}, status_code=409)

    @app.get("/healthz")
    async def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readiness(request: Request) -> JSONResponse:
        engine: AsyncEngine | None = request.app.state.engine
        polling_task: Task[None] | None = request.app.state.polling_task
        if (
            engine is not None
            and (polling_task is None or not polling_task.done())
            and await database_is_ready(engine)
        ):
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
