from asyncio import to_thread
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr
from sqlalchemy import func, select
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from app.api.admin.deps import (
    DB,
    Active,
    Client,
    Cookie,
    auth_error,
    require,
    requirements,
    signed_in,
)
from app.core.admin_credentials import totp_qr_rows
from app.core.config import Settings
from app.core.errors import AuthorizationError, InvalidOperation
from app.jobs import queue
from app.models import Admin, AdminPasskey, AdminSession
from app.services import admin_auth, admin_passkeys, audit, telegram_admin

public = APIRouter(
    prefix="/auth", tags=["admin authentication"], dependencies=[Depends(requirements)]
)
private = APIRouter(prefix="/auth", tags=["admin security"], dependencies=[Depends(signed_in)])
Elevated = Annotated[admin_auth.Current, Depends(require(elevated=True))]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Password(Input):
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class NewPassword(Input):
    password: Annotated[SecretStr, Field(min_length=12, max_length=128)]


class Login(Password):
    username: Annotated[str, Field(min_length=1, max_length=64)]


class Answer(Input):
    token: Annotated[str, Field(min_length=43, max_length=43)]
    method: admin_auth.Factor
    code: Annotated[SecretStr, Field(max_length=32)] | None = None
    credential: dict[str, JsonValue] | None = None


class ChallengeOut(BaseModel):
    token: str
    factors: list[admin_auth.Factor]
    public_key: dict[str, JsonValue] | None


class SessionOut(BaseModel):
    id: int
    username: str
    role: str
    permissions: list[str]
    csrf_token: str
    step_up: bool
    second_factor_enabled: bool
    totp_enabled: bool


class StepUpOut(BaseModel):
    step_up: Literal[True] = True


class PasskeyOut(BaseModel):
    id: str
    label: str


class DeviceSessionOut(BaseModel):
    id: str
    current: bool
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


class PasskeyEnroll(Input):
    token: Annotated[str, Field(min_length=43, max_length=43)]
    label: Annotated[str, Field(min_length=1, max_length=80)]
    credential: dict[str, JsonValue]


class TotpEnroll(Input):
    token: Annotated[str, Field(min_length=43, max_length=43)]
    code: Annotated[SecretStr, Field(min_length=6, max_length=6)]


class TotpSetupOut(BaseModel):
    token: str
    secret: str
    qr_rows: list[str]


def _challenge(challenge: admin_auth.Challenge) -> ChallengeOut:
    return ChallengeOut(
        token=challenge.token, factors=list(challenge.factors), public_key=challenge.public_key
    )


@public.post("/login/start")
async def login_start(
    data: Login, response: Response, db: DB, client: Client
) -> ChallengeOut | SessionOut:
    try:
        result = await admin_auth.begin(
            db,
            data.username.strip(),
            data.password,
            client.ip,
            client.rp_id,
            allow_local_owner_password=client.allow_local_owner_password,
        )
    except AuthorizationError as error:
        await db.commit()
        raise auth_error(error) from None
    if isinstance(result, admin_auth.Challenge):
        return _challenge(result)
    assert result is not None
    return await _sign_in(db, response, result.token, client.allow_local_owner_password)


@public.post("/login/finish")
async def login_finish(data: Answer, response: Response, db: DB, client: Client) -> SessionOut:
    try:
        result = await admin_auth.finish(
            db,
            data.token,
            client.ip,
            data.method,
            code=data.code,
            credential=data.credential,
            cipher=client.cipher,
            origin=client.origin,
            rp_id=client.rp_id,
        )
    except AuthorizationError as error:
        await db.commit()
        raise auth_error(error) from None
    assert result is not None
    return await _sign_in(db, response, result.token, client.allow_local_owner_password)


async def _sign_in(
    db: DB, response: Response, token: str, allow_local_owner_password: bool
) -> SessionOut:
    await db.flush()
    ctx = await admin_auth.current(
        db, token, touch=False, allow_local_owner_password=allow_local_owner_password
    )
    response.set_cookie(
        admin_auth.COOKIE,
        token,
        max_age=int(admin_auth.ABSOLUTE.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
    return _session(ctx, token)


def _session(ctx: admin_auth.Current, token: str | None) -> SessionOut:
    assert token is not None
    return SessionOut(
        id=ctx.admin.id,
        username=ctx.admin.username,
        role=ctx.role_key,
        permissions=sorted(ctx.permissions),
        csrf_token=admin_auth.csrf_token(token),
        step_up=ctx.elevated,
        second_factor_enabled=ctx.second_factor_enabled,
        totp_enabled=ctx.admin.totp_secret_enc is not None,
    )


@private.get("/session")
async def session_info(ctx: Active, cookie: Cookie) -> SessionOut:
    return _session(ctx, cookie)


_SESSION_LIMIT = 100


class TelegramAccessOut(BaseModel):
    linked: bool
    available: bool
    active_until: datetime | None
    pending_until: datetime | None
    persistent_owner: bool
    elevated_until: datetime | None


class TelegramGrantOut(BaseModel):
    code: str = Field(repr=False)
    expires_at: datetime


def _telegram_bot(request: Request) -> int | None:
    settings: Settings = request.app.state.settings
    return telegram_admin.configured_bot(settings)


@private.get("/telegram")
async def telegram_access(request: Request, db: DB, ctx: Active) -> TelegramAccessOut:
    bot_id = _telegram_bot(request)
    status = await telegram_admin.status(db, ctx, bot_id)
    return TelegramAccessOut(
        linked=ctx.admin.telegram_id is not None,
        available=telegram_admin.eligible(ctx, bot_id),
        active_until=status.active_until,
        pending_until=status.pending_until,
        persistent_owner=status.persistent_owner,
        elevated_until=status.elevated_until,
    )


@private.post("/telegram")
async def issue_telegram(
    request: Request,
    response: Response,
    db: DB,
    ctx: Elevated,
) -> TelegramGrantOut:
    try:
        grant = await telegram_admin.issue(db, ctx, _telegram_bot(request))
    except AuthorizationError as error:
        raise auth_error(error) from None
    response.headers["Cache-Control"] = "no-store"
    return TelegramGrantOut(code=grant.code, expires_at=grant.expires_at)


@private.post("/telegram/confirm", status_code=204)
async def confirm_telegram(request: Request, db: DB, ctx: Elevated) -> None:
    try:
        await telegram_admin.confirm_sensitive(db, ctx, _telegram_bot(request))
    except AuthorizationError as error:
        raise auth_error(error) from None


@private.delete("/telegram", status_code=204)
async def revoke_telegram(db: DB, ctx: Active) -> None:
    await telegram_admin.revoke(db, ctx.admin.id)


def _session_ref(value: AdminSession) -> str:
    return admin_auth.digest(f"mirana:session-ref:{value.token_hash}")


@private.get("/sessions")
async def sessions(db: DB, ctx: Active) -> list[DeviceSessionOut]:
    now = await queue.database_now(db)
    active = await db.scalars(
        select(AdminSession)
        .where(
            AdminSession.admin_id == ctx.admin.id,
            AdminSession.security_version == ctx.admin.security_version,
            AdminSession.expires_at > now,
            AdminSession.last_seen_at > now - admin_auth.IDLE,
        )
        .order_by(AdminSession.last_seen_at.desc())
        .limit(_SESSION_LIMIT)
    )
    return [
        DeviceSessionOut(
            id=_session_ref(value),
            current=value.token_hash == ctx.session.token_hash,
            created_at=value.created_at,
            last_seen_at=value.last_seen_at,
            expires_at=value.expires_at,
        )
        for value in active
    ]


@private.delete("/sessions/{session_id}", status_code=204)
async def revoke_session(
    session_id: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")],
    db: DB,
    ctx: Elevated,
) -> None:
    devices = await db.scalars(
        select(AdminSession)
        .where(
            AdminSession.admin_id == ctx.admin.id,
            AdminSession.security_version == ctx.admin.security_version,
        )
        .order_by(AdminSession.last_seen_at.desc())
        .limit(_SESSION_LIMIT)
    )
    session = next((value for value in devices if _session_ref(value) == session_id), None)
    if session is None:
        raise HTTPException(404, "Session not found.")
    if session.token_hash == ctx.session.token_hash:
        raise HTTPException(409, "Use logout to close this session.")
    locked = await db.get(
        AdminSession,
        session.token_hash,
        with_for_update={"skip_locked": True},
        populate_existing=True,
    )
    if locked is None:
        raise HTTPException(409, "Session is currently busy.")
    await db.delete(locked)
    await audit.log(
        db, actor=ctx.actor, action="admin.session_revoked", entity="admin", entity_id=ctx.admin.id
    )


@private.post("/logout", status_code=204)
async def logout(response: Response, db: DB, ctx: Active) -> None:
    await db.delete(ctx.session)
    await audit.log(
        db, actor=ctx.actor, action="admin.logout", entity="admin", entity_id=ctx.admin.id
    )
    response.delete_cookie(
        admin_auth.COOKIE, path="/", secure=True, httponly=True, samesite="strict"
    )


@private.post("/step-up/start")
async def step_start(
    data: Password, db: DB, client: Client, ctx: Active
) -> ChallengeOut | StepUpOut:
    try:
        result = await admin_auth.begin(
            db,
            ctx.admin.username,
            data.password,
            client.ip,
            client.rp_id,
            active=ctx,
            allow_local_owner_password=client.allow_local_owner_password,
        )
    except AuthorizationError as error:
        await db.commit()
        raise auth_error(error) from None
    if isinstance(result, admin_auth.Challenge):
        return _challenge(result)
    assert result is None
    return StepUpOut()


@private.put("/password", status_code=204)
async def update_password(data: NewPassword, response: Response, db: DB, ctx: Elevated) -> None:
    try:
        await admin_auth.change_password(db, ctx, data.password)
    except InvalidOperation:
        raise HTTPException(400, "Choose a different administrator password.") from None
    response.delete_cookie(
        admin_auth.COOKIE, path="/", secure=True, httponly=True, samesite="strict"
    )


@private.post("/step-up/finish", status_code=204)
async def step_finish(data: Answer, db: DB, client: Client, ctx: Active) -> None:
    try:
        await admin_auth.finish(
            db,
            data.token,
            client.ip,
            data.method,
            code=data.code,
            credential=data.credential,
            cipher=client.cipher,
            origin=client.origin,
            rp_id=client.rp_id,
            active=ctx,
        )
    except AuthorizationError as error:
        await db.commit()
        raise auth_error(error) from None


@private.post("/totp/start")
async def totp_start(db: DB, client: Client, ctx: Elevated) -> TotpSetupOut:
    token, secret = await admin_auth.begin_totp(db, ctx, client.ip, client.cipher)
    qr_rows = await to_thread(totp_qr_rows, secret, ctx.admin.username)
    return TotpSetupOut(token=token, secret=secret, qr_rows=qr_rows)


@private.post("/totp/finish", status_code=204)
async def totp_finish(data: TotpEnroll, db: DB, client: Client, ctx: Elevated) -> None:
    try:
        await admin_auth.finish_totp(db, ctx, client.ip, data.token, data.code, client.cipher)
    except AuthorizationError as error:
        await db.commit()
        if isinstance(error, admin_auth.InvalidTotpCode):
            raise HTTPException(400, "Authenticator code did not match.") from None
        if isinstance(error, admin_auth.Limited):
            raise auth_error(error) from None
        raise HTTPException(410, "Authenticator setup expired.") from None


@private.post("/recovery")
async def recovery(db: DB, ctx: Elevated) -> dict[str, list[str]]:
    return {"codes": await admin_auth.rotate_recovery(db, ctx)}


@private.get("/passkeys")
async def passkeys(db: DB, ctx: Active) -> list[PasskeyOut]:
    values = await db.scalars(
        select(AdminPasskey)
        .where(AdminPasskey.admin_id == ctx.admin.id)
        .order_by(AdminPasskey.created_at)
    )
    return [
        PasskeyOut(id=bytes_to_base64url(value.credential_id), label=value.label)
        for value in values
    ]


@private.post("/passkeys/start")
async def passkey_start(db: DB, client: Client, ctx: Elevated) -> dict[str, JsonValue]:
    keys = await admin_passkeys.descriptors(db, ctx.admin.id)
    token, challenge = await admin_auth.issue(
        db,
        ctx.admin,
        client.ip,
        "passkey_setup",
        session_hash=ctx.session.token_hash,
    )
    return {
        "token": token,
        "public_key": admin_passkeys.registration_options(
            client.rp_id, challenge.challenge, ctx.admin, keys
        ),
    }


@private.post("/passkeys/finish", status_code=201)
async def passkey_finish(data: PasskeyEnroll, db: DB, client: Client, ctx: Elevated) -> PasskeyOut:
    try:
        challenge = await admin_auth.consume(
            db,
            data.token,
            client.ip,
            "passkey_setup",
            session_hash=ctx.session.token_hash,
            admin_id=ctx.admin.id,
        )
        admin = await db.get_one(Admin, ctx.admin.id, with_for_update=True, populate_existing=True)
        if admin.security_version != challenge.security_version:
            raise AuthorizationError("The registration challenge has expired.")
        first_factor = not await admin_auth.has_second_factor(db, admin)
        key = await admin_passkeys.register(
            db,
            ctx.admin.id,
            data.credential,
            origin=client.origin,
            rp_id=client.rp_id,
            challenge=challenge.challenge,
            label=data.label,
        )
    except AuthorizationError as error:
        await db.commit()
        raise auth_error(error) from None
    if first_factor:
        admin.security_version += 1
    await audit.log(
        db, actor=ctx.actor, action="admin.passkey_added", entity="admin", entity_id=ctx.admin.id
    )
    return PasskeyOut(id=bytes_to_base64url(key.credential_id), label=key.label)


@private.delete("/passkeys/{credential_id}", status_code=204)
async def passkey_delete(credential_id: str, db: DB, ctx: Elevated) -> None:
    if len(credential_id) > 1400:
        raise HTTPException(404, "Passkey not found.")
    try:
        identifier = base64url_to_bytes(credential_id)
    except (ValueError, TypeError):
        raise HTTPException(404, "Passkey not found.") from None
    admin = await db.get_one(Admin, ctx.admin.id, with_for_update=True, populate_existing=True)
    key = await db.get(AdminPasskey, identifier, with_for_update=True)
    if key is None or key.admin_id != ctx.admin.id:
        raise HTTPException(404, "Passkey not found.")
    count = await db.scalar(
        select(func.count()).select_from(AdminPasskey).where(AdminPasskey.admin_id == ctx.admin.id)
    )
    if admin.totp_secret_enc is None and count == 1:
        raise HTTPException(409, "Keep an enrolled second factor.")
    await db.delete(key)
    admin.security_version += 1
    ctx.session.security_version = admin.security_version
    ctx.session.elevated_until = None
    await audit.log(
        db, actor=ctx.actor, action="admin.passkey_removed", entity="admin", entity_id=ctx.admin.id
    )
