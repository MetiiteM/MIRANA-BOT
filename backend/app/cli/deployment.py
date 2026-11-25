"""Internal health and Telegram commands for the Compose installation."""

import argparse
import asyncio
from collections.abc import Awaitable, Callable
from urllib.error import URLError
from urllib.request import urlopen

from aiogram.exceptions import TelegramAPIError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.dispatcher import build_bot
from app.core.config import Settings
from app.core.db import DATABASE_ERRORS, create_engine, create_session_factory
from app.core.errors import AppError, ConfigurationError, InvalidOperation
from app.core.readiness import ready_path
from app.models import Admin
from app.services import audit

DEPLOYMENT_ERRORS = (TelegramAPIError, ValidationError) + DATABASE_ERRORS
HOST_ACTIONS = (
    "install",
    "update",
    "rollback",
    "backup",
    "restore",
    "export",
    "import",
    "domain",
    "restart",
    "configuration",
    "start",
    "stop",
)


def probe_web() -> bool:
    try:
        with urlopen("http://127.0.0.1:8000/readyz", timeout=4) as response:
            return bool(response.status == 200)
    except (OSError, URLError):
        return False


async def transaction[T](operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
    engine = create_engine(Settings(), pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            return await operation(session)
    finally:
        await engine.dispose()


async def owners_exist(session: AsyncSession) -> bool:
    return (await session.scalar(select(Admin.id).limit(1))) is not None


async def host_audit(action: str) -> None:
    async def record(session: AsyncSession) -> None:
        await audit.log(
            session, actor=audit.SYSTEM, action=f"deployment.{action}", entity="deployment"
        )

    await transaction(record)


async def telegram(previous: str | None, *, check_only: bool) -> None:
    settings = Settings()
    engine = create_engine(settings, pooled=False)
    try:
        runtime = build_bot(settings, create_session_factory(engine))
        desired = ""
        if settings.telegram_mode == "webhook":
            if settings.admin_origin is None or settings.telegram_webhook_secret is None:
                raise ConfigurationError(
                    "Webhook mode requires the HTTPS origin and webhook secret."
                )
            desired = f"{str(settings.admin_origin).rstrip('/')}/tg/webhook"
        async with runtime.bot.session:
            info = await runtime.bot.get_webhook_info(request_timeout=15)
            if check_only:
                if info.url != desired:
                    raise InvalidOperation("Telegram is not configured for this installation.")
                return
            if info.url not in ("", desired, previous):
                raise InvalidOperation("This bot already has a different Telegram webhook.")
            if desired and settings.telegram_webhook_secret is not None:
                await runtime.bot.set_webhook(
                    desired,
                    secret_token=settings.telegram_webhook_secret.get_secret_value(),
                    allowed_updates=runtime.dispatcher.resolve_used_update_types(),
                    request_timeout=15,
                )
            elif info.url:
                await runtime.bot.delete_webhook(request_timeout=15)
            verified = await runtime.bot.get_webhook_info(request_timeout=15)
            if verified.url != desired:
                raise InvalidOperation("Telegram did not confirm the requested webhook change.")
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("probe-web", "probe-worker", "probe-bot", "owners-exist", "validate"):
        commands.add_parser(name)
    webhook = commands.add_parser("telegram")
    webhook.add_argument("--previous")
    webhook.add_argument("--check", action="store_true")
    host = commands.add_parser("audit")
    host.add_argument("action", choices=HOST_ACTIONS)
    args = parser.parse_args()
    try:
        if args.command == "probe-web":
            return 0 if probe_web() else 1
        if args.command in {"probe-worker", "probe-bot"}:
            ready = ready_path()
            return 0 if ready is not None and ready.is_file() else 1
        if args.command == "owners-exist":
            print("yes" if asyncio.run(transaction(owners_exist)) else "no")
        elif args.command == "validate":
            Settings()
        elif args.command == "telegram":
            asyncio.run(telegram(args.previous, check_only=args.check))
        elif args.command == "audit":
            asyncio.run(host_audit(args.action))
    except AppError as error:
        parser.exit(1, f"{error}\n")
    except DEPLOYMENT_ERRORS as error:
        parser.exit(1, f"Deployment check failed ({type(error).__name__}).\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
