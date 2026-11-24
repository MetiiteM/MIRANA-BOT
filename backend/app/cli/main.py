import asyncio
from collections.abc import Awaitable
from enum import StrEnum
from pathlib import Path
from secrets import token_urlsafe
from typing import NoReturn

import typer
from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.util.exc import CommandError
from dotenv import set_key
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.db import DATABASE_ERRORS, create_engine, create_session_factory
from app.core.doctor import run_doctor
from app.core.errors import AppError, ConfigurationError
from app.core.logging import configure_logging
from app.core.security import SecretBox
from app.core.telegram import check_telegram
from app.panels.base import PanelError
from app.panels.xui.config import XuiCredentials, base_url
from app.panels.xui.staging import XuiStagingSettings, exercise_staging
from app.services import audit, catalog, orders, panels
from app.services.seed import seed as seed_defaults

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)
config_app = typer.Typer(no_args_is_help=True)
app.add_typer(config_app, name="config", help="Inspect and edit local environment settings.")
panel_app = typer.Typer(no_args_is_help=True)
app.add_typer(panel_app, name="panel", help="Register and inspect VPN panels.")
dev_app = typer.Typer(no_args_is_help=True)
app.add_typer(dev_app, name="dev", help="Manage simulated orders for an isolated staging panel.")


class SettingKey(StrEnum):
    APP_ENVIRONMENT = "APP_ENVIRONMENT"
    ENABLE_DEV_PAYMENTS = "ENABLE_DEV_PAYMENTS"
    DATABASE_URL = "DATABASE_URL"
    APP_ENCRYPTION_KEY = "APP_ENCRYPTION_KEY"
    TELEGRAM_BOT_TOKEN = "TELEGRAM_BOT_TOKEN"
    TELEGRAM_MODE = "TELEGRAM_MODE"
    TELEGRAM_WEBHOOK_SECRET = "TELEGRAM_WEBHOOK_SECRET"
    TELEGRAM_PROXY_URL = "TELEGRAM_PROXY_URL"
    TELEGRAM_API_BASE_URL = "TELEGRAM_API_BASE_URL"
    API_PORT = "API_PORT"
    LOG_LEVEL = "LOG_LEVEL"
    POSTGRES_BIN_DIR = "POSTGRES_BIN_DIR"
    TESSERACT_PATH = "TESSERACT_PATH"


def fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        fields = ", ".join(
            str(item["loc"][0]).upper() for item in error.errors(include_input=False)
        )
        fail(f"Invalid configuration. Check {fields}.")


@app.command()
def doctor() -> None:
    """Check local binaries, database configuration and Telegram connectivity."""
    raise typer.Exit(run_doctor())


@app.command()
def migrate() -> None:
    """Upgrade the configured development database to the latest revision."""
    settings = load_settings()
    if not Path("alembic.ini").is_file():
        fail("Run botctl migrate from the project root.")
    configure_logging(settings)
    migration_errors = (ConfigurationError, ValidationError, CommandError) + DATABASE_ERRORS
    try:
        command.upgrade(AlembicConfig("alembic.ini"), "head")
    except migration_errors as error:
        fail(f"Migration failed ({type(error).__name__}). Check PostgreSQL and DATABASE_URL.")
    typer.echo("Database is at the latest migration revision.")


async def _seed(settings: Settings) -> bool:
    engine = create_engine(settings, pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            return await seed_defaults(session)
    finally:
        await engine.dispose()


@app.command()
def seed() -> None:
    """Install missing defaults in the migrated database."""
    settings = load_settings()
    configure_logging(settings)
    seed_errors = (ConfigurationError,) + DATABASE_ERRORS
    try:
        changed = asyncio.run(_seed(settings))
    except seed_errors as error:
        fail(f"Seed failed ({type(error).__name__}). Check PostgreSQL and run botctl migrate.")
    typer.echo("Installed missing defaults." if changed else "Defaults already present.")


@config_app.command("get")
def get_config(key: SettingKey) -> None:
    """Read one setting. Secret settings only show whether they are set."""
    value = getattr(load_settings(), key.value.lower())
    if isinstance(value, SecretStr):
        typer.echo("set")
    elif value is None:
        typer.echo("unset")
    else:
        typer.echo(str(value))


@config_app.command("set")
def set_config(key: SettingKey) -> None:
    """Validate a prompted value and write it to the local .env file."""
    if not Path(".env.example").is_file():
        fail("Run botctl config set from the project root.")
    field = key.value.lower()
    secret = key in {
        SettingKey.DATABASE_URL,
        SettingKey.APP_ENCRYPTION_KEY,
        SettingKey.TELEGRAM_BOT_TOKEN,
        SettingKey.TELEGRAM_WEBHOOK_SECRET,
        SettingKey.TELEGRAM_PROXY_URL,
    }
    value = typer.prompt(key.value, hide_input=secret, default="", show_default=False).strip()
    optional = key not in {
        SettingKey.APP_ENVIRONMENT,
        SettingKey.ENABLE_DEV_PAYMENTS,
        SettingKey.TELEGRAM_API_BASE_URL,
        SettingKey.TELEGRAM_MODE,
        SettingKey.API_PORT,
        SettingKey.LOG_LEVEL,
    }
    try:
        Settings.model_validate({field: None if optional and not value else value})
    except ValidationError:
        fail(f"Invalid configuration. Check {key.value} and the existing environment.")
    path = Path(".env")
    try:
        path.touch(mode=0o600, exist_ok=True)
        set_key(path, key.value, value, encoding="utf-8")
    except OSError:
        fail("Unable to write the local .env file.")
    typer.echo(f"Saved {key.value} in .env.")


@app.command("telegram-test")
def telegram_test() -> None:
    """Check Telegram directly or via the explicitly configured proxy."""
    settings = load_settings()
    configure_logging(settings)
    result = asyncio.run(check_telegram(settings))
    if not result.ok:
        fail(result.detail)
    typer.echo(result.detail)


def _run_panel[T](operation: Awaitable[T], settings: Settings) -> T:
    async def run() -> T:
        return await operation

    configure_logging(settings)
    try:
        return asyncio.run(run())
    except AppError as error:
        fail(str(error))
    except ValidationError:
        fail("Invalid panel settings.")
    except DATABASE_ERRORS as error:
        fail(f"Panel command failed ({type(error).__name__}).")


async def _register_panel(
    settings: Settings,
    name: str,
    url: str,
    credentials: XuiCredentials,
    *,
    staging: bool,
) -> int:
    cipher = SecretBox(settings)
    engine = create_engine(settings, pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            return await panels.register_xui(
                session,
                name=name,
                url=url,
                credentials=credentials,
                cipher=cipher,
                actor=audit.SYSTEM,
                is_staging=staging,
            )
    finally:
        await engine.dispose()


@panel_app.command("add")
def panel_add(
    name: str,
    ca_file: Path | None = None,
    proxy: bool = False,
    session_cookie: bool = False,
    staging: bool = typer.Option(False, help="Mark a dedicated, isolated test panel as staging."),
) -> None:
    """Store a 3x-ui panel and encrypt its credentials in the local database."""
    settings = load_settings()
    url = typer.prompt("Panel base URL", hide_input=True).strip()
    username = password = cookie = None
    totp = ""
    if session_cookie:
        cookie = SecretStr(typer.prompt("Existing panel cookie value", hide_input=True).strip())
    else:
        username = SecretStr(typer.prompt("Panel username", hide_input=True).strip())
        password = SecretStr(typer.prompt("Panel password", hide_input=True))
        totp = typer.prompt(
            "Optional TOTP key", hide_input=True, default="", show_default=False
        ).strip()
    sub = typer.prompt(
        "Optional subscription base URL", hide_input=True, default="", show_default=False
    ).strip()
    proxy_url = SecretStr(typer.prompt("Outbound proxy URL", hide_input=True)) if proxy else None
    try:
        url = base_url(url)
        credentials = XuiCredentials(
            username=username,
            password=password,
            session_cookie=cookie,
            totp_secret=SecretStr(totp) if totp else None,
            subscription_base_url=sub or None,
            proxy_url=proxy_url,
            ca_file=ca_file,
            identity_key=SecretStr(token_urlsafe(32)),
        )
    except (PanelError, ValidationError):
        fail("Invalid panel URL or credentials configuration.")
    prompt = "Store this isolated staging panel?" if staging else "Store this panel in PostgreSQL?"
    if typer.prompt(f"{prompt} 1 yes / 2 no", default="2") != "1":
        return
    panel_id = _run_panel(
        _register_panel(settings, name, url, credentials, staging=staging), settings
    )
    typer.echo(f"Registered panel {panel_id}.")


async def _demo_catalog(settings: Settings, panel: str, inbound: str) -> tuple[int, int]:
    orders.dev_payments_allowed(settings)
    engine = create_engine(settings, pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            instance = await panels.get_panel(session, panel)
            return await catalog.add_demo_catalog(session, instance, inbound)
    finally:
        await engine.dispose()


@dev_app.command("seed-catalog")
def dev_seed_catalog(panel: str, inbound: str) -> None:
    """Create a demo plan and location mapped to the given staging inbound."""
    settings = load_settings()
    plan_id, location_id = _run_panel(_demo_catalog(settings, panel, inbound), settings)
    typer.echo(f"Demo plan {plan_id}, location {location_id}.")


async def _mark_paid(settings: Settings, order_id: int) -> str:
    orders.dev_payments_allowed(settings)
    engine = create_engine(settings, pooled=False)
    try:
        async with create_session_factory(engine).begin() as session:
            return await orders.mark_dev_paid(session, order_id, settings)
    finally:
        await engine.dispose()


@dev_app.command("mark-paid")
def dev_mark_paid(order_id: int = typer.Argument(min=1, max=2**63 - 1)) -> None:
    """Simulate paying an order for an isolated staging panel."""
    settings = load_settings()
    status = _run_panel(_mark_paid(settings, order_id), settings)
    typer.echo(f"Order {order_id} is {status}.")


async def _inspect_panel(settings: Settings, name: str, *, list_inbounds: bool) -> list[str]:
    cipher = SecretBox(settings)
    engine = create_engine(settings, pooled=False)
    try:
        async with create_session_factory(engine)() as session:
            panel = await panels.get_panel(session, name)
    finally:
        await engine.dispose()
    async with panels.driver_for(panel, cipher) as driver:
        if list_inbounds:
            return [
                f"{item.id} {item.protocol} {'enabled' if item.enabled else 'disabled'}"
                for item in await driver.list_inbounds()
            ]
        health = await driver.health()
        return [f"Xray state {health.state}. Core version {health.core_version or 'unknown'}."]


@panel_app.command("health")
def panel_health(name: str) -> None:
    """Read a configured panel's current Xray state."""
    settings = load_settings()
    for line in _run_panel(_inspect_panel(settings, name, list_inbounds=False), settings):
        typer.echo(line)


@panel_app.command("inbounds")
def panel_inbounds(name: str) -> None:
    """List a configured panel's inbound IDs and protocols."""
    settings = load_settings()
    lines = _run_panel(_inspect_panel(settings, name, list_inbounds=True), settings)
    typer.echo("\n".join(lines) or "No inbounds returned.")


@panel_app.command("test-create")
def panel_test_create(inbound_id: str) -> None:
    """Exercise the client lifecycle on a separately configured staging panel."""
    settings = load_settings()
    try:
        url, credentials = XuiStagingSettings().target()
    except (PanelError, ValidationError):
        fail(
            "Set XUI_STAGING_URL, XUI_STAGING_USERNAME and XUI_STAGING_PASSWORD "
            "for a separate staging panel."
        )
    if (
        typer.prompt(
            "Create and remove one client on the isolated staging panel? 1 yes / 2 no", default="2"
        )
        != "1"
    ):
        return
    _run_panel(exercise_staging(url, credentials, inbound_id), settings)
    typer.echo("Staging lifecycle passed and the test client was removed.")


if __name__ == "__main__":
    app()
