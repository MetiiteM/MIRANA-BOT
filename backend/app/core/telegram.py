from dataclasses import dataclass

import httpx

from app.core.config import Settings


@dataclass(frozen=True)
class TelegramCheck:
    ok: bool
    detail: str


async def check_telegram(settings: Settings) -> TelegramCheck:
    proxy = settings.telegram_proxy_url
    bot_token = settings.telegram_bot_token
    base_url = str(settings.telegram_api_base_url).rstrip("/")
    check_url = f"{base_url}/bot{bot_token.get_secret_value()}/getMe" if bot_token else base_url

    try:
        async with httpx.AsyncClient(
            proxy=proxy.get_secret_value() if proxy else None,
            timeout=8,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            response = await client.get(check_url)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
        return TelegramCheck(False, f"Telegram request failed ({type(error).__name__}).")

    if bot_token is None:
        if response.status_code == 407 or response.is_server_error:
            return TelegramCheck(
                False, f"Telegram reachability check failed (HTTP {response.status_code})."
            )
        return TelegramCheck(
            True, f"Telegram HTTP endpoint responded (HTTP {response.status_code})."
        )

    if response.status_code == 200:
        try:
            body = response.json()
        except ValueError:
            return TelegramCheck(False, "Telegram returned an invalid getMe response.")
        if isinstance(body, dict) and body.get("ok") is True:
            return TelegramCheck(True, "Telegram getMe succeeded for the configured bot.")
    return TelegramCheck(False, f"Telegram getMe failed (HTTP {response.status_code}).")
