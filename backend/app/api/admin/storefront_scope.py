import re

from fastapi import HTTPException, Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings
from app.core.storefront_runtime import ScopeConnection, Storefronts

_PREFIX = "/api/admin/bots/"
_SCOPED = re.compile(r"/api/admin/bots/([1-9][0-9]{4,15})(/.+)")


class StorefrontRoutes:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith(_PREFIX):
            match = _SCOPED.fullmatch(scope["path"])
            if match is None or match[2].startswith(("/bots/", "//")):
                await JSONResponse({"detail": "Storefront not found."}, status_code=404)(
                    scope, receive, send
                )
                return
            route = match[2].split("/", 2)[1]
            if route in {"admins", "roles", "permissions", "operators", "storefronts"}:
                await JSONResponse(
                    {"detail": "Use the main bot for installation settings."}, status_code=404
                )(scope, receive, send)
                return
            scope = {
                **scope,
                "path": f"/api/admin{match[2]}",
                "state": {**scope.get("state", {}), "storefront_id": int(match[1])},
            }
        await self.app(scope, receive, send)


async def scope_connection(request: Request) -> ScopeConnection | None:
    bot_id: int | None = getattr(request.state, "storefront_id", None)
    if bot_id is None:
        return None
    cached: ScopeConnection | None = getattr(request.state, "storefront_connection", None)
    if cached is not None:
        return cached
    registry: Storefronts | None = request.app.state.storefronts
    if registry is None:
        raise HTTPException(503, "Database is unavailable.")
    connection = await registry.resolve(bot_id)
    if connection is None:
        raise HTTPException(404, "Storefront not found.")
    request.state.storefront_connection = connection
    return connection


def current_settings(request: Request) -> Settings:
    connection: ScopeConnection | None = getattr(request.state, "storefront_connection", None)
    if connection is not None:
        return connection.settings
    settings: Settings = request.app.state.settings
    return settings
