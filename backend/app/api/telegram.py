import hmac
from typing import Annotated

from aiogram.types import Update
from fastapi import APIRouter, Path, Request, Response
from pydantic import SecretStr, ValidationError
from starlette.requests import ClientDisconnect

from app.bot.dispatcher import BotRuntime
from app.bot.storefronts import TelegramStorefronts

router = APIRouter()
_MAX_UPDATE_BYTES = 256 * 1024


@router.post("/tg/webhook", include_in_schema=False)
async def telegram_webhook(request: Request) -> Response:
    runtime: BotRuntime | None = request.app.state.bot_runtime
    if runtime is None:
        return Response(status_code=404)
    secret: SecretStr = request.app.state.telegram_webhook_secret
    if not _authorized(request, secret):
        return Response(status_code=403)
    return await _deliver(request, runtime)


@router.post("/tg/webhook/{bot_id}", include_in_schema=False)
async def storefront_webhook(
    request: Request, bot_id: Annotated[int, Path(gt=0, le=9_007_199_254_740_991)]
) -> Response:
    storefronts: TelegramStorefronts | None = request.app.state.telegram_storefronts
    if storefronts is None:
        return Response(status_code=404)
    version = await storefronts.registry.enabled_version(bot_id)
    if version is None:
        return Response(status_code=404)
    serving = storefronts.webhooks.get(bot_id)
    if serving is None:
        return Response(status_code=503)
    runtime, connection = serving
    secret = connection.settings.telegram_webhook_secret
    if connection.credential_version != version or secret is None:
        return Response(status_code=503)
    if not _authorized(request, secret):
        return Response(status_code=403)
    return await _deliver(request, runtime)


def _authorized(request: Request, secret: SecretStr) -> bool:
    tokens = request.headers.getlist("X-Telegram-Bot-Api-Secret-Token")
    return len(tokens) == 1 and hmac.compare_digest(
        tokens[0].encode(), secret.get_secret_value().encode()
    )


async def _deliver(request: Request, runtime: BotRuntime) -> Response:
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
