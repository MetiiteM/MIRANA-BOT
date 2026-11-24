"""Capture sanitized samples from the 3x-ui v2.9.4 read-only API."""

import argparse
import asyncio
import getpass
import json
import re
import ssl
import warnings
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from tempfile import mkdtemp
from time import time
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from pydantic import JsonValue

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "backend/tests/fixtures/xui_2_9_4"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_COOKIE_FILE_CHARS = 256 * 1024
SAMPLE_SIZE = 2

FIELDS = frozenset(
    """
    success msg obj id inboundId userId up down allTime total totalGB expiryTime enable port
    protocol settings streamSettings sniffing remark listen tag trafficReset lastTrafficResetTime
    clientStats clients email uuid subId tgId password auth flow limitIp reset comment created_at
    updated_at network security acceptProxyProtocol destOverrides enabled routeOnly metadataOnly
    decryption encryption fallbacks method tlsSettings realitySettings wsSettings grpcSettings
    tcpSettings httpSettings xhttpSettings kcpSettings quicSettings sockopt host path headers
    serverName serverNames target dest privateKey publicKey shortIds fingerprint spiderX
    alpn certificates certificateFile keyFile show version xray state errorMsg cpu cpuCores
    logicalPro cpuSpeedMhz mem swap disk current uptime loads tcpCount udpCount netIO netTraffic
    sent recv publicIP ipv4 ipv6 appStats threads
""".split()
)

ENUM_VALUES = {
    "protocol": frozenset(
        (
            "vless vmess trojan shadowsocks wireguard socks http dokodemo-door "
            "tunnel mixed hysteria hysteria2 tuic"
        ).split()
    ),
    "network": frozenset(
        "tcp raw ws grpc http httpupgrade xhttp kcp quic hysteria splithttp".split()
    ),
    "security": frozenset({"none", "tls", "reality"}),
    "flow": frozenset({"xtls-rprx-vision", "xtls-rprx-vision-udp443"}),
    "state": frozenset({"running", "stop", "error"}),
}


class DiscoveryError(Exception):
    """A discovery error whose description is safe to display."""


class FixtureSanitizer:
    def __init__(self) -> None:
        self.identities: dict[str, dict[str | int, int]] = {}

    def identity(self, kind: str, value: str | int) -> int:
        known = self.identities.setdefault(kind, {})
        return known.setdefault(value, len(known) + 1)

    def sanitize(
        self, value: JsonValue, field: str = "", parent: str = "", depth: int = 0
    ) -> JsonValue:
        if depth > 20:
            return None
        if isinstance(value, dict):
            section = "clientStats" if {"inboundId", "email"}.issubset(value) else field
            return {
                key if key in FIELDS else f"redacted_field_{index}": self.sanitize(
                    child, key, section, depth + 1
                )
                for index, (key, child) in enumerate(value.items(), 1)
            }
        if isinstance(value, list):
            return [self.sanitize(item, field, parent, depth + 1) for item in value[:SAMPLE_SIZE]]
        if isinstance(value, str):
            return self.sanitize_string(value, field, parent, depth)
        if isinstance(value, bool) or value is None:
            return value
        if not value:
            return 0.0 if isinstance(value, float) else 0
        if isinstance(value, float):
            return 1.25 if value > 0 else -1.25
        if field == "inboundId" or (field == "id" and parent not in {"clients", "clientStats"}):
            return self.identity("inbound", value)
        if field == "id":
            return self.identity("traffic", value)
        if field in {"expiryTime", "lastTrafficResetTime", "created_at", "updated_at"}:
            return 1_900_000_000_000 if value > 0 else -86_400_000
        if field == "port":
            return 12345
        return 1024 if value > 0 else -1024

    def sanitize_string(self, value: str, field: str, parent: str, depth: int) -> str:
        if not value:
            return ""
        if field in {"settings", "streamSettings", "sniffing"}:
            try:
                decoded = json.loads(value)
            except (ValueError, RecursionError):
                return "[redacted]"
            if isinstance(decoded, dict | list):
                return json.dumps(self.sanitize(decoded, field, parent, depth + 1))
        if field == "email":
            return f"client-{self.identity('email', value)}@example.invalid"
        if field == "uuid" or (field == "id" and parent == "clients"):
            return str(UUID(int=self.identity("client", value)))
        if field == "subId":
            return f"fixture-sub-{self.identity('subscription', value)}"
        if field == "version" and re.fullmatch(r"v?\d{1,3}(?:\.\d{1,3}){2}", value):
            return value
        return value if value in ENUM_VALUES.get(field, ()) else "[redacted]"


@dataclass(frozen=True)
class Probe:
    name: str
    template: str
    path: str


def probes(inbound_id: int | None, client_email: str | None) -> list[Probe]:
    result = [Probe("server_status", "panel/api/server/status", "panel/api/server/status")]
    if inbound_id is None:
        result.append(Probe("inbound_list", "panel/api/inbounds/list", "panel/api/inbounds/list"))
    else:
        if not 1 <= inbound_id <= (2**63 - 1):
            raise DiscoveryError("Inbound ID must be a positive integer in the supported range.")
        result.append(
            Probe(
                "inbound_detail",
                "panel/api/inbounds/get/{id}",
                f"panel/api/inbounds/get/{inbound_id}",
            )
        )
    if client_email is not None:
        if client_email in {".", ".."} or not re.fullmatch(
            r"[A-Za-z0-9_.@+-]{1,128}", client_email
        ):
            raise DiscoveryError("Enter a valid existing test client label.")
        base = "panel/api/inbounds/getClientTraffics"
        result.append(
            Probe("client_traffic", f"{base}/{{email}}", f"{base}/{quote(client_email, safe='')}")
        )
    return result


def panel_base_url(value: str) -> str:
    try:
        url = urlsplit(value)
        host = url.hostname
        port = url.port
    except ValueError:
        raise DiscoveryError("Invalid panel base URL.") from None
    if (
        not host
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
    ):
        raise DiscoveryError("Enter a panel base URL without credentials, query or fragment.")
    if port is not None and port == 0:
        raise DiscoveryError("Invalid panel port.")
    if not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", url.path) or {".", ".."}.intersection(
        url.path.split("/")
    ):
        raise DiscoveryError("Enter the panel base path without encoded or relative path segments.")
    if url.scheme == "http":
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise DiscoveryError("HTTP is supported only for a local loopback tunnel.")
    elif url.scheme != "https":
        raise DiscoveryError("Use an HTTPS panel URL or a local loopback tunnel.")
    try:
        normalized = httpx.URL(value)
    except httpx.InvalidURL:
        raise DiscoveryError("Invalid panel base URL.") from None
    if not normalized.is_absolute_url:
        raise DiscoveryError("Invalid panel base URL.")
    return str(normalized).rstrip("/")


def cookie_header(value: str) -> str:
    cookie = value.strip().removeprefix("3x-ui=")
    if not re.fullmatch(r"[\x21\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]{1,8192}", cookie):
        raise DiscoveryError(
            "Enter one 3x-ui cookie value, or run with --cookie-file for a cookies.txt export."
        )
    return f"3x-ui={cookie}"


def cookie_from_file(path: Path, request_url: str) -> str:
    try:
        with path.open(encoding="utf-8-sig") as file:
            text = file.read(MAX_COOKIE_FILE_CHARS + 1)
    except (OSError, UnicodeError):
        raise DiscoveryError("Unable to read the local cookies.txt export.") from None
    if len(text) > MAX_COOKIE_FILE_CHARS:
        raise DiscoveryError(
            "Export only the panel site's cookies into a smaller cookies.txt file."
        )

    url = urlsplit(request_url)
    host = url.hostname or ""
    now = time()
    matching: list[tuple[int, bool, str]] = []
    for line in text.splitlines():
        line = line.removeprefix("#HttpOnly_")
        if line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7 or parts[5] != "3x-ui":
            continue
        domain, include_subdomains, scope, secure, expiry, _, value = parts
        domain = domain.lower().lstrip(".")
        if host != domain and not (include_subdomains == "TRUE" and host.endswith(f".{domain}")):
            continue
        if not scope.startswith("/") or (
            url.path != scope and not url.path.startswith(f"{scope.rstrip('/')}/")
        ):
            continue
        if secure == "TRUE" and url.scheme != "https":
            continue
        if expiry not in {"", "0"}:
            try:
                if int(expiry) <= now:
                    continue
            except ValueError:
                continue
        matching.append((len(scope), host == domain, value))

    if not matching:
        raise DiscoveryError(
            "The export has no current 3x-ui cookie for this panel address. "
            "Check the address or export a fresh cookie."
        )
    _, _, selected = max(matching, key=lambda item: (item[0], item[1]))
    return cookie_header(selected)


async def fetch(client: httpx.AsyncClient, url: str) -> tuple[int, dict[str, JsonValue]]:
    try:
        async with (
            asyncio.timeout(12),
            client.stream("GET", url, follow_redirects=False) as response,
        ):
            if response.status_code != 200:
                raise DiscoveryError(f"HTTP {response.status_code}")
            media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type != "application/json" and not media_type.endswith("+json"):
                raise DiscoveryError("Expected JSON response")
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise DiscoveryError("Response exceeds the capture limit. Use --inbound-id.")
                body.extend(chunk)
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError) as error:
        raise DiscoveryError(f"Request failed ({type(error).__name__})") from None

    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise DiscoveryError("Invalid JSON response") from None
    if not isinstance(payload, dict) or payload.get("success") is not True or "obj" not in payload:
        raise DiscoveryError("Unexpected or unsuccessful API response")
    return response.status_code, payload


def save_json(path: Path, payload: JsonValue) -> None:
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


async def capture(
    client: httpx.AsyncClient,
    base: str,
    requested: list[Probe],
    output: Path,
    *,
    subscription_enabled: bool | None,
) -> bool:
    sanitizer = FixtureSanitizer()
    results: list[JsonValue] = []
    ok = True
    for probe in requested:
        entry: dict[str, JsonValue] = {
            "method": "GET",
            "path_template": f"/{probe.template}",
            "name": probe.name,
        }
        try:
            status, payload = await fetch(client, f"{base}/{probe.path}")
        except DiscoveryError as error:
            entry["error"] = str(error)
            results.append(entry)
            print(f"{probe.name}: {error}")
            ok = False
            break
        fixture = f"{probe.name}.json"
        save_json(output / fixture, sanitizer.sanitize(payload))
        entry.update({"http_status": status, "fixture": fixture})
        results.append(entry)
        print(f"{probe.name}: HTTP {status}")

    if subscription_enabled is not None:
        save_json(
            output / "subscription_observation.json",
            {
                "source": "operator_observation",
                "subEnable": subscription_enabled,
            },
        )
    save_json(
        output / "manifest.json",
        {
            "target_version": "v2.9.4",
            "auth": "session_cookie",
            "results": results,
            "subscription_observed": subscription_enabled is not None,
        },
    )
    return ok


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cookie-file",
        type=Path,
        help="Read the session from a local Netscape cookies.txt export.",
    )
    parser.add_argument(
        "--inbound-id", type=int, help="Read one known inbound instead of requesting the full list."
    )
    parser.add_argument(
        "--client-traffic", action="store_true", help="Prompt for an existing test client's label."
    )
    parser.add_argument(
        "--ca-file", type=Path, help="Use a trusted private CA for TLS verification."
    )
    parser.add_argument(
        "--subscription-enabled",
        action=argparse.BooleanOptionalAction,
        help="Record the switch state already visible in the panel.",
    )
    return parser.parse_args()


async def run(args: argparse.Namespace) -> int:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        base = panel_base_url(getpass.getpass("3x-ui base URL (hidden): ").strip())
        email = (
            getpass.getpass("Existing test client label (hidden): ").strip()
            if args.client_traffic
            else None
        )
        requested = probes(args.inbound_id, email)
        if args.cookie_file is not None:
            cookie = cookie_from_file(args.cookie_file, f"{base}/{requested[0].path}")
        else:
            cookie = cookie_header(getpass.getpass("Existing 3x-ui cookie value (hidden): "))
    tls = ssl.create_default_context(cafile=str(args.ca_file)) if args.ca_file else True
    FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="capture-", dir=FIXTURE_ROOT))
    async with httpx.AsyncClient(
        verify=tls,
        trust_env=False,
        follow_redirects=False,
        timeout=8,
        headers={"Cookie": cookie, "Accept": "application/json", "Accept-Encoding": "identity"},
    ) as client:
        ok = await capture(
            client, base, requested, output, subscription_enabled=args.subscription_enabled
        )
    print(f"Review the generated fixtures in backend/tests/fixtures/xui_2_9_4/{output.name}/")
    return int(not ok)


def main() -> int:
    try:
        return asyncio.run(run(parse_args()))
    except DiscoveryError as error:
        print(error)
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("Discovery requires an interactive terminal and hidden input.")
    except OSError as error:
        print(f"Local file or certificate operation failed ({type(error).__name__}).")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
