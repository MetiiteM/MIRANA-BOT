import hashlib
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cbor2
import cv2
import numpy as np
import pyotp
import pytest
import pytest_asyncio
from aiogram.methods import EditMessageText, SendPhoto
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from webauthn.helpers import bytes_to_base64url

from app import main
from app.api.admin import auth as auth_api
from app.api.admin import events
from app.bot.dispatcher import build_bot
from app.bot.middleware import Throttle
from app.core.admin_credentials import hash_password
from app.core.security import SecretBox
from app.jobs import queue
from app.models import (
    Admin,
    AdminChallenge,
    AdminPasskey,
    AdminSession,
    AuditLog,
    BankCard,
    Job,
    Location,
    PanelInbound,
    Payment,
    Plan,
    PlanLocation,
    Role,
    Service,
    TelegramAdminAccess,
    User,
    WalletEntry,
)
from app.panels.xui.config import XuiCredentials, parse_credentials
from app.panels.xui.driver import open_xui
from app.payments.receipts import sanitize
from app.services import (
    admin_auth,
    admin_catalog,
    admin_identities,
    audit,
    checkout,
    defaults,
    ledger,
    orders,
    payment_admins,
    release_updates,
    telegram_admin,
)
from app.services.seed import seed
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    StubTelegram,
    callback_for,
    callback_payload,
    command_payload,
    feed,
    settings,
)
from tests.integration.test_commerce import Sessions, configure
from tests.integration.test_payments import CHAT, card_number, sample_image
from tests.panel_fake import BASE_URL, FakeXui

pytestmark = pytest.mark.asyncio
BASE = "/api/admin"
ORIGIN = "https://admin.example.test"
PASSWORD = "synthetic-test-account-only"


@dataclass
class Clock:
    now: datetime = datetime(2026, 11, 24, 14, 10, tzinfo=UTC)

    async def database_now(self, db: Any) -> datetime:
        return self.now


@dataclass
class Case:
    app: FastAPI
    client: AsyncClient
    clock: Clock
    secrets: dict[str, str]
    cipher: SecretBox

    def code(self, user: str = "owner", *, advance: bool = True) -> str:
        if advance:
            self.clock.now += timedelta(seconds=30)
        return pyotp.TOTP(self.secrets[user]).at(self.clock.now)

    async def start(self, username: str = "owner") -> str:
        response = await self.client.post(
            BASE + "/auth/login/start", json={"username": username, "password": PASSWORD}
        )
        assert response.status_code == 200
        return str(response.json()["token"])

    async def login(self, username: str = "owner") -> dict[str, Any]:
        self.client.cookies.clear()
        response = await self.client.post(
            BASE + "/auth/login/finish",
            json={
                "token": await self.start(username),
                "method": "totp",
                "code": self.code(username),
            },
        )
        assert response.status_code == 200
        return dict(response.json())


@pytest_asyncio.fixture
async def admin_case(sessions: Sessions, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Case]:
    config = settings(admin_origin=ORIGIN, telegram_mode="polling")
    cipher = SecretBox(config)
    password_hash = await hash_password(SecretStr(PASSWORD))
    seeds = {}
    async with sessions.begin() as db:
        await seed(db)
        for name in ("owner", "sales", "viewer", "manager", "support", "operator"):
            role = await db.scalar(select(Role).where(Role.key == name))
            assert role is not None
            seeds[name] = pyotp.random_base32()
            db.add(
                Admin(
                    username=name,
                    role_id=role.id,
                    password_hash=password_hash,
                    totp_secret_enc=cipher.encrypt(SecretStr(seeds[name])),
                )
            )
    engine = sessions.kw["bind"]
    monkeypatch.setattr(main, "create_engine", lambda _: engine)
    monkeypatch.setattr(main, "create_session_factory", lambda _: sessions)
    if config.database_url is None:
        config = config.model_copy(
            update={"database_url": SecretStr("postgresql+asyncpg://localhost/test")}
        )
    clock = Clock()
    monkeypatch.setattr(admin_auth, "queue", SimpleNamespace(database_now=clock.database_now))
    app = main.create_app(config)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as client:
            yield Case(app, client, clock, seeds, cipher)


async def test_operator_discounts_and_customer_queries_are_scoped(
    sessions: Sessions, admin_case: Case
) -> None:
    from app.core.errors import InvalidOperation
    from app.services import discounts, orders
    from tests.integration.test_commerce import configure

    case = admin_case
    _, plan, location, _ = await configure(sessions, case.cipher)
    async with sessions.begin() as db:
        operator = (await db.scalars(select(Admin).where(Admin.username == "operator"))).one()
        db.add_all([User(telegram_id=CHAT), User(telegram_id=CHAT + 1)])
        await db.flush()
        assigned = (await db.scalars(select(User).where(User.telegram_id == CHAT))).one()
        operator_id, assigned_id = operator.id, assigned.id

    token = (await case.login())["csrf_token"]
    headers = {"X-CSRF-Token": token}
    assert (
        await case.client.put(
            BASE + f"/operators/assignment/{assigned_id}",
            headers=headers,
            json={"operator_id": operator_id},
        )
    ).status_code == 204
    assert (
        await case.client.put(
            BASE + f"/operators/{operator_id}/limits",
            headers=headers,
            json={"max_discount_rial": 75_000, "min_price_rial": 450_000, "budget_rial": 55_000},
        )
    ).status_code == 204
    global_code = await case.client.post(
        BASE + "/discounts",
        headers=headers,
        json={"code": "GLOBAL", "kind": "percent", "value": 10},
    )
    assert global_code.status_code == 201
    foreign = global_code.json()["id"]

    token = (await case.login("operator"))["csrf_token"]
    headers = {"X-CSRF-Token": token}
    assert (await case.client.get(BASE + "/users")).status_code == 403
    assert (await case.client.get(BASE + "/referrals")).status_code == 403
    users = (await case.client.get(BASE + "/operator/users")).json()["items"]
    assert [user["id"] for user in users] == [assigned_id]
    assert "telegram_id" not in users[0]
    body = {"code": "LOCAL1", "kind": "percent", "value": 100}
    assert (
        await case.client.put(BASE + f"/discounts/{foreign}", headers=headers, json=body)
    ).status_code == 404
    for name in ("LOCAL1", "LOCAL2"):
        response = await case.client.post(
            BASE + "/discounts", headers=headers, json={**body, "code": name}
        )
        assert response.status_code == 201
    result = await case.client.get(BASE + "/discounts")
    assert {row["code"] for row in result.json()["items"]} == {"LOCAL1", "LOCAL2"}
    assert (await case.client.get(BASE + "/operator/activity")).json()["total"] == 2
    async with sessions.begin() as db:
        for key, amount in (("LOCAL1", 50_000), ("LOCAL2", 5_000)):
            order = await orders.quote_new(db, CHAT, plan, location, f"scoped-{key}")
            owner = await db.get_one(User, assigned_id)
            assert (await discounts.apply(db, owner, order.id, key)).discount == amount
        order = await orders.quote_new(db, CHAT + 1, plan, location, "foreign-discount-order")
        foreign_user = await db.get_one(User, order.user_id)
        with pytest.raises(InvalidOperation):
            await discounts.apply(db, foreign_user, order.id, "LOCAL2")


async def test_password_owner_session_is_limited_to_loopback_development(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "https://localhost"
    config = settings(app_environment="development", admin_origin=origin, telegram_mode="polling")
    if config.database_url is None:
        config = config.model_copy(
            update={"database_url": SecretStr("postgresql+asyncpg://localhost/test")}
        )
    async with sessions.begin() as db:
        await seed(db)
        await payment_admins.bootstrap_owner(
            db,
            username="local-owner",
            password=SecretStr(PASSWORD),
            telegram_id=None,
            cipher=SecretBox(config),
        )
    monkeypatch.setattr(main, "create_engine", lambda _: sessions.kw["bind"])
    monkeypatch.setattr(main, "create_session_factory", lambda _: sessions)
    app = main.create_app(config)
    data = {"username": "local-owner", "password": PASSWORD}
    login = BASE + "/auth/login/start"
    current = BASE + "/auth/session"
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url=origin, headers={"Origin": origin}
        ) as local:
            result = await local.post(login, json=data)
            assert result.status_code == 200
            session = result.json()
            assert session["second_factor_enabled"] is False
            assert (await local.get(current)).status_code == 200
            csrf = {"X-CSRF-Token": session["csrf_token"]}
            assert (await local.post(BASE + "/auth/recovery", headers=csrf)).status_code == 403
            async with AsyncClient(
                transport=ASGITransport(app=app, client=("192.0.2.10", 12345)),
                base_url=origin,
                headers={"Origin": origin},
                cookies=local.cookies,
            ) as nonlocal_client:
                assert (await nonlocal_client.post(login, json=data)).status_code == 401
                assert (await nonlocal_client.get(current)).status_code == 401
            app.state.settings = config.model_copy(update={"app_environment": "production"})
            assert (await local.post(login, json=data)).status_code == 401
            assert (await local.get(current)).status_code == 401


async def test_every_private_operation_requires_a_session_and_schema_is_protected(
    admin_case: Case,
) -> None:
    case = admin_case
    contract = case.app.openapi()
    admin_paths = {
        path: operations for path, operations in contract["paths"].items() if path.startswith(BASE)
    }
    assert len(admin_paths) >= 50
    for path, operations in admin_paths.items():
        if path in {BASE + "/auth/login/start", BASE + "/auth/login/finish"}:
            continue
        for method, operation in operations.items():
            assert operation.get("security"), (method, path)
            target = re.sub(r"\{([^}]+)\}", lambda m: "fa" if m[1] == "lang" else "1", path)
            result = await case.client.request(
                method.upper(), target, json={} if method != "get" else None
            )
            assert result.status_code == 401, (method, path, result.status_code)
    assert (await case.client.get(BASE + "/openapi.json")).status_code == 401
    assert (await case.client.get("/healthz")).status_code == 200
    await case.login()
    response = await case.client.get(BASE + "/openapi.json")
    assert response.status_code == 200
    assert response.json()["components"]["securitySchemes"]["AdminSession"]["in"] == "cookie"


async def test_password_totp_cookie_csrf_replays_and_expirations(
    admin_case: Case, sessions: Sessions
) -> None:
    case = admin_case
    token = await case.start()
    assert not case.client.cookies
    otp = case.code()
    body = {"token": token, "method": "totp", "code": otp}
    response = await case.client.post(BASE + "/auth/login/finish", json=body)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert all(word in cookie for word in ("httponly", "secure", "samesite=strict", "path=/"))
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "max-age" in response.headers["strict-transport-security"]
    csrf = response.json()["csrf_token"]
    assert (await case.client.post(BASE + "/auth/logout")).status_code == 403
    assert (
        await case.client.post(
            BASE + "/auth/logout",
            headers={"Origin": "https://different.test", "X-CSRF-Token": csrf},
        )
    ).status_code == 403
    assert (await case.client.post(BASE + "/auth/login/finish", json=body)).status_code == 401
    second = {"token": await case.start(), "method": "totp", "code": otp}
    assert (await case.client.post(BASE + "/auth/login/finish", json=second)).status_code == 401
    async with sessions() as db:
        (stored,) = list(await db.scalars(select(AdminSession)))
        raw = case.client.cookies.get(admin_auth.COOKIE)
        assert raw and stored.token_hash == admin_auth.digest(raw) and raw != stored.token_hash
        assert await db.scalar(select(AdminChallenge.token_hash)) is None
    case.clock.now += admin_auth.IDLE + timedelta(seconds=1)
    assert (await case.client.get(BASE + "/auth/session")).status_code == 401
    await case.login()
    async with sessions.begin() as db:
        active = await db.get_one(
            AdminSession, admin_auth.digest(case.client.cookies[admin_auth.COOKIE])
        )
        active.expires_at = case.clock.now - timedelta(seconds=1)
        active.last_seen_at = case.clock.now
    assert (await case.client.get(BASE + "/auth/session")).status_code == 401


async def test_login_lockout_redaction_and_ip_allowlist(admin_case: Case) -> None:
    case = admin_case
    denied = {"username": "owner", "password": "invalid-synthetic-password"}
    for _ in range(8):
        response = await case.client.post(BASE + "/auth/login/start", json=denied)
        assert response.status_code == 401
    response = await case.client.post(
        BASE + "/auth/login/start", json={"username": "owner", "password": PASSWORD}
    )
    assert response.status_code == 429 and "retry-after" in response.headers
    invalid_password = "redact-this-fixture" * 12
    response = await case.client.post(
        BASE + "/auth/login/start", json={"username": "owner", "password": invalid_password}
    )
    assert response.status_code == 422 and invalid_password not in response.text
    case.clock.now += timedelta(minutes=16)
    assert (await case.login())["role"] == "owner"
    from ipaddress import ip_network

    case.app.state.settings = case.app.state.settings.model_copy(
        update={"admin_ip_allowlist": [ip_network("192.0.2.0/24")]},
    )
    blocked = await case.client.get(
        BASE + "/auth/session", headers={"X-Forwarded-For": "192.0.2.1"}
    )
    assert blocked.status_code == 403


async def test_change_password_and_write_settings_as_owner(admin_case: Case) -> None:
    case = admin_case
    old = await case.login()
    headers = {"X-CSRF-Token": old["csrf_token"]}
    chosen = {"password": "synthetic-new-password-only"}
    endpoint = BASE + "/auth/password"
    sensitive_setting = BASE + "/settings/payment_window_minutes"
    assert (
        await case.client.put(sensitive_setting, headers=headers, json={"value": 45})
    ).status_code == 200
    settings_path = BASE + "/settings/default_language"
    changed = await case.client.put(settings_path, headers=headers, json={"value": "en"})
    assert changed.status_code == 200 and changed.json()["value"] == "en"
    guide_path = BASE + "/connection-guide"
    guide_app = {
        "id": "0123456789abcdef",
        "name": "Fixture",
        "platform": "android",
        "description": "Synthetic setup instructions",
        "download_url": "https://downloads.example.invalid/app",
    }
    invalid_app = {**guide_app, "download_url": "http://downloads.example.invalid/app"}
    assert (
        await case.client.put(
            guide_path, headers=headers, json={"previous": [], "apps": [invalid_app]}
        )
    ).status_code == 422
    updated_guide = await case.client.put(
        guide_path, headers=headers, json={"previous": [], "apps": [guide_app]}
    )
    assert updated_guide.status_code == 200
    assert (await case.client.get(guide_path)).json() == updated_guide.json()
    assert (
        await case.client.put(guide_path, headers=headers, json={"previous": [], "apps": []})
    ).status_code == 409
    assert (await case.client.put(endpoint, headers=headers, json=chosen)).status_code == 204
    assert (await case.client.get(BASE + "/auth/session")).status_code == 401
    login = await case.client.post(BASE + "/auth/login/start", json={"username": "owner", **chosen})
    assert login.status_code == 200
    signed = await case.client.post(
        BASE + "/auth/login/finish",
        json={"token": login.json()["token"], "method": "totp", "code": case.code()},
    )
    assert signed.status_code == 200
    values = await case.client.get(BASE + "/settings")
    assert any(
        item["key"] == "default_language" and item["value"] == "en" for item in values.json()
    )


async def test_recovery_single_use_and_totp_replacement_with_session(admin_case: Case) -> None:
    case = admin_case
    first = await case.login()
    older = case.client.cookies[admin_auth.COOKIE]
    active = await case.login()
    headers = {"X-CSRF-Token": active["csrf_token"]}
    response = await case.client.post(BASE + "/auth/recovery", headers=headers)
    assert response.status_code == 200
    codes = response.json()["codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    old_setup = await case.client.post(BASE + "/auth/totp/start", headers=headers)
    case.clock.now += timedelta(minutes=3)
    expired = await case.client.post(
        BASE + "/auth/totp/finish",
        headers=headers,
        json={"token": old_setup.json()["token"], "code": "000000"},
    )
    assert expired.status_code == 410
    start = await case.client.post(BASE + "/auth/totp/start", headers=headers)
    assert start.status_code == 200 and start.headers["cache-control"] == "no-store"
    setup_payload = start.json()
    replacement = setup_payload["secret"]
    modules = np.array(
        [[0 if cell == "1" else 255 for cell in row] for row in setup_payload["qr_rows"]],
        dtype=np.uint8,
    )
    pixels = np.repeat(np.repeat(modules, 8, axis=0), 8, axis=1)
    provisioning_uri, _, _ = cv2.QRCodeDetector().detectAndDecode(pixels)
    provisioned = pyotp.parse_uri(provisioning_uri)
    assert isinstance(provisioned, pyotp.TOTP)
    assert provisioned.secret == replacement
    assert provisioned.name == "owner" and provisioned.issuer == "Mirana Bot"
    done = await case.client.post(
        BASE + "/auth/totp/finish",
        headers=headers,
        json={"token": start.json()["token"], "code": pyotp.TOTP(replacement).at(case.clock.now)},
    )
    assert done.status_code == 204
    current = await case.client.get(BASE + "/auth/session")
    assert current.status_code == 200
    case.client.cookies.clear()
    case.client.cookies.set(admin_auth.COOKIE, older)
    assert (await case.client.get(BASE + "/auth/session")).status_code == 401
    assert first["id"] == active["id"]
    used = await case.client.post(
        BASE + "/auth/login/finish",
        json={
            "token": await case.start(),
            "method": "recovery",
            "code": codes[0],
        },
    )
    assert used.status_code == 200
    reused = await case.client.post(
        BASE + "/auth/login/finish",
        json={
            "token": await case.start(),
            "method": "recovery",
            "code": codes[0],
        },
    )
    assert reused.status_code == 401


async def test_admin_can_only_revoke_own_other_session(
    admin_case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = admin_case
    monkeypatch.setattr(auth_api, "queue", SimpleNamespace(database_now=case.clock.database_now))
    await case.login()
    first = case.client.cookies.get(admin_auth.COOKIE)
    assert first is not None
    second = await case.login()
    response = await case.client.get(BASE + "/auth/sessions")
    assert response.status_code == 200
    devices = response.json()
    assert len(devices) == 2
    previous = next(device["id"] for device in devices if not device["current"])
    current = next(device["id"] for device in devices if device["current"])
    assert previous != admin_auth.digest(first)
    headers = {"X-CSRF-Token": second["csrf_token"]}
    route = BASE + "/auth/sessions/"
    assert (await case.client.delete(route + current, headers=headers)).status_code == 409
    cookie = case.client.cookies.get(admin_auth.COOKIE)
    assert cookie is not None
    viewer = await case.login("viewer")
    viewer_headers = {"X-CSRF-Token": viewer["csrf_token"]}
    assert (await case.client.delete(route + previous, headers=viewer_headers)).status_code == 404
    case.client.cookies.clear()
    case.client.cookies.set(admin_auth.COOKIE, cookie)
    assert (await case.client.delete(route + previous, headers=headers)).status_code == 204
    case.client.cookies.clear()
    case.client.cookies.set(admin_auth.COOKIE, first)
    assert (await case.client.get(BASE + "/auth/session")).status_code == 401
    case.client.cookies.clear()
    case.client.cookies.set(admin_auth.COOKIE, cookie)
    assert (await case.client.get(BASE + "/auth/session")).status_code == 200
    assert len((await case.client.get(BASE + "/auth/sessions")).json()) == 1


class Authenticator:
    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = b"synthetic-passkey-credential"
        self.rp_hash = hashlib.sha256(b"admin.example.test").digest()

    def _common(self) -> dict[str, Any]:
        identifier = bytes_to_base64url(self.credential_id)
        return {"id": identifier, "rawId": identifier, "type": "public-key"}

    def _client(self, challenge: str, mode: str, origin: str) -> bytes:
        return json.dumps(
            {"type": f"webauthn.{mode}", "challenge": challenge, "origin": origin}
        ).encode()

    def register(self, challenge: str, *, origin: str = ORIGIN) -> dict[str, Any]:
        numbers = self.key.public_key().public_numbers()
        cose = {
            1: 2,
            3: -7,
            -1: 1,
            -2: numbers.x.to_bytes(32, "big"),
            -3: numbers.y.to_bytes(32, "big"),
        }
        data = (
            self.rp_hash
            + b"\x45"
            + b"\x00" * 20
            + len(self.credential_id).to_bytes(2, "big")
            + self.credential_id
            + cbor2.dumps(cose)
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
        return {
            **self._common(),
            "response": {
                "clientDataJSON": bytes_to_base64url(self._client(challenge, "create", origin)),
                "attestationObject": bytes_to_base64url(attestation),
            },
        }

    def assert_key(self, challenge: str, counter: int, *, flags: bytes = b"\x05") -> dict[str, Any]:
        client = self._client(challenge, "get", ORIGIN)
        data = self.rp_hash + flags + counter.to_bytes(4, "big")
        signature = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {
            **self._common(),
            "response": {
                "clientDataJSON": bytes_to_base64url(client),
                "authenticatorData": bytes_to_base64url(data),
                "signature": bytes_to_base64url(signature),
            },
        }


async def test_passkey_uses_real_signature_origin_counter_and_user_verification(
    admin_case: Case, sessions: Sessions
) -> None:
    case = admin_case
    active = await case.login()
    csrf = {"X-CSRF-Token": active["csrf_token"]}
    key = Authenticator()

    async def registration(origin: str) -> dict[str, Any]:
        challenge = (await case.client.post(BASE + "/auth/passkeys/start", headers=csrf)).json()
        return {
            "token": challenge["token"],
            "label": "Test key",
            "credential": key.register(challenge["public_key"]["challenge"], origin=origin),
        }

    assert (
        await case.client.post(
            BASE + "/auth/passkeys/finish",
            headers=csrf,
            json=await registration("https://different.test"),
        )
    ).status_code == 401
    enrolled = await case.client.post(
        BASE + "/auth/passkeys/finish", headers=csrf, json=await registration(ORIGIN)
    )
    assert enrolled.status_code == 201
    case.client.cookies.clear()

    async def authenticate_passkey(count: int, flags: bytes = b"\x05") -> int:
        result = await case.client.post(
            BASE + "/auth/login/start", json={"username": "owner", "password": PASSWORD}
        )
        info = result.json()
        assert "passkey" in info["factors"]
        response = await case.client.post(
            BASE + "/auth/login/finish",
            json={
                "token": info["token"],
                "method": "passkey",
                "credential": key.assert_key(info["public_key"]["challenge"], count, flags=flags),
            },
        )
        return response.status_code

    assert await authenticate_passkey(1, flags=b"\x01") == 401
    assert await authenticate_passkey(1) == 200
    assert await authenticate_passkey(1) == 401
    async with sessions() as db:
        passkey = await db.get_one(AdminPasskey, key.credential_id)
        assert passkey.sign_count == 1


async def test_roles_catalog_and_sensitive_writes_follow_permission_matrix(
    admin_case: Case,
) -> None:
    case = admin_case
    expectations = {
        "viewer": (
            {"/dashboard", "/plans", "/orders"},
            {"/users", "/services", "/payments", "/audit"},
        ),
        "support": (
            {"/users", "/orders", "/services"},
            {"/dashboard", "/plans", "/payments", "/audit"},
        ),
        "sales": (
            {"/dashboard", "/users", "/orders", "/payments"},
            {"/plans", "/services", "/settings", "/audit"},
        ),
        "manager": (
            {"/dashboard", "/plans", "/users", "/services", "/menus"},
            {"/settings", "/audit", "/admins"},
        ),
    }
    for role, (allowed, forbidden) in expectations.items():
        session = await case.login(role)
        for path in allowed:
            assert (await case.client.get(BASE + path)).status_code == 200, (role, path)
        for path in forbidden:
            assert (await case.client.get(BASE + path)).status_code == 403, (role, path)
        card = await case.client.post(
            BASE + "/cards",
            headers={"X-CSRF-Token": session["csrf_token"]},
            json={
                "label": "Demo",
                "holder": "Test",
                "bank": "Example",
                "number": card_number(0).get_secret_value(),
            },
        )
        assert card.status_code == 403


async def test_owner_can_manage_catalog_cards_menus_and_role_audit(
    admin_case: Case,
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = admin_case
    session = await case.login()
    headers = {"X-CSRF-Token": session["csrf_token"]}
    card = {
        "label": "Example card",
        "holder": "Synthetic owner",
        "bank": "Fixture",
        "number": card_number(0).get_secret_value(),
        "daily_limit": 5_000_000,
    }
    added = await case.client.post(BASE + "/cards", headers=headers, json=card)
    assert added.status_code == 201
    assert card["number"] not in added.text and added.json()["last4"] == str(card["number"])[-4:]
    card_id = added.json()["id"]
    owner_cards = await case.client.get(BASE + "/cards")
    assert owner_cards.headers["Cache-Control"] == "no-store"
    assert owner_cards.json()["items"][0]["number"] == card["number"]
    assert (
        await case.client.patch(
            BASE + f"/cards/{card_id}", headers=headers, json={"daily_limit": None}
        )
    ).json()["daily_limit"] is None

    fake = FakeXui()

    @asynccontextmanager
    async def staged_driver(panel, cipher):
        creds = parse_credentials(cipher.decrypt(panel.credentials_enc))
        async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
            yield driver

    monkeypatch.setattr(admin_catalog.panels, "driver_for", staged_driver)
    valid_panel = {
        "name": "Test stage",
        "base_url": BASE_URL,
        "username": "fake-user",
        "password": "fake-password",
        "subscription_base_url": "https://subscription.example.invalid",
        "is_staging": True,
    }
    for overrides, field in (
        ({"base_url": "http://panel.example.invalid/private"}, "base_url"),
        (
            {"subscription_base_url": "https://links.example.invalid/sub?fixture=1"},
            "subscription_url",
        ),
        ({"session_cookie": "synthetic-cookie"}, "auth"),
        (
            {"username": None, "password": None, "session_cookie": "invalid\tfixture"},
            "session_cookie",
        ),
        ({"totp_secret": "invalid-fixture!"}, "totp_secret"),
        ({"proxy_url": "ftp://proxy.example.invalid/"}, "proxy_url"),
    ):
        invalid = await case.client.post(
            BASE + "/panels", headers=headers, json={**valid_panel, **overrides}
        )
        assert invalid.status_code == 422
        assert invalid.json() == {"detail": f"panel_invalid_{field}"}
    assert not fake.requests
    fake.inbounds[0]["remark"] = "Test first inbound"
    fake.inbounds[0]["port"] = 9443
    created = await case.client.post(
        BASE + "/panels",
        headers=headers,
        json={**valid_panel, "subscription_base_url": None},
    )
    assert (
        created.status_code == 201
        and "fake-password" not in created.text
        and BASE_URL not in created.text
    )
    duplicate = await case.client.post(BASE + "/panels", headers=headers, json=valid_panel)
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "panel_name_exists"}
    panel_id = created.json()["id"]
    assert (await case.client.get(BASE + f"/panels/{panel_id}/health")).status_code == 200
    fake.unavailable_reads = 3
    connection_error = await case.client.get(BASE + f"/panels/{panel_id}/health")
    assert connection_error.status_code == 400
    assert connection_error.json() == {"detail": "panel_connection_unreachable"}
    assert (
        await case.client.post(BASE + f"/panels/{panel_id}/resync", headers=headers)
    ).status_code == 200
    mapped = await case.client.get(BASE + f"/panels/{panel_id}/inbounds")
    inbound_ref = str(fake.inbounds[0]["id"])
    entry = next(item for item in mapped.json()["items"] if item["inbound_ref"] == inbound_ref)
    inbound = entry["id"]
    assert entry["label"] == "Test first inbound" and entry["port"] == 9443
    invalid_region = await case.client.post(
        BASE + "/locations",
        headers=headers,
        json={"name": "Test location", "panel_id": panel_id + 1, "panel_inbound_id": inbound},
    )
    assert invalid_region.status_code == 400
    assert invalid_region.json() == {"detail": "catalog_inbound_mismatch"}
    region = await case.client.post(
        BASE + "/locations",
        headers=headers,
        json={
            "name": "Test location",
            "panel_id": panel_id,
            "panel_inbound_id": inbound,
        },
    )
    assert region.status_code == 201
    assert region.json()["destination"]["status"] == "subscription_required"
    plan_data = {
        "name": "Test offer",
        "duration_days": 30,
        "price": 500_000,
        "location_ids": [region.json()["id"]],
    }
    invalid_location = await case.client.post(
        BASE + "/plans",
        headers=headers,
        json={**plan_data, "location_ids": [region.json()["id"] + 1]},
    )
    assert invalid_location.status_code == 400
    assert invalid_location.json() == {"detail": "catalog_location_unavailable"}
    sold = await case.client.post(BASE + "/plans", headers=headers, json=plan_data)
    assert sold.status_code == 400 and sold.json()["detail"] == "catalog_destination_required"
    subscription = await case.client.patch(
        BASE + f"/panels/{panel_id}/subscription",
        headers=headers,
        json={"subscription_base_url": valid_panel["subscription_base_url"]},
    )
    assert subscription.status_code == 200
    assert "sub_url" in subscription.json()["capabilities_json"]
    assert str(valid_panel["subscription_base_url"]) not in subscription.text
    plan = await case.client.post(BASE + "/plans", headers=headers, json=plan_data)
    assert plan.status_code == 201 and plan.json()["location_ids"] == plan_data["location_ids"]
    assert plan.json()["destinations"][0] == {
        "location_id": region.json()["id"],
        "location_name": "Test location",
        "panel_name": "Test stage",
        "inbound_ref": entry["inbound_ref"],
        "inbound_name": "Test first inbound",
        "port": 9443,
        "status": "available",
    }
    fake.inbounds[0].update(remark="Renamed inbound", port=9555, enable=False)
    assert (
        await case.client.post(BASE + f"/panels/{panel_id}/resync", headers=headers)
    ).status_code == 200
    refreshed = next(
        item
        for item in (await case.client.get(BASE + f"/panels/{panel_id}/inbounds")).json()["items"]
        if item["inbound_ref"] == inbound_ref
    )
    assert refreshed["id"] == inbound and refreshed["port"] == 9555
    details = (await case.client.get(BASE + f"/plans/{plan.json()['id']}")).json()
    assert details["destinations"][0]["inbound_name"] == "Renamed inbound"
    assert details["destinations"][0]["status"] == "inbound_unavailable"
    assert (
        await case.client.delete(BASE + f"/plans/{plan.json()['id']}", headers=headers)
    ).status_code == 204
    assert (await case.client.get(BASE + "/plans?enabled=false&limit=1")).json()["total"] == 1
    assert (
        await case.client.delete(BASE + f"/panels/{panel_id}", headers=headers)
    ).status_code == 400

    menu = (await case.client.get(BASE + "/menus")).json()
    root = next(node for node in menu if node["key"] == "main")
    text = await case.client.put(
        BASE + "/texts/help_example/fa", headers=headers, json={"value": "Example help"}
    )
    assert text.status_code == 200
    group = {
        "key": "test_group",
        "type": "submenu",
        "parent_id": root["id"],
        "labels": {"fa": "Fixture"},
    }
    node = await case.client.post(BASE + "/menus", headers=headers, json=group)
    assert node.status_code == 201
    child = await case.client.post(
        BASE + "/menus",
        headers=headers,
        json={**group, "key": "test_child", "parent_id": node.json()["id"]},
    )
    assert child.status_code == 201
    cyclic = await case.client.put(
        BASE + f"/menus/{node.json()['id']}",
        headers=headers,
        json={**group, "parent_id": child.json()["id"]},
    )
    assert cyclic.status_code == 400
    assert (
        await case.client.delete(BASE + f"/menus/{root['id']}", headers=headers)
    ).status_code == 400
    assert (
        await case.client.post(
            BASE + "/menus/reorder",
            headers=headers,
            json={"parent_id": node.json()["id"], "child_ids": [child.json()["id"]]},
        )
    ).status_code == 204

    role = await case.client.post(
        BASE + "/roles",
        headers=headers,
        json={
            "key": "catalog-test",
            "label": "Fixture role",
            "permissions": ["catalog.read"],
        },
    )
    assert role.status_code == 201 and role.json()["permissions"] == ["catalog.read"]
    admin = await case.client.post(
        BASE + "/admins",
        headers=headers,
        json={
            "username": "fixture-admin",
            "password": PASSWORD,
            "role_id": role.json()["id"],
        },
    )
    assert admin.status_code == 201 and admin.json()["totp_secret"]
    roles = (await case.client.get(BASE + "/roles")).json()["items"]
    owner = next(role for role in roles if role["key"] == "owner")
    assert (
        await case.client.delete(BASE + f"/roles/{owner['id']}", headers=headers)
    ).status_code == 400
    assert (
        await case.client.delete(BASE + f"/roles/{role.json()['id']}", headers=headers)
    ).status_code == 400

    async with sessions() as db:
        stored = await db.get_one(BankCard, card_id)
        assert stored.number_enc != card["number"]
        actions = set(
            await db.scalars(select(AuditLog.action).where(AuditLog.actor_type == "admin"))
        )
        assert {
            "card.add",
            "card.configure",
            "panel.add",
            "panel.resync",
            "plan.create",
            "plan.disable",
            "menu.reorder",
            "admin.create",
            "role.create",
        } <= actions


async def test_receipt_review_streams_privately_and_each_money_change_posts_once(
    admin_case: Case,
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = admin_case
    image = await sanitize(sample_image("maroon"))
    async with sessions.begin() as db:
        user = User(telegram_id=CHAT)
        db.add(user)
        await db.flush()
        now = await queue.database_now(db)
        payment = Payment(
            user_id=user.id,
            provider="card_to_card",
            kind="wallet_topup",
            amount=500_000,
            unique_amount=500_001,
            status="pending",
            idempotency_key="admin-review-fixture",
            expires_at=now + timedelta(minutes=20),
        )
        db.add(payment)
        await db.flush()
        receipt = await checkout.submit_receipt(db, CHAT, payment.id, image, case.cipher)
        payment_id, user_id, receipt_id = payment.id, user.id, receipt.id
    path = BASE + f"/payments/{payment_id}/receipts/{receipt_id}/image"
    assert (await case.client.get(path)).status_code == 401
    await case.login("viewer")
    assert (await case.client.get(path)).status_code == 403
    staff = await case.login("sales")
    cookie = case.client.cookies.get(admin_auth.COOKIE)
    assert cookie is not None
    logged_in_at = case.clock.now
    case.clock.now += timedelta(minutes=1)

    async def no_wait(seconds: int) -> None:
        return None

    monkeypatch.setattr(events, "asyncio", SimpleNamespace(sleep=no_wait))
    stream = await case.client.get(BASE + "/events", headers={"Last-Event-ID": "0"})
    assert stream.status_code == 200 and stream.headers["content-type"].startswith(
        "text/event-stream"
    )
    assert "event: receipt" in stream.text and f'"entity_id": "{payment_id}"' in stream.text
    async with sessions() as db:
        active = await db.get_one(AdminSession, admin_auth.digest(cookie))
        assert active.last_seen_at == logged_in_at
    jpeg = await case.client.get(path)
    assert jpeg.status_code == 200 and jpeg.content == image.data
    assert (
        jpeg.headers["content-type"] == "image/jpeg" and jpeg.headers["cache-control"] == "no-store"
    )
    headers = {"X-CSRF-Token": staff["csrf_token"]}
    for _ in range(2):
        reviewed = await case.client.post(
            BASE + f"/payments/{payment_id}/review", headers=headers, json={"action": "approve"}
        )
        assert reviewed.status_code == 200 and reviewed.json()["status"] == "approved"
    owner = await case.login()
    headers = {"X-CSRF-Token": owner["csrf_token"]}
    adjust = BASE + f"/users/{user_id}/wallet"
    data = {"amount": 40_000, "key": "safe-testing-id", "reason": "Fixture adjustment"}
    first = await case.client.post(adjust, headers=headers, json=data)
    second = await case.client.post(adjust, headers=headers, json=data)
    assert first.status_code == 200 and first.json() == second.json()
    assert (
        await case.client.post(adjust, headers=headers, json={**data, "amount": 40_010})
    ).status_code == 409
    assert (
        await case.client.post(
            adjust, headers=headers, json={**data, "reason": "Different fixture"}
        )
    ).status_code == 409
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(WalletEntry)) == 2
        assert (
            await db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.action == "wallet.adjust")
            )
            == 1
        )
        assert (await db.get_one(User, user_id)).balance_cached == 540_001


async def test_owner_telegram_management_is_direct_private_and_bound(
    admin_case: Case,
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    case = admin_case
    monkeypatch.setattr(
        telegram_admin, "queue", SimpleNamespace(database_now=case.clock.database_now)
    )
    stub = StubTelegram()
    runtime = build_bot(
        case.app.state.settings, sessions, session=stub, throttle=Throttle(count(0, 2).__next__)
    )
    synthetic_id = command_payload(1)["message"]["from"]["id"]
    release_file = tmp_path / "update.json"
    inbox = tmp_path / "update-requests"
    inbox.mkdir()
    monkeypatch.setattr(release_updates, "STATUS", release_file)
    monkeypatch.setattr(release_updates, "INBOX", inbox)
    fake = FakeXui()
    fake.inbounds[0].update(remark="Test route", port=20000)

    @asynccontextmanager
    async def staged_driver(panel, cipher):
        assert panel.is_staging
        creds = parse_credentials(cipher.decrypt(panel.credentials_enc))
        async with open_xui(BASE_URL, creds, transport=fake.transport()) as driver:
            yield driver

    monkeypatch.setattr(admin_catalog.panels, "driver_for", staged_driver)
    release_file.write_text(
        json.dumps(
            {
                "current": "0.5.6",
                "tag": "v0.5.7",
                "revision": "a" * 40,
                "phase": "ready",
                "telegram": True,
            }
        ),
        encoding="utf-8",
    )
    image = await sanitize(sample_image("maroon"))
    async with sessions.begin() as db:
        owner = (await db.scalars(select(Admin).where(Admin.username == "owner"))).one()
        owner.telegram_id = synthetic_id
        plan = Plan(name="Synthetic plan", duration_days=30, price=123_000)
        customer = User(telegram_id=CHAT)
        db.add_all((plan, customer))
        await db.flush()
        panel_id = await admin_catalog.panels.register_xui(
            db,
            name="Test connection",
            url=BASE_URL,
            credentials=XuiCredentials(
                username=SecretStr("fake-user"),
                password=SecretStr("fake-password"),
                identity_key=SecretStr("synthetic-key-" * 4),
            ),
            cipher=case.cipher,
            actor=audit.SYSTEM,
            is_staging=True,
        )
        service = Service(
            user_id=customer.id,
            panel_id=panel_id,
            remote_ref="fixture",
            status="active",
            plan_snapshot={},
            traffic_total=2**30,
        )
        db.add(service)
        await db.flush()
        service_id = service.id
        payment = Payment(
            user_id=customer.id,
            provider="card_to_card",
            kind="wallet_topup",
            amount=500_000,
            unique_amount=500_001,
            status="pending",
            idempotency_key="telegram-admin-fixture",
            expires_at=await queue.database_now(db) + timedelta(minutes=20),
        )
        db.add(payment)
        await db.flush()
        await checkout.submit_receipt(db, CHAT, payment.id, image, case.cipher)
        owner_id, plan_id, payment_id = owner.id, plan.id, payment.id

    path = BASE + "/auth/telegram"
    assert (await case.client.get(path)).status_code == 401
    await feed(runtime, command_payload(70, "/start"))
    markup = stub.sends[-1].reply_markup
    assert markup and any(
        button.url == "https://t.me/example_mirana_bot?start=manage"
        for row in markup.inline_keyboard
        for button in row
    )
    await feed(runtime, command_payload(1, "/admin"))
    access_markup = stub.sends[-1].reply_markup
    assert access_markup and access_markup.inline_keyboard[-1][0].url == f"{ORIGIN}/#/"
    session = await case.login()
    csrf = session["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    assert (await case.client.get(path)).json()["persistent_owner"]
    assert (await case.client.post(path)).status_code == 403
    assert (await case.client.post(path, headers=headers)).status_code == 409
    code = "x" * 32
    coordinates = command_payload(74, "/topic_id")
    coordinates["message"].update(
        chat={"type": "supergroup", "id": -1001234567890, "is_forum": True},
        message_thread_id=42,
        is_topic_message=True,
    )
    await feed(runtime, coordinates)
    assert stub.sends[-1].chat_id == -1001234567890
    assert stub.sends[-1].message_thread_id == 42
    assert "-1001234567890" in stub.sends[-1].text and "42" in stub.sends[-1].text
    async with sessions() as db:
        row = await db.get_one(TelegramAdminAccess, owner_id)
        assert row.persistent_owner and row.code_hash is None
    group = command_payload(2, f"/admin {code}")
    group["message"]["chat"] = {"type": "supergroup", "id": -1001234567890}
    await feed(runtime, group)
    group_markup = stub.sends[-1].reply_markup
    assert group_markup and group_markup.inline_keyboard[0][0].url == (
        "https://t.me/example_mirana_bot?start=manage"
    )
    foreign = command_payload(3, f"/admin {code}")
    foreign["message"]["chat"] = {"type": "private", "id": synthetic_id + 1}
    foreign["message"]["from"] = {**foreign["message"]["from"], "id": synthetic_id + 1}
    await feed(runtime, foreign)
    assert stub.sends[-1].reply_markup is None
    foreign["update_id"] = 71
    foreign["message"]["text"] = "/start"
    await feed(runtime, foreign)
    markup = stub.sends[-1].reply_markup
    assert markup and all(
        button.url != "https://t.me/example_mirana_bot?start=manage"
        for row in markup.inline_keyboard
        for button in row
    )
    await feed(runtime, command_payload(4, f"/admin {code}"))
    home = stub.sends[-1]
    assert home.protect_content is True and code not in home.text
    assert "مدیریت ربات" in home.text
    access_state = (await case.client.get(path)).json()
    assert access_state["persistent_owner"] and access_state["active_until"] is None
    home_markup = home.reply_markup
    assert home_markup and home_markup.inline_keyboard[-1][0].url == f"{ORIGIN}/#/"
    assert [len(row) for row in home_markup.inline_keyboard] == [2, 2, 2, 1, 1]
    await feed(runtime, command_payload(5, f"/admin {code}"))
    rejected_markup = stub.sends[-1].reply_markup
    assert rejected_markup and rejected_markup.inline_keyboard[1][0].callback_data

    turns = count(6)

    async def choose(label: str, *, photo: bool = False, data: str | None = None) -> None:
        target = data or callback_for(stub.screens[-1], label)
        await feed(runtime, callback_payload(next(turns), target, photo=photo))

    await choose("", data=callback_for(home, "پلن و پنل"))
    go_plans = callback_for(stub.screens[-1], "پلن‌ها")
    await choose("پنل‌های اتصال")
    await choose("Test connection")
    assert "نشانی پایهٔ اشتراک ثبت نشده" in stub.screens[-1].text
    await choose("همگام‌سازی اینباندها")
    await choose("تأیید و اعمال")
    assert "#1 · Test route · 20000" in stub.screens[-1].text
    assert not fake.mutations
    async with sessions() as db:
        assert (
            await db.scalar(
                select(PanelInbound.port).where(
                    PanelInbound.panel_id == panel_id, PanelInbound.inbound_ref == "1"
                )
            )
            == 20000
        )
    await choose("", data=callback_for(home, "فروش"))
    await choose("سرویس‌ها")
    await choose(f"سرویس #{service_id}")
    assert "حجم 1.07 گیگابایت" in stub.screens[-1].text
    await choose("", data=callback_for(home, "دسترسی‌ها"))
    group_settings = callback_for(home, "سیستم")
    await choose("مدیران")
    await choose("manager · فعال")
    assert "نقش" in stub.screens[-1].text
    await choose("غیرفعال‌کردن")
    await choose("تأیید و اعمال")
    async with sessions() as db:
        manager = await db.scalar(select(Admin).where(Admin.username == "manager"))
        assert manager is not None and manager.status == "disabled"
    await choose("", data=group_settings)
    await choose("🔄 به‌روزرسانی میرانا")
    assert "v0.5.7" in stub.screens[-1].text
    await choose("نصب نسخهٔ جدید")
    approve_update = callback_for(stub.screens[-1], "تأیید و اعمال")
    await choose("", data=approve_update)
    assert (inbox / "request").read_text(encoding="ascii") == f"v0.5.7 {'a' * 40}\n"
    await choose("", data=approve_update)
    async with sessions() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "deploy.update_confirmed")
            )
            == 1
        )
    await choose("", data=callback_for(home, "تنظیمات"))
    await choose("فروشگاه")
    await choose("واحد نمایش مبلغ")
    await choose("ریال")
    await choose("تأیید و اعمال")
    async with sessions() as db:
        assert await SettingsStore().get(db, defaults.CURRENCY_DISPLAY) == "rial"
    await choose("", data=go_plans)
    await choose("Synthetic plan · فعال")
    assert "12,300 تومان" in stub.screens[-1].text
    await choose("تغییر قیمت")
    await feed(runtime, command_payload(next(turns), "/admin_text ۱۲٫۳۴"))
    assert "حداکثر یک رقم" in stub.screens[-1].text
    await feed(runtime, command_payload(next(turns), "/admin_text ۵۰٬۰۰۰٫۱"))
    assert "50,000.1 تومان" in stub.screens[-1].text
    async with sessions() as db:
        assert (await db.get_one(Plan, plan_id)).price == 123_000
    price_confirm = callback_for(stub.screens[-1], "تأیید و اعمال")
    await choose("", data=price_confirm)
    assert "50,000.1 تومان" in stub.screens[-1].text
    await choose("", data=price_confirm)
    async with sessions() as db:
        assert (await db.get_one(Plan, plan_id)).price == 500_001
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.actor_id == owner_id, AuditLog.action == "plan.update")
            )
            == 1
        )
    await choose("", data=go_plans)
    await choose("Synthetic plan · فعال")
    await choose("غیرفعال‌کردن")
    obsolete = callback_for(stub.screens[-1], "تأیید و اعمال")
    await choose("انصراف")
    await choose("", data=obsolete)
    async with sessions() as db:
        assert (await db.get_one(Plan, plan_id)).enabled
    await choose("پلن و پنل")
    await choose("پلن‌ها")
    await choose("Synthetic plan · فعال")
    await choose("غیرفعال‌کردن")
    confirm = callback_for(stub.screens[-1], "تأیید و اعمال")
    await choose("", data=confirm)
    await choose("", data=confirm)
    async with sessions() as db:
        assert not (await db.get_one(Plan, plan_id)).enabled
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.actor_id == owner_id,
                    AuditLog.action == "plan.disable",
                )
            )
            == 1
        )

    await choose("محتوا")
    await choose("متن‌های ربات")
    await choose("خوشامدگویی · فارسی")
    await choose("ویرایش متن")
    await feed(runtime, command_payload(next(turns), "/admin_text <hello>"))
    assert "&lt;hello&gt;" in stub.screens[-1].text
    await choose("تأیید و اعمال")
    await choose("فروش")
    await choose("رسیدهای در انتظار")
    await choose(f"#{payment_id} · 500,001 ریال")
    await choose("مشاهدهٔ تصویر رسید")
    photo = stub.requests[-1]
    assert isinstance(photo, SendPhoto) and photo.protect_content
    assert photo.reply_markup and photo.reply_markup.inline_keyboard[0][0].callback_data
    await choose("", photo=True, data=photo.reply_markup.inline_keyboard[0][0].callback_data)
    await choose("تأیید و اعمال")
    async with sessions() as db:
        assert (await db.get_one(Payment, payment_id)).status == "approved"
        assert await db.scalar(select(func.count()).select_from(WalletEntry)) == 1

    await feed(runtime, command_payload(next(turns), "/admin"))
    await choose("تنظیمات")
    await choose("وضعیت ربات")
    await choose("حالت نگهداری")
    await choose("فعال‌کردن")
    await choose("تأیید و اعمال")
    await feed(runtime, command_payload(next(turns), "/admin"))
    assert stub.screens[-1].reply_markup is not None
    async with sessions() as db:
        assert await SettingsStore().get(db, defaults.MAINTENANCE_MODE)
    assert (await case.client.get(path)).json()["persistent_owner"]
    case.clock.now += timedelta(minutes=6)
    await choose("", data=callback_for(home, "تنظیمات"))
    await choose("وضعیت ربات")
    await choose("حالت نگهداری")
    assert callback_for(stub.screens[-1], "غیرفعال‌کردن")
    assert (await case.client.post(BASE + "/auth/logout", headers=headers)).status_code == 204
    case.clock.now += timedelta(days=2)
    await feed(runtime, command_payload(next(turns), "/admin"))
    assert "مدیریت ربات" in stub.screens[-1].text
    await choose("پلن و پنل")
    await choose("پلن‌ها")
    await choose("Synthetic plan · غیرفعال")
    assert "50,000.1 تومان" in stub.screens[-1].text
    session = await case.login()
    csrf = session["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    assert (await case.client.get(path)).json()["persistent_owner"]
    assert (await case.client.delete(path, headers=headers)).status_code == 409
    async with sessions.begin() as db:
        owner = await db.get_one(Admin, owner_id)
        owner.telegram_id = None
        owner.security_version += 1
    await feed(runtime, command_payload(next(turns), "/admin"))
    denied = stub.sends[-1].reply_markup
    assert denied is None or all(
        button.callback_data is None for row in denied.inline_keyboard for button in row
    )


async def test_non_owner_telegram_access_still_expires(
    admin_case: Case, sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = admin_case
    monkeypatch.setattr(
        telegram_admin, "queue", SimpleNamespace(database_now=case.clock.database_now)
    )
    async with sessions.begin() as db:
        manager = (await db.scalars(select(Admin).where(Admin.username == "manager"))).one()
        manager.telegram_id = CHAT
    session = await case.login("manager")
    csrf = session["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    path = BASE + "/auth/telegram"
    issue = await case.client.post(path, headers=headers)
    assert issue.status_code == 200
    bot_id = telegram_admin.configured_bot(case.app.state.settings)
    assert bot_id is not None
    async with sessions.begin() as db:
        assert await telegram_admin.connect(db, CHAT, bot_id, issue.json()["code"])
        access = await telegram_admin.active(db, CHAT, bot_id)
        assert access is not None and access.active_until is not None
    assert not (await case.client.get(path)).json()["persistent_owner"]
    case.clock.now += timedelta(minutes=31)
    async with sessions.begin() as db:
        assert await telegram_admin.active(db, CHAT, bot_id) is None


async def test_telegram_settings_save_tomans_and_topic_routes(
    admin_case: Case, sessions: Sessions
) -> None:
    user_id = command_payload(1)["message"]["from"]["id"]
    _, _, location_id, _ = await configure(sessions, admin_case.cipher)
    async with sessions.begin() as db:
        owner = (await db.scalars(select(Admin).where(Admin.username == "owner"))).one()
        owner.telegram_id = user_id
        trial = Plan(name="Available trial", duration_days=7, price=0, is_test=True)
        unrouted = Plan(name="Unrouted trial", duration_days=7, price=0, is_test=True)
        db.add_all((trial, unrouted))
        await db.flush()
        trial_id = trial.id
        db.add(PlanLocation(plan_id=trial_id, location_id=location_id))
    stub = StubTelegram()
    runtime = build_bot(
        admin_case.app.state.settings,
        sessions,
        session=stub,
        throttle=Throttle(count(0, 2).__next__),
    )
    steps = count(1)

    async def send(value: str) -> None:
        update = command_payload(next(steps), value)
        if not value.startswith("/"):
            update["message"].pop("entities")
        await feed(runtime, update)

    async def choose(label: str) -> str:
        screen = stub.screens[-1]
        assert screen.reply_markup
        button = next(
            item
            for row in screen.reply_markup.inline_keyboard
            for item in row
            if item.text.startswith(label)
        )
        assert button.callback_data
        await feed(runtime, callback_payload(next(steps), button.callback_data))
        return button.callback_data

    await send("/admin")
    await choose("تنظیمات")
    await choose("پرداخت")
    await choose("مبالغ شارژ کیف پول")
    await choose("✏️ تغییر مقدار")
    messages_sent = len(stub.sends)
    await send("مبلغ نامعتبر")
    assert "مقدار معتبر نیست" in stub.screens[-1].text
    screen = stub.screens[-1]
    assert isinstance(screen, EditMessageText) and screen.message_id == 100
    assert len(stub.sends) == messages_sent
    await send("۶۰٬۰۰۰\n۱۲۰٬۰۰۰\n۲۴۰٬۰۰۰")
    assert "مقدار جدید" in stub.screens[-1].text
    assert "240,000 تومان" in stub.screens[-1].text
    async with sessions() as db:
        assert (
            await SettingsStore().get(db, defaults.TOPUP_PRESETS) == defaults.TOPUP_PRESETS.default
        )
    confirmation = await choose("تأیید و اعمال")
    assert "تغییر ثبت شد" in stub.screens[-1].text
    await feed(runtime, callback_payload(next(steps), confirmation))
    assert "منقضی شده" in stub.screens[-1].text

    await choose("تنظیمات")
    await choose("گزارش‌ها")
    await choose("تاپیک‌های گزارش تلگرام")
    await choose("رسیدها")
    await choose("✏️ تنظیم مقصد")
    await send("-۱۰۰۱۲۳۴۵۶۷۸۹۰ ۴۲")
    await choose("تأیید و اعمال")
    await choose("🧪 ارسال پیام آزمایشی")
    assert "در صف ارسال" in stub.screens[-1].text
    async with sessions() as db:
        store = SettingsStore()
        assert await store.get(db, defaults.TOPUP_PRESETS) == [600_000, 1_200_000, 2_400_000]
        topic = (await store.get(db, defaults.ADMIN_TOPICS)).receipts
        assert topic == defaults.TopicDestination(chat_id=-1001234567890, thread_id=42)
        job = await db.scalar(select(Job).where(Job.type == "operations.topic_report"))
        assert job is not None and job.payload["thread_id"] == 42
        events = await db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.entity_id == defaults.TOPUP_PRESETS.key)
        )
        assert events == 1
    await choose("پاک کردن مقدار")
    await choose("انصراف")
    assert "42" in stub.screens[-1].text
    await choose("پاک کردن مقدار")
    await choose("تأیید و اعمال")
    assert "تنظیم نشده" in stub.screens[-1].text

    await send("/admin")
    await choose("تنظیمات")
    await choose("عضویت و تست")
    await choose("پلن آزمایشی")
    keyboard = stub.screens[-1].reply_markup
    assert keyboard and all(
        button.text != "Unrouted trial" for row in keyboard.inline_keyboard for button in row
    )
    await choose("Available trial")
    async with sessions.begin() as db:
        location = await db.get_one(Location, location_id)
        location.enabled = False
    await choose("تأیید و اعمال")
    assert "دیگر قابل ذخیره نیست" in stub.screens[-1].text
    async with sessions() as db:
        assert await SettingsStore().get(db, defaults.TRIAL_PLAN_ID) is None


async def test_telegram_admin_language_permissions_and_advanced_settings(
    admin_case: Case, sessions: Sessions
) -> None:
    user_id = command_payload(1)["message"]["from"]["id"]
    async with sessions.begin() as db:
        owner = (await db.scalars(select(Admin).where(Admin.username == "owner"))).one()
        owner.telegram_id = user_id
    stub = StubTelegram()
    runtime = build_bot(admin_case.app.state.settings, sessions, session=stub)
    steps = count(1)

    async def send(value: str) -> None:
        update = command_payload(next(steps), value)
        update["message"]["from"] = {**update["message"]["from"], "language_code": "en"}
        if not value.startswith("/"):
            update["message"].pop("entities")
        await feed(runtime, update)

    async def choose(label: str) -> str:
        choice = callback_for(stub.screens[-1], label)
        await feed(runtime, callback_payload(next(steps), choice))
        return choice

    await send("/admin")
    markup = stub.screens[-1].reply_markup
    assert markup and [item.text for row in markup.inline_keyboard[:3] for item in row] == [
        "فروش",
        "پلن و پنل",
        "محتوا",
        "تنظیمات",
        "سیستم",
        "دسترسی‌ها",
    ]
    await choose("زبان / Language")
    await choose("English")
    await send("/admin")
    await choose("Settings")
    await choose("Payments")
    await choose("Receipt risk")
    await choose("Automatic approval limit")
    await choose("✏️ Change value")
    await send("۱۵٬۰۰۰")
    assert "15,000 Toman" in stub.screens[-1].text
    await choose("Confirm change")
    await choose("Back")
    await choose("Back")
    await choose("Minimum payment offset")
    await choose("✏️ Custom value")
    await send("۱۰۰۰")
    await choose("Confirm change")
    assert "must be at or below the maximum" in stub.screens[-1].text

    await send("/admin")
    await choose("Language / زبان")
    await choose("فارسی")
    await choose("تنظیمات")
    await choose("فروشگاه")
    await choose("دسته‌های پلن")
    await choose("✏️ تغییر مقدار")
    await send("basic | پایه | توضیح فارسی | English description")
    await choose("تأیید و اعمال")

    await send("/admin")
    await choose("دسترسی‌ها")
    await choose("مدیران")
    await choose("manager · فعال")
    await choose("تغییر نقش")
    await choose("مشاهده‌گر")
    await choose("تأیید و اعمال")
    assert "مشاهده‌گر" in stub.screens[-1].text

    await send("/admin")
    await choose("دسترسی‌ها")
    await choose("نقش‌ها")
    await choose("مشاهده‌گر")
    await choose("＋ دیدن مدیران")
    done = await choose("تأیید و اعمال")
    assert callback_for(stub.screens[-1], "✓ دیدن مدیران")
    await feed(runtime, callback_payload(next(steps), done))
    assert "منقضی شده" in stub.screens[-1].text
    async with sessions() as db:
        store = SettingsStore()
        assert await store.get(db, defaults.DEFAULT_LANGUAGE) == "fa"
        assert await store.get(db, defaults.UNIQUE_AMOUNT_MIN) == defaults.UNIQUE_AMOUNT_MIN.default
        risk = await store.get(db, defaults.RECEIPT_RISK)
        assert (risk.auto_max_rial, risk.min_confidence) == (150_000, 90)
        families = await store.get(db, defaults.PLAN_FAMILIES)
        assert [(row.key, row.title, row.description_en) for row in families] == [
            ("basic", "پایه", "English description")
        ]
        role = await db.scalar(select(Role).where(Role.key == "viewer"))
        manager = await db.scalar(select(Admin).where(Admin.username == "manager"))
        assert role is not None and manager is not None and manager.role_id == role.id
        assert "admins.read" in await admin_identities.grants(db, role.id)
        event_count = await db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == "role.permission")
        )
        assert event_count == 1


async def test_order_timeline_masks_related_records_by_permission(
    admin_case: Case, sessions: Sessions
) -> None:
    _, plan, location, harness = await configure(sessions, admin_case.cipher)
    async with sessions.begin() as db:
        user = User(telegram_id=CHAT)
        db.add(user)
        await db.flush()
        await ledger.credit(
            db, user.id, 500_000, reason="fixture", idempotency_key="timeline-fixture"
        )
        order = await orders.quote_new(
            db, CHAT, plan, location, "timeline-fixture", requested_name="Timeline config"
        )
        order_id = order.id
        await checkout.pay_wallet(db, CHAT, order_id)
    await harness.job(orders.PROVISION, harness.service.apply_order)

    await admin_case.login()
    url = f"{BASE}/orders/{order_id}/timeline"
    response = await admin_case.client.get(url)
    assert response.status_code == 200
    result = response.json()
    assert result["config_name"] == "Timeline config"
    assert result["service_status"] == "active" and result["job_status"] == "completed"
    assert {item["kind"] for item in result["events"]} == {"order", "payment", "service", "job"}
    for search in (f"#{order_id}", "timeline"):
        result = (await admin_case.client.get(f"{BASE}/orders", params={"search": search})).json()
        assert [item["id"] for item in result["items"]] == [order_id]

    admin_case.client.cookies.clear()
    await admin_case.login("viewer")
    response = await admin_case.client.get(url)
    assert response.status_code == 200
    limited = response.json()
    assert limited["service_status"] is None and limited["job_status"] is None
    assert {item["kind"] for item in limited["events"]} == {"order"}
