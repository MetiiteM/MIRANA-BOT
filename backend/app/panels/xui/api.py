import asyncio
import json
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal, cast

import httpx
import pyotp
from pydantic import JsonValue

from app.panels.base import (
    PanelAuthenticationError,
    PanelConfigurationError,
    PanelRejected,
    PanelResponseError,
    PanelUnavailable,
    PanelWriteUncertain,
)
from app.panels.xui.config import XuiCredentials, base_url

_AUTH_FAILURE = {401, 403, 404}
_TRANSIENT = {408, 429, 500, 502, 503, 504}
_MAX_BYTES = 16 * 1024 * 1024


@asynccontextmanager
async def open_api(
    url: str,
    credentials: XuiCredentials,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator["XuiAPI"]:
    try:
        tls = (
            ssl.create_default_context(cafile=str(credentials.ca_file))
            if credentials.ca_file
            else True
        )
        client = httpx.AsyncClient(
            base_url=base_url(url) + "/",
            verify=tls,
            timeout=8,
            proxy=credentials.proxy_url.get_secret_value() if credentials.proxy_url else None,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        )
    except (OSError, ValueError, httpx.InvalidURL):
        raise PanelConfigurationError("Invalid 3x-ui connection settings.") from None
    async with client:
        yield XuiAPI(client, credentials)


class XuiAPI:
    def __init__(self, client: httpx.AsyncClient, credentials: XuiCredentials) -> None:
        self._client = client
        self._credentials = credentials
        self._session_lock = asyncio.Lock()
        self._generation = 0

    async def _login(self, stale_generation: int) -> None:
        credentials = self._credentials
        if credentials.session_cookie is not None:
            if stale_generation >= 0:
                raise PanelAuthenticationError(
                    "The supplied 3x-ui session was rejected or expired."
                )
            return
        async with self._session_lock:
            if self._generation > stale_generation and self._generation > 0:
                return
            if credentials.username is None or credentials.password is None:
                raise PanelConfigurationError("Panel login credentials are missing.")
            data: dict[str, JsonValue] = {
                "username": credentials.username.get_secret_value(),
                "password": credentials.password.get_secret_value(),
            }
            if credentials.totp_secret is not None:
                data["twoFactorCode"] = pyotp.TOTP(credentials.totp_secret.get_secret_value()).now()
            try:
                self._client.cookies.clear()
                status, body = await self._send("POST", "login", data, {})
                result = _envelope(body) if status == 200 else None
            except (httpx.HTTPError, TimeoutError):
                raise PanelUnavailable("Could not reach the 3x-ui login endpoint.") from None
            except (PanelResponseError, PanelWriteUncertain):
                raise PanelAuthenticationError(
                    "Unexpected response from the 3x-ui login endpoint."
                ) from None
            if (
                result is None
                or result["success"] is not True
                or not self._client.cookies.get("3x-ui")
            ):
                self._client.cookies.clear()
                raise PanelAuthenticationError(
                    "3x-ui rejected the login or returned no session cookie."
                )
            self._generation += 1

    async def _send(
        self,
        method: Literal["GET", "POST"],
        path: str,
        payload: dict[str, JsonValue] | None,
        headers: dict[str, str],
    ) -> tuple[int, bytes]:
        async with (
            asyncio.timeout(12),
            self._client.stream(method, path, json=payload, headers=headers) as response,
        ):
            if response.status_code != 200:
                return response.status_code, b""
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                if len(body) + len(chunk) > _MAX_BYTES:
                    if method == "POST":
                        raise PanelWriteUncertain("The write response exceeded the response limit.")
                    raise PanelResponseError("The panel response exceeded the response limit.")
                body.extend(chunk)
            return response.status_code, bytes(body)

    async def request(
        self,
        method: Literal["GET", "POST"],
        path: str,
        payload: dict[str, JsonValue] | None = None,
    ) -> JsonValue:
        await self._login(-1)
        cookie = self._credentials.session_cookie
        headers = {"Cookie": f"3x-ui={cookie.get_secret_value()}"} if cookie else {}
        attempts_left = 2 if method == "GET" else 0
        refreshed = False
        while True:
            generation = self._generation
            try:
                status, body = await self._send(method, path, payload, headers)
            except (httpx.HTTPError, TimeoutError):
                status, body = None, b""
            if status in _AUTH_FAILURE:
                if refreshed:
                    raise PanelAuthenticationError("3x-ui rejected the authenticated API request.")
                await self._login(generation)
                refreshed = True
                continue
            if status is None or status in _TRANSIENT:
                if method == "POST":
                    raise PanelWriteUncertain(
                        "The outcome of the 3x-ui write could not be confirmed."
                    )
                if attempts_left == 0:
                    raise PanelUnavailable("The 3x-ui API is unavailable.")
                await asyncio.sleep(0.25 * 2 ** (2 - attempts_left))
                attempts_left -= 1
                continue
            if status != 200:
                raise PanelResponseError(f"Unexpected 3x-ui HTTP status {status}.")
            try:
                result = _envelope(body)
            except PanelResponseError:
                if method == "POST":
                    raise PanelWriteUncertain(
                        "The panel returned an invalid write response."
                    ) from None
                raise
            if result["success"] is False:
                raise PanelRejected("3x-ui rejected the operation.")
            return result.get("obj")


def _envelope(body: bytes) -> dict[str, JsonValue]:
    try:
        parsed = json.loads(body)
    except (UnicodeError, ValueError, RecursionError):
        raise PanelResponseError("The panel did not return a valid JSON response.") from None
    if not isinstance(parsed, dict) or type(parsed.get("success")) is not bool:
        raise PanelResponseError("The panel did not return the expected API envelope.")
    return cast(dict[str, JsonValue], parsed)
