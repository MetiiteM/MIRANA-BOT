from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.admin.deps import PREFIX

_LIMIT = 256 * 1024


class AdminHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(PREFIX + "/"):
            await self.app(scope, receive, send)
            return

        async def headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                values = MutableHeaders(scope=message)
                values["Cache-Control"] = "no-store"
                values["Content-Security-Policy"] = (
                    "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
                )
                values["X-Content-Type-Options"] = "nosniff"
                values["X-Frame-Options"] = "DENY"
                values["Referrer-Policy"] = "no-referrer"
                if scope.get("scheme") == "https":
                    values["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        length = Headers(scope=scope).get("content-length")
        if length and (
            not length.isascii()
            or not length.isdecimal()
            or len(length) > 7
            or int(length) > _LIMIT
        ):
            await JSONResponse(
                {"detail": "Administrator request body is too large."}, status_code=413
            )(
                scope,
                receive,
                headers,
            )
            return
        received = 0

        async def bounded() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > _LIMIT:
                    raise HTTPException(413, "Administrator request body is too large.")
            return message

        await self.app(scope, bounded, headers)
