import hmac

from aiogram.types import Update
from fastapi import APIRouter, Request, Response
from pydantic import SecretStr, ValidationError
from starlette.requests import ClientDisconnect

from app.bot.dispatcher import BotRuntime

router = APIRouter()
_MAX_UPDATE_BYTES = 256 * 1024


@router.post("/tg/webhook", include_in_schema=False)
async def telegram_webhook(request: Request) -> Response:
    runtime: BotRuntime | None = request.app.state.bot_runtime
    if runtime is None:
        return Response(status_code=404)
    secret: SecretStr = request.app.state.telegram_webhook_secret
    tokens = request.headers.getlist("X-Telegram-Bot-Api-Secret-Token")
    if len(tokens) != 1 or not hmac.compare_digest(
        tokens[0].encode(), secret.get_secret_value().encode()
    ):
        return Response(status_code=403)
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > _MAX_UPDATE_BYTES:
                return Response(status_code=413)
            body.extend(chunk)
        update = Update.model_validate_json(bytes(body), context={"bot": runtime.bot})
    except (ClientDisconnect, ValidationError):
        return Response(status_code=400)
    await runtime.dispatcher.feed_update(runtime.bot, update)
    return Response(status_code=200)
