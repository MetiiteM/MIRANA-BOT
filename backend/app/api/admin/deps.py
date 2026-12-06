from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from hmac import compare_digest
from ipaddress import ip_address
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyCookie
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.admin.storefront_scope import scope_connection
from app.core.config import Settings
from app.core.errors import AuthorizationError, ConfigurationError
from app.core.security import SecretBox
from app.services import admin_auth

PREFIX = "/api/admin"
_COOKIE = APIKeyCookie(name=admin_auth.COOKIE, auto_error=False, scheme_name="AdminSession")
Cookie = Annotated[str | None, Security(_COOKIE)]


@dataclass(frozen=True, slots=True)
class AdminRequest:
    origin: str
    rp_id: str
    ip: str
    cipher: SecretBox
    allow_local_owner_password: bool


def requirements(request: Request) -> AdminRequest:
    settings: Settings = request.app.state.settings
    origin = str(settings.admin_origin).rstrip("/") if settings.admin_origin else None
    if settings.app_environment == "development" and origin is None:
        origin = f"http://localhost:{settings.api_port}"
    if (
        origin is None
        or settings.app_environment == "production"
        and not origin.startswith("https://")
    ):
        raise HTTPException(503, "Administrator origin is unavailable.")
    if settings.app_environment == "production" and request.url.scheme != "https":
        raise HTTPException(403, "Administrator access requires HTTPS.")
    host = urlsplit(origin).hostname
    if host is None:
        raise HTTPException(503, "Administrator origin is unavailable.")
    try:
        ip = ip_address(request.client.host) if request.client else None
    except ValueError:
        ip = None
    if settings.admin_ip_allowlist and (
        ip is None or not any(ip in network for network in settings.admin_ip_allowlist)
    ):
        raise HTTPException(403, "Administrator access is not allowed from this address.")
    supplied = request.headers.get("origin")
    if (
        supplied is not None or request.method not in {"GET", "HEAD", "OPTIONS"}
    ) and supplied != origin:
        raise HTTPException(403, "Administrator origin check failed.")
    try:
        cipher = SecretBox(settings)
    except ConfigurationError:
        raise HTTPException(503, "Administrator security configuration is unavailable.") from None
    allow_local = (
        settings.allows_local_owner_password
        and ip is not None
        and ip.is_loopback
        and request.url.hostname == host
    )
    return AdminRequest(origin, host, str(ip) if ip else "", cipher, allow_local)


async def session(request: Request) -> AsyncIterator[AsyncSession]:
    make: async_sessionmaker[AsyncSession] | None = request.app.state.admin_sessions
    scoped = await scope_connection(request)
    if scoped is not None:
        make = scoped.sessions
    if make is None:
        raise HTTPException(503, "Database is unavailable.")
    async with make.begin() as unit:
        yield unit


Client = Annotated[AdminRequest, Depends(requirements)]
DB = Annotated[AsyncSession, Depends(session, scope="function")]


def auth_error(error: AuthorizationError) -> HTTPException:
    if isinstance(error, admin_auth.Limited):
        return HTTPException(429, "Too many requests.", headers={"Retry-After": "60"})
    return HTTPException(401, "Administrator authentication failed.")


async def signed_in(request: Request, db: DB, client: Client, cookie: Cookie) -> admin_auth.Current:
    try:
        # The browser reconnects the event stream even without user activity.
        result = await admin_auth.current(
            db,
            cookie,
            touch=request.url.path != PREFIX + "/events",
            allow_local_owner_password=client.allow_local_owner_password,
        )
    except AuthorizationError as error:
        raise auth_error(error) from None
    if db.info.get("storefront") is not None and result.role_key != "owner":
        raise HTTPException(403, "The installation owner manages this storefront.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        sent = request.headers.get("x-csrf-token", "")
        if (
            cookie is None
            or not sent.isascii()
            or not compare_digest(sent, admin_auth.csrf_token(cookie))
        ):
            raise HTTPException(403, "CSRF check failed.")
    return result


Active = Annotated[admin_auth.Current, Depends(signed_in)]


def require(
    *permissions: str,
    elevated: bool = False,
    any_of: bool = False,
) -> Callable[..., Coroutine[Any, Any, admin_auth.Current]]:
    async def authorize(ctx: Active) -> admin_auth.Current:
        allowed = (
            bool(ctx.permissions.intersection(permissions))
            if any_of
            else ctx.permissions.issuperset(permissions)
        )
        if not allowed:
            raise HTTPException(403, "Administrator permission required.")
        if elevated and not ctx.elevated:
            raise HTTPException(403, "Recent administrator authentication required.")
        return ctx

    return authorize
