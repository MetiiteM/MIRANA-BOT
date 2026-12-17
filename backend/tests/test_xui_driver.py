import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from app.cli.main import app
from app.panels.base import (
    Capability,
    ClientPatch,
    ClientRef,
    CreateClient,
    PanelAuthenticationError,
    PanelConfigurationError,
    PanelConflict,
    PanelNotFound,
    PanelWriteUncertain,
    UnsupportedCapability,
)
from app.panels.xui import staging
from app.panels.xui.config import XuiCredentials, base_url, parse_credentials
from app.panels.xui.driver import XuiDriver, open_xui
from tests.panel_fake import BASE_URL, FakeXui


@pytest.fixture
def creds() -> XuiCredentials:
    return XuiCredentials(
        username=SecretStr("fake-user"),
        password=SecretStr("fake-password"),
        identity_key=SecretStr(token_urlsafe(32)),
        subscription_base_url="https://links.example.invalid/sub/",
    )


@pytest.fixture
def client_request() -> CreateClient:
    return CreateClient(
        501, "1", (datetime.now(UTC) + timedelta(days=4)).replace(microsecond=0), 5000, 2
    )


@pytest.mark.asyncio
async def test_reads_real_sanitized_fixtures_with_an_existing_session(
    creds: XuiCredentials,
) -> None:
    fake = FakeXui()
    fake.inbounds[0]["remark"] = "  Test inbound A  "
    fake.inbounds[0]["port"] = 9443
    credentials = XuiCredentials(
        session_cookie=SecretStr(fake.session), identity_key=creds.identity_key
    )
    async with open_xui(BASE_URL, credentials, transport=fake.transport()) as driver:
        status = await driver.health()
        assert status.healthy and status.state == "running"
        inbounds = await driver.list_inbounds()
        assert len(inbounds) == 2 and all(item.protocol == "vless" for item in inbounds)
        assert inbounds[0].name == "Test inbound A" and inbounds[0].port == 9443
        _, rows = fake.rows(int(inbounds[0].id))
        existing = rows[0]
        reference = ClientRef(inbounds[0].id, existing["id"], existing["email"], existing["subId"])
        state = await driver.get_client(reference)
        usage = await driver.get_usage_bulk([reference])
        assert state.enabled == existing["enable"]
        assert usage[reference].used_bytes >= 0
        assert Capability.SUB_URL not in driver.capabilities
        with pytest.raises(UnsupportedCapability):
            driver.build_subscription_url(reference)
    assert fake.requests["POST login"] == 0


@pytest.mark.asyncio
async def test_storefront_names_and_independent_credentials(
    creds: XuiCredentials, client_request: CreateClient
) -> None:
    fake = FakeXui()
    name = "Femify - MiXeD خانه ۲-VIP"
    request = replace(client_request, config_name=name)
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(request)
        assert ref.email == name
        assert await driver.create_client(request) == ref
        assert (await driver.get_client(ref)).ref.email == name
        with pytest.raises(PanelConflict):
            await driver.create_client(replace(request, service_id=502, config_name=name.lower()))
        with pytest.raises(PanelConflict):
            await driver.create_client(replace(request, inbound_id="2", service_id=503))
    other = creds.model_copy(
        update={
            "identity_key": SecretStr(token_urlsafe(32)),
            "subscription_base_url": "https://other.invalid/sub",
        }
    )
    async with open_xui(BASE_URL, other, transport=fake.transport()) as driver:
        independent = await driver.create_client(client_request)
        assert independent.email.startswith("client-")
        assert independent.subscription_id != ref.subscription_id
        assert independent.client_id != ref.client_id
        assert driver.build_subscription_url(independent).startswith("https://other.invalid/sub/")
    assert fake.mutations["add"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("hashed", [False, True])
async def test_retry_preserves_previous_panel_email(
    creds: XuiCredentials, client_request: CreateClient, hashed: bool
) -> None:
    fake = FakeXui()
    request = replace(client_request, config_name="Femify - MiXeD")
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(request)
        inbound, clients = fake.rows(1)
        tag = driver._legacy_tag(request.service_id) if hashed else str(request.service_id)
        old = f"Femify-MiXeD-{tag}"
        next(client for client in clients if client["id"] == ref.client_id)["email"] = old
        inbound["settings"] = json.dumps({"clients": clients})
        assert await driver.create_client(request) == replace(ref, email=old)
        assert fake.mutations["add"] == 1


@pytest.mark.asyncio
async def test_create_is_idempotent_after_lost_response_and_reopen(
    creds: XuiCredentials,
    client_request: CreateClient,
) -> None:
    fake = FakeXui()
    fake.lose_response.add("add")
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(client_request)
        assert (
            driver.build_subscription_url(ref)
            == f"https://links.example.invalid/sub/{ref.subscription_id}"
        )
        assert ref.client_id not in repr(ref) and ref.subscription_id not in repr(ref)
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        assert await driver.create_client(client_request) == ref
    assert fake.mutations["add"] == 1


@pytest.mark.asyncio
async def test_concurrent_creation_and_idempotent_delete(
    creds: XuiCredentials, client_request: CreateClient
) -> None:
    fake = FakeXui()
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        a, b = await asyncio.gather(
            driver.create_client(client_request), driver.create_client(client_request)
        )
        assert a == b
        fake.lose_response.add("delete")
        await driver.delete_client(a)
        await driver.delete_client(b)
        with pytest.raises(PanelNotFound):
            await driver.get_client(a)
    assert fake.mutations == {"add": 1, "delete": 1}


@pytest.mark.asyncio
async def test_last_client_delete_returns_conflict_without_an_api_write(
    creds: XuiCredentials,
    client_request: CreateClient,
) -> None:
    fake = FakeXui()
    inbound, _ = fake.rows(1)
    inbound["settings"] = json.dumps({"clients": []})
    inbound["clientStats"] = []
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(client_request)
        assert (await driver.list_inbounds())[0].client_count == 1
        with pytest.raises(PanelConflict, match="at least one client"):
            await driver.delete_client(ref)
        assert (await driver.get_client(ref)).ref == ref
        assert fake.requests[f"POST panel/api/inbounds/1/delClient/{ref.client_id}"] == 0


@pytest.mark.asyncio
async def test_update_renew_traffic_reset_and_delete(
    creds: XuiCredentials, client_request: CreateClient
) -> None:
    fake = FakeXui()
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(client_request)
        inbound, rows = fake.rows(int(ref.inbound_id))
        entry = next(row for row in rows if row["email"] == ref.email)
        entry["comment"] = "Synthetic operator note"
        inbound["settings"] = json.dumps({"clients": rows})
        stats = next(row for row in inbound["clientStats"] if row["email"] == ref.email)
        stats["up"], stats["down"] = 8, 12
        assert (await driver.get_usage_bulk([ref]))[ref].used_bytes == 20
        await driver.update_client(ref, ClientPatch(enabled=False, device_limit=3))
        await driver.renew(ref, 2)
        fake.lose_response.add("update")
        await driver.add_traffic(ref, 100)
        assert fake.mutations["update"] == 3
        state = await driver.get_client(ref)
        assert client_request.expires_at is not None
        assert state.expires_at == client_request.expires_at + timedelta(days=2)
        assert state.traffic_bytes == 5100 and state.device_limit == 3 and not state.enabled
        kept = next(row for row in fake.rows(int(ref.inbound_id))[1] if row["email"] == ref.email)
        assert kept["comment"] == "Synthetic operator note"
        await driver.reset_traffic(ref)
        assert (await driver.get_usage_bulk([ref]))[ref].used_bytes == 0
        await driver.delete_client(ref)
        assert await driver.get_usage_bulk([ref]) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 404])
async def test_login_refresh_and_bounded_read_retry(creds: XuiCredentials, status: int) -> None:
    fake = FakeXui()
    fake.auth_status = status
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        assert (await driver.health()).healthy
        fake.expire_session()
        fake.unavailable_reads = 1
        assert (await driver.health()).healthy
    assert fake.requests["POST login"] == 2
    assert fake.requests["GET panel/api/server/status"] == 4


@pytest.mark.asyncio
async def test_ambiguous_reset_is_never_replayed(
    creds: XuiCredentials, client_request: CreateClient
) -> None:
    fake = FakeXui()
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(client_request)
        fake.lose_response.add("reset")
        with pytest.raises(PanelWriteUncertain) as info:
            await driver.reset_traffic(ref)
        assert "private transport detail" not in str(info.value)
        assert fake.mutations["reset"] == 1


@pytest.mark.asyncio
async def test_unavailable_reconciliation_keeps_the_uncertain_write_error(
    creds: XuiCredentials,
    client_request: CreateClient,
) -> None:
    fake = FakeXui()
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(client_request)
        fake.lose_response.add("update")
        fake.unavailable_after_loss = 3
        with pytest.raises(PanelWriteUncertain):
            await driver.add_traffic(ref, 100)
        assert fake.mutations["update"] == 1
        assert (await driver.get_client(ref)).traffic_bytes == 5100


@pytest.mark.asyncio
async def test_identity_conflict_blocks_writes_and_auth_errors_are_safe(
    creds: XuiCredentials,
    client_request: CreateClient,
) -> None:
    fake = FakeXui()
    async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
        ref = await driver.create_client(client_request)
        wrong = ClientRef(ref.inbound_id, ref.client_id, ref.email, "different-subscription")
        with pytest.raises(PanelConflict):
            await driver.delete_client(wrong)
        assert fake.mutations["delete"] == 0
    wrong_credentials = creds.model_copy(
        update={"password": SecretStr("incorrect-synthetic-value")}
    )
    async with open_xui(BASE_URL, wrong_credentials, transport=fake.transport()) as driver:
        with pytest.raises(PanelAuthenticationError) as info:
            await driver.health()
        assert "incorrect-synthetic-value" not in str(info.value)
        assert "private error detail" not in str(info.value)


def test_config_roundtrip_and_staging_guard(
    creds: XuiCredentials, monkeypatch: pytest.MonkeyPatch
) -> None:
    parsed = parse_credentials(creds.plaintext_for_encryption())
    assert parsed.identity_key == creds.identity_key and parsed.password == creds.password
    assert "fake-password" not in repr(creds)
    with pytest.raises(PanelConfigurationError):
        base_url("http://panel.example.invalid/private")
    for field in ("URL", "USERNAME", "PASSWORD"):
        monkeypatch.delenv(f"XUI_STAGING_{field}", raising=False)
    result = CliRunner().invoke(app, ["panel", "test-create", "1"], input="1\n")
    assert result.exit_code == 1 and "separate staging panel" in result.output


def test_staging_cli_runs_confirmed_lifecycle_on_a_fake_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeXui()

    @asynccontextmanager
    async def with_fake(url: str, credentials: XuiCredentials) -> AsyncIterator[XuiDriver]:
        async with open_xui(url, credentials, transport=fake.transport()) as driver:
            yield driver

    monkeypatch.setattr(staging, "open_xui", with_fake)
    monkeypatch.setenv("XUI_STAGING_URL", BASE_URL)
    monkeypatch.setenv("XUI_STAGING_USERNAME", "fake-user")
    monkeypatch.setenv("XUI_STAGING_PASSWORD", "fake-password")
    monkeypatch.delenv("XUI_STAGING_TOTP_SECRET", raising=False)
    declined = CliRunner().invoke(app, ["panel", "test-create", "1"], input="2\n")
    assert declined.exit_code == 0 and not fake.mutations
    confirmed = CliRunner().invoke(app, ["panel", "test-create", "1"], input="1\n")
    assert confirmed.exit_code == 0, confirmed.output
    assert fake.mutations == {"add": 1, "update": 2, "reset": 1, "delete": 1}
    inbound, _ = fake.rows(1)
    inbound["settings"] = json.dumps({"clients": []})
    inbound["clientStats"] = []
    empty = CliRunner().invoke(app, ["panel", "test-create", "1"], input="1\n")
    assert empty.exit_code == 1 and "existing test client" in empty.output
    assert fake.mutations["add"] == 1
