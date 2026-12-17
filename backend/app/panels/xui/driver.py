import asyncio
import hmac
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from urllib.parse import SplitResult, quote, urlsplit
from uuid import UUID

import httpx
from pydantic import JsonValue

from app.core.config_name import panel_label, valid_panel_label
from app.panels.base import (
    Capability,
    ClientPatch,
    ClientRef,
    ClientState,
    CreateClient,
    InboundInfo,
    LocatedSubscription,
    PanelConfigurationError,
    PanelConflict,
    PanelError,
    PanelHealth,
    PanelLastClient,
    PanelNotFound,
    PanelRejected,
    PanelResponseError,
    PanelWriteUncertain,
    Unchanged,
    UnsupportedCapability,
    Usage,
)
from app.panels.xui.api import XuiAPI, open_api
from app.panels.xui.config import MANAGED_PROTOCOLS, XuiCredentials, base_url

_API = "panel/api/inbounds"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_DAY_MS = 86_400_000
_MAX_BIGINT = 2**63 - 1
_CAPABILITIES = frozenset(
    {
        Capability.CREATE,
        Capability.RENEW,
        Capability.ADD_TRAFFIC,
        Capability.RESET,
        Capability.DEVICE_LIMIT,
        Capability.USAGE,
        Capability.DELETE,
        Capability.LOOKUP_SUBSCRIPTION,
    }
)


@asynccontextmanager
async def open_xui(
    url: str,
    credentials: XuiCredentials,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator["XuiDriver"]:
    async with open_api(url, credentials, transport=transport) as api:
        yield XuiDriver(api, credentials)


class XuiDriver:
    def __init__(self, api: XuiAPI, credentials: XuiCredentials) -> None:
        self._api = api
        self._credentials = credentials
        self._locks = tuple(asyncio.Lock() for _ in range(32))

    @property
    def capabilities(self) -> frozenset[Capability]:
        if self._credentials.subscription_base_url is not None:
            return _CAPABILITIES | {Capability.SUB_URL}
        return _CAPABILITIES

    async def health(self) -> PanelHealth:
        result = _object(await self._api.request("GET", "panel/api/server/status"))
        xray = _object(result.get("xray"))
        state = _string(xray, "state")
        if state not in {"running", "stop", "error"}:
            raise PanelResponseError("The panel returned an unknown Xray state.")
        version = xray.get("version")
        if not isinstance(version, str) or not re.fullmatch(
            r"v?[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}", version
        ):
            version = None
        return PanelHealth(state == "running", state, version)

    async def _inbounds(self) -> list[dict[str, JsonValue]]:
        return _rows(await self._api.request("GET", f"{_API}/list"))

    async def list_inbounds(self) -> list[InboundInfo]:
        inbounds = []
        for row in await self._inbounds():
            protocol = _string(row, "protocol")
            count = (
                len(_clients(row))
                if protocol in MANAGED_PROTOCOLS and row.get("settings") is not None
                else None
            )
            name, port = row.get("remark"), row.get("port")
            label = " ".join(name.replace("\0", "").split())[:128] if isinstance(name, str) else ""
            inbounds.append(
                InboundInfo(
                    id=str(_integer(row, "id")),
                    protocol=protocol,
                    enabled=_boolean(row, "enable"),
                    client_count=count,
                    name=label or None,
                    port=port
                    if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535
                    else None,
                )
            )
        return inbounds

    def _new_ref(self, request: CreateClient) -> ClientRef:
        service = str(_bounded_int(request.service_id, minimum=1))
        key = self._credentials.identity_key.get_secret_value().encode()
        credential = UUID(
            bytes=hmac.digest(key, f"client:{service}".encode(), "sha256")[:16], version=4
        )
        sub_id = hmac.digest(key, f"sub:{service}".encode(), "sha256")[:16].hex()
        fallback = self._legacy_tag(request.service_id)
        email = panel_label(request.config_name) if request.config_name else f"client-{fallback}"
        return ClientRef(str(_inbound_id(request.inbound_id)), str(credential), email, sub_id)

    def _legacy_tag(self, service_id: int) -> str:
        key = self._credentials.identity_key.get_secret_value().encode()
        return hmac.digest(key, f"email:{service_id}".encode(), "sha256")[:12].hex()

    async def _inbound(self, ref: ClientRef) -> dict[str, JsonValue]:
        _validate_ref(ref)
        remote = _object(await self._api.request("GET", f"{_API}/get/{ref.inbound_id}"))
        if str(_integer(remote, "id")) != ref.inbound_id:
            raise PanelResponseError("The panel returned a different inbound ID.")
        return remote

    async def _read_client(self, ref: ClientRef) -> dict[str, JsonValue] | None:
        return _inbound_client(await self._inbound(ref), ref)

    async def _require_client(self, ref: ClientRef) -> dict[str, JsonValue]:
        record = await self._read_client(ref)
        if record is None:
            raise PanelNotFound("The managed 3x-ui client does not exist.")
        return record

    def _lock(self, ref: ClientRef) -> asyncio.Lock:
        return self._locks[hash(ref.inbound_id) % len(self._locks)]

    async def create_client(self, request: CreateClient) -> ClientRef:
        ref = self._new_ref(request)
        async with self._lock(ref):
            inventory = await self._inbounds()
            inbound = next(
                (row for row in inventory if str(_integer(row, "id")) == ref.inbound_id), None
            )
            if inbound is None:
                raise PanelNotFound("The selected inbound does not exist.")
            protocol = _require_uuid_protocol(inbound)
            existing = _creation_match(
                inventory, ref, request, self._legacy_tag(request.service_id)
            )
            if existing is not None:
                return existing
            if not _boolean(inbound, "enable"):
                raise PanelConflict("New clients require an enabled inbound.")
            if request.flow not in {"", "xtls-rprx-vision"} or (
                protocol == "vmess" and request.flow
            ):
                raise PanelConfigurationError(
                    "Invalid client flow for the selected inbound protocol."
                )
            record: dict[str, JsonValue] = {
                "id": ref.client_id,
                "email": ref.email,
                "subId": ref.subscription_id,
                "enable": request.enabled,
                "expiryTime": _to_millis(request.expires_at),
                "totalGB": _limit(request.traffic_bytes),
                "limitIp": _limit(request.device_limit, 2**31 - 1),
                "reset": 0,
                "tgId": 0,
                "comment": request.config_name or "",
                "security": "auto" if protocol == "vmess" else "",
            }
            if request.flow:
                record["flow"] = request.flow
            try:
                await self._write_client("addClient", ref, record)
            except (PanelRejected, PanelWriteUncertain) as error:
                if await self._reconcile(ref, error) is None:
                    raise
            return ref

    async def get_client(self, ref: ClientRef) -> ClientState:
        inbound = await self._inbound(ref)
        record = _inbound_client(inbound, ref)
        if record is None:
            raise PanelNotFound("The managed 3x-ui client does not exist.")
        return _client_state(ref, record, inbound_enabled=_boolean(inbound, "enable"))

    async def lookup_subscription(self, credential: UUID | str) -> LocatedSubscription | None:
        base = self._credentials.subscription_base_url
        sub_id = None
        if isinstance(credential, str):
            sub_id = _subscription_id(base, credential)
            if sub_id is None:
                return None
        client_id = str(credential) if isinstance(credential, UUID) else None
        inventory = [
            (inbound, client)
            for inbound in await self._inbounds()
            if inbound.get("settings") is not None
            for client in _clients(inbound)
        ]
        matches = [
            (inbound, client)
            for inbound, client in inventory
            if (sub_id is not None and client.get("subId") == sub_id)
            or (
                client_id is not None
                and isinstance(identifier := client.get("id"), str)
                and identifier.lower() == client_id
            )
        ]
        if not matches:
            return None
        if len(matches) != 1:
            raise PanelConflict("The subscription credential matches multiple clients.")
        inbound, client = matches[0]
        if _string(inbound, "protocol") not in MANAGED_PROTOCOLS:
            return None
        ref = ClientRef(
            str(_integer(inbound, "id")),
            _string(client, "id"),
            _string(client, "email"),
            _string(client, "subId"),
        )
        _validate_ref(ref)
        if any(
            other is not client
            and (
                ref.subscription_id
                and other.get("subId") == ref.subscription_id
                or isinstance(identifier := other.get("id"), str)
                and identifier.lower() == ref.client_id.lower()
            )
            for _, other in inventory
        ):
            raise PanelConflict("The subscription shares credentials with another client.")
        _inbound_client(inbound, ref)
        stats = _rows(inbound.get("clientStats"))
        usage = next(
            (
                Usage(_counter(stat, "up"), _counter(stat, "down"))
                for stat in stats
                if _string(stat, "email").casefold() == ref.email.casefold()
            ),
            Usage(0, 0),
        )
        return LocatedSubscription(
            _client_state(ref, client, inbound_enabled=_boolean(inbound, "enable")),
            usage,
            self.build_subscription_url(ref) if base and ref.subscription_id else None,
        )

    async def update_client(self, ref: ClientRef, patch: ClientPatch) -> None:
        changes: dict[str, JsonValue] = {}
        if not isinstance(patch.expires_at, Unchanged):
            changes["expiryTime"] = _to_millis(patch.expires_at)
        if not isinstance(patch.traffic_bytes, Unchanged):
            changes["totalGB"] = _limit(patch.traffic_bytes)
        if not isinstance(patch.device_limit, Unchanged):
            changes["limitIp"] = _limit(patch.device_limit, 2**31 - 1)
        if not isinstance(patch.enabled, Unchanged):
            changes["enable"] = patch.enabled
        async with self._lock(ref):
            current = await self._require_client(ref)
            await self._apply(ref, current, changes)

    async def renew(self, ref: ClientRef, add_days: int) -> None:
        delta = _bounded_int(add_days, minimum=1, maximum=365_000) * _DAY_MS
        async with self._lock(ref):
            current = await self._require_client(ref)
            expiry = _integer(current, "expiryTime")
            if expiry == 0:
                raise PanelConflict("An unlimited client has no expiry to extend.")
            target = (
                -(_bounded_int(-expiry + delta, minimum=1))
                if expiry < 0
                else (_bounded_int(max(expiry, _to_millis(datetime.now(UTC))) + delta, minimum=1))
            )
            await self._apply(ref, current, {"expiryTime": target})

    async def add_traffic(self, ref: ClientRef, add_bytes: int) -> None:
        delta = _bounded_int(add_bytes, minimum=1)
        async with self._lock(ref):
            current = await self._require_client(ref)
            total = _counter(current, "totalGB")
            if total == 0:
                raise PanelConflict("An unlimited client has no traffic limit to extend.")
            await self._apply(ref, current, {"totalGB": _bounded_int(total + delta, minimum=1)})

    async def _apply(
        self,
        ref: ClientRef,
        current: dict[str, JsonValue],
        changes: dict[str, JsonValue],
    ) -> None:
        if all(current.get(key) == value for key, value in changes.items()):
            return
        try:
            await self._write_client(
                f"updateClient/{quote(ref.client_id, safe='')}", ref, {**current, **changes}
            )
        except PanelWriteUncertain as error:
            observed = await self._reconcile(ref, error)
            if observed is None or any(
                observed.get(key) != value for key, value in changes.items()
            ):
                raise

    async def _reconcile(self, ref: ClientRef, error: PanelError) -> dict[str, JsonValue] | None:
        try:
            return await self._read_client(ref)
        except PanelError:
            raise error from None

    async def _write_client(self, path: str, ref: ClientRef, data: dict[str, JsonValue]) -> None:
        await self._api.request(
            "POST",
            f"{_API}/{path}",
            {
                "id": _inbound_id(ref.inbound_id),
                "settings": json.dumps({"clients": [data]}),
            },
        )

    async def reset_traffic(self, ref: ClientRef) -> None:
        async with self._lock(ref):
            await self._require_client(ref)
            await self._api.request(
                "POST", f"{_API}/{ref.inbound_id}/resetClientTraffic/{quote(ref.email, safe='')}"
            )

    async def delete_client(self, ref: ClientRef) -> None:
        async with self._lock(ref):
            inbound = await self._inbound(ref)
            _require_uuid_protocol(inbound)
            clients = _clients(inbound)
            if _matching_client(clients, ref) is None:
                return
            if len(clients) == 1:
                raise PanelLastClient(
                    "3x-ui v2.9.4 requires at least one client to remain in an inbound."
                )
            try:
                await self._api.request(
                    "POST", f"{_API}/{ref.inbound_id}/delClient/{quote(ref.client_id, safe='')}"
                )
            except (PanelWriteUncertain, PanelRejected) as error:
                if await self._reconcile(ref, error) is not None:
                    raise

    async def get_usage_bulk(self, refs: list[ClientRef]) -> dict[ClientRef, Usage]:
        if not refs:
            return {}
        for ref in refs:
            _validate_ref(ref)
        inbounds = {str(_integer(row, "id")): row for row in await self._inbounds()}
        grouped: dict[str, dict[str, dict[str, JsonValue]]] = {}
        clients: dict[str, dict[str, dict[str, JsonValue]]] = {}
        for inbound_id in {ref.inbound_id for ref in refs} & inbounds.keys():
            row = inbounds[inbound_id]
            grouped[inbound_id] = {
                _string(stat, "email").casefold(): stat for stat in _rows(row.get("clientStats"))
            }
            clients[inbound_id] = {
                _string(client, "email").casefold(): client for client in _clients(row)
            }
        result = {}
        for ref in refs:
            label = ref.email.casefold()
            stat = grouped.get(ref.inbound_id, {}).get(label)
            client = clients.get(ref.inbound_id, {}).get(label)
            if stat is not None and client is not None:
                _verify_identity(client, ref)
                result[ref] = Usage(_counter(stat, "up"), _counter(stat, "down"))
        return result

    def build_subscription_url(self, ref: ClientRef) -> str:
        _validate_ref(ref)
        base = self._credentials.subscription_base_url
        if base is None:
            raise UnsupportedCapability("This panel has no configured subscription base URL.")
        if not ref.subscription_id:
            raise UnsupportedCapability("This client has no subscription link.")
        return f"{base}/{quote(ref.subscription_id, safe='')}"


def _object(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise PanelResponseError("Expected an object in the 3x-ui response.")
    return value


def _rows(value: JsonValue) -> list[dict[str, JsonValue]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PanelResponseError("Expected a list in the 3x-ui response.")
    return [_object(row) for row in value]


def _integer(row: dict[str, JsonValue], field: str) -> int:
    value = row.get(field)
    if type(value) is not int:
        raise PanelResponseError(f"Expected an integer for the 3x-ui {field} field.")
    return value


def _counter(row: dict[str, JsonValue], field: str) -> int:
    value = _integer(row, field)
    if not 0 <= value <= _MAX_BIGINT:
        raise PanelResponseError(f"The 3x-ui {field} field is outside the supported range.")
    return value


def _string(row: dict[str, JsonValue], field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str):
        raise PanelResponseError(f"Expected text for the 3x-ui {field} field.")
    return value


def _boolean(row: dict[str, JsonValue], field: str) -> bool:
    value = row.get(field)
    if not isinstance(value, bool):
        raise PanelResponseError(f"Expected a boolean for the 3x-ui {field} field.")
    return value


def _clients(inbound: dict[str, JsonValue]) -> list[dict[str, JsonValue]]:
    settings = inbound.get("settings")
    if isinstance(settings, str):
        try:
            settings = json.loads(settings)
        except (ValueError, RecursionError):
            raise PanelResponseError("Invalid nested client settings from 3x-ui.") from None
    return _rows(_object(settings).get("clients"))


def _client_state(
    ref: ClientRef, record: dict[str, JsonValue], *, inbound_enabled: bool = True
) -> ClientState:
    expiry = _integer(record, "expiryTime")
    try:
        absolute = _EPOCH + timedelta(milliseconds=expiry) if expiry > 0 else None
        relative = timedelta(milliseconds=-expiry) if expiry < 0 else None
    except OverflowError:
        raise PanelResponseError("The client expiry is outside the supported range.") from None
    return ClientState(
        ref,
        absolute,
        relative,
        _counter(record, "totalGB") or None,
        _counter(record, "limitIp") or None,
        _boolean(record, "enable") and inbound_enabled,
        _telegram_owner(record.get("tgId")),
    )


def _subscription_id(base: str | None, value: str) -> str | None:
    if base is None:
        return None
    try:
        # Labels added by VPN apps are fragments and are never sent to the panel.
        candidate = urlsplit(base_url(value.split("#", 1)[0], secure_only=False))
        expected = urlsplit(base)
        if (candidate.scheme, candidate.hostname, _port(candidate)) != (
            expected.scheme,
            expected.hostname,
            _port(expected),
        ):
            return None
        prefix = expected.path + "/"
        sub_id = candidate.path.removeprefix(prefix)
        if sub_id != candidate.path and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sub_id):
            return sub_id
    except PanelConfigurationError:
        pass
    return None


def _port(url: SplitResult) -> int:
    return url.port or (443 if url.scheme == "https" else 80)


def _telegram_owner(value: JsonValue) -> int | None:
    if value is None or value == "" or value == "0" or type(value) is int and value == 0:
        return None
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,18}", value):
        value = int(value)
    if type(value) is not int or not 1 <= value <= _MAX_BIGINT:
        raise PanelResponseError("The client's Telegram owner is invalid.")
    return value


def _verify_identity(client: dict[str, JsonValue], ref: ClientRef) -> None:
    if (
        _string(client, "id").casefold(),
        _string(client, "email").casefold(),
        _string(client, "subId"),
    ) != (
        ref.client_id.casefold(),
        ref.email.casefold(),
        ref.subscription_id,
    ):
        raise PanelConflict(
            "A panel client identifier is already associated with different credentials."
        )


def _creation_match(
    inventory: list[dict[str, JsonValue]], ref: ClientRef, request: CreateClient, old_tag: str
) -> ClientRef | None:
    """Reconcile retries by credentials, including writes from the previous naming scheme."""
    found = None
    for row in inventory:
        if row.get("settings") is None:
            continue
        for client in _clients(row):
            email = client.get("email")
            same_id = str(client.get("id", "")).casefold() == ref.client_id.casefold()
            same_sub = client.get("subId") == ref.subscription_id
            same_name = isinstance(email, str) and email.casefold() == ref.email.casefold()
            if not (same_name or same_id or same_sub):
                continue
            if (
                found is not None
                or str(_integer(row, "id")) != ref.inbound_id
                or not same_id
                or not same_sub
                or not isinstance(email, str)
            ):
                raise PanelConflict("The panel client name or credentials are already in use.")
            if email != ref.email:
                service = str(request.service_id)
                legacy = (
                    {panel_label(request.config_name, tag) for tag in (service, old_tag)}
                    if request.config_name
                    else {f"Femify-{service}", f"mirana-{service}", f"mirana-{old_tag}"}
                )
                if email not in legacy:
                    raise PanelConflict("The existing panel name differs from the order.")
            found = ClientRef(ref.inbound_id, ref.client_id, email, ref.subscription_id)
    return found


def _matching_client(
    clients: list[dict[str, JsonValue]], ref: ClientRef
) -> dict[str, JsonValue] | None:
    matches = [
        client
        for client in clients
        if (
            _string(client, "email").casefold() == ref.email.casefold()
            or (
                isinstance(client.get("id"), str)
                and _string(client, "id").casefold() == ref.client_id.casefold()
            )
        )
    ]
    if len(matches) > 1:
        raise PanelConflict("The 3x-ui client reference is ambiguous.")
    if not matches:
        return None
    _verify_identity(matches[0], ref)
    return matches[0]


def _inbound_client(inbound: dict[str, JsonValue], ref: ClientRef) -> dict[str, JsonValue] | None:
    _require_uuid_protocol(inbound)
    return _matching_client(_clients(inbound), ref)


def _require_uuid_protocol(inbound: dict[str, JsonValue]) -> str:
    protocol = _string(inbound, "protocol")
    if protocol not in MANAGED_PROTOCOLS:
        raise UnsupportedCapability("Managed clients require a VLESS or VMess inbound.")
    return protocol


def _bounded_int(value: int, *, minimum: int, maximum: int = _MAX_BIGINT) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise PanelConfigurationError("A panel operation parameter is outside the supported range.")
    return value


def _limit(value: int | None, maximum: int = _MAX_BIGINT) -> int:
    return 0 if value is None else _bounded_int(value, minimum=1, maximum=maximum)


def _inbound_id(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value):
        raise PanelConfigurationError("Use a positive numeric 3x-ui inbound ID.")
    return _bounded_int(int(value), minimum=1)


def _to_millis(value: datetime | None) -> int:
    if value is None:
        return 0
    if value.utcoffset() is None:
        raise PanelConfigurationError("Client expiry must include a timezone.")
    milliseconds = (value - _EPOCH) // timedelta(milliseconds=1)
    return _bounded_int(milliseconds, minimum=1)


def _validate_ref(ref: ClientRef) -> None:
    _inbound_id(ref.inbound_id)
    if (
        not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", ref.client_id)
        or not (
            re.fullmatch(r"[A-Za-z0-9_@+-][A-Za-z0-9._@+-]{0,127}", ref.email)
            or valid_panel_label(ref.email)
        )
        or not re.fullmatch(r"[A-Za-z0-9_-]{0,128}", ref.subscription_id)
    ):
        raise PanelConfigurationError("Invalid 3x-ui client reference.")
