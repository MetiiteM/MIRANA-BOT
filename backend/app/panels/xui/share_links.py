import asyncio
import base64
import binascii
import json
from urllib.parse import quote, unquote, urlsplit

import httpx

_MAX_BODY = 64 * 1024
_MAX_LINK = 1800


def _decode(value: str) -> str:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True).decode()


def _matches(link: str, client_id: str) -> bool:
    try:
        parsed = urlsplit(link)
        if parsed.scheme == "vmess":
            value = json.loads(_decode(link.removeprefix("vmess://")))
            return isinstance(value, dict) and value.get("id") == client_id
        if parsed.scheme in {"vless", "trojan", "hysteria2", "hy2"}:
            return bool(parsed.hostname and unquote(parsed.username or "") == client_id)
        if parsed.scheme == "ss" and parsed.hostname:
            if parsed.password is not None:
                return unquote(parsed.password) == client_id
            if parsed.username:
                return _decode(unquote(parsed.username)).partition(":")[2] == client_id
            body = link.removeprefix("ss://").partition("#")[0]
            return _decode(body).rpartition("@")[0].partition(":")[2] == client_id
    except (ValueError, binascii.Error):
        return False
    return False


def config_from_subscription(payload: bytes, client_id: str) -> str | None:
    try:
        body = payload.decode("utf-8-sig").strip()
        if "://" not in body:
            body = _decode("".join(body.split()))
    except (ValueError, binascii.Error):
        return None
    return next(
        (
            line
            for raw in body.splitlines()
            if (line := raw.strip())
            and len(line.encode()) <= _MAX_LINK
            and not any(char.isspace() or not char.isprintable() for char in line)
            and _matches(line, client_id)
        ),
        None,
    )


async def fetch_config(url: str, client_id: str) -> str | None:
    try:
        async with asyncio.timeout(6), httpx.AsyncClient(trust_env=False) as client:
            async with client.stream("GET", url, headers={"Accept": "text/plain"}) as response:
                if response.status_code != 200:
                    return None
                payload = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    if len(payload) + len(chunk) > _MAX_BODY:
                        return None
                    payload.extend(chunk)
    except (httpx.HTTPError, TimeoutError, ValueError):
        return None
    return config_from_subscription(bytes(payload), client_id)


def with_display_name(link: str, name: str) -> str:
    if link.startswith("vmess://"):
        try:
            config = json.loads(_decode(link.removeprefix("vmess://")))
        except (ValueError, binascii.Error):
            return link
        if not isinstance(config, dict):
            return link
        config["ps"] = name
        encoded = json.dumps(config, ensure_ascii=False, separators=(",", ":")).encode()
        return "vmess://" + base64.b64encode(encoded).decode()
    return f"{link.partition('#')[0]}#{quote(name, safe='')}"
