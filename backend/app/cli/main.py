import asyncio
import re
from collections.abc import Awaitable, Callable
from enum import StrEnum
from pathlib import Path
from secrets import token_urlsafe
from typing import NoReturn

import pyotp
import typer
from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.util.exc import CommandError
from dotenv import set_key
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import control
from app.core.config import Settings
from app.core.db import DATABASE_ERRORS, create_engine, create_session_factory
from app.core.doctor import run_doctor
from app.core.errors import AppError, ConfigurationError, InvalidOperation
from app.core.logging import configure_logging
from app.core.security import SecretBox
from app.core.telegram import check_telegram
from app.models import BankCard
from app.panels.base import PanelError
from app.panels.xui.config import XuiCredentials, base_url
from app.panels.xui.staging import XuiStagingSettings, exercise_staging
from app.payments.verification.rules import RiskPolicy
from app.services import audit, bank_cards, catalog, defaults, orders, panels, payment_admins
from app.services.seed import seed as seed_defaults
from app.services.settings import SettingsStore

app = typer.Typer(add_completion=False, pretty_exceptions_enable=False)
config_app = typer.Typer(no_args_is_help=True)
app.add_typer(config_app, name="config", help="Inspect and edit local environment settings.")
panel_app = typer.Typer(no_args_is_help=True)
app.add_typer(panel_app, name="panel", help="Register and inspect VPN panels.")
dev_app = typer.Typer(no_args_is_help=True)
app.add_typer(dev_app, name="dev", help="Manage simulated orders for an isolated staging panel.")
payments_app = typer.Typer(no_args_is_help=True)
app.add_typer(payments_app, name="payments", help="Set up temporary Telegram payment reviewers.")
cards_app = typer.Typer(no_args_is_help=True)
app.add_typer(cards_app, name="cards", help="Manage bank cards for card-to-card checkout.")
control.register(app, panel_app, payments_app)


@app.callback(invoke_without_command=True)
def open_terminal(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        from app.cli.terminal_ui import TerminalPanel

        raise typer.Exit(TerminalPanel().run(inline=True, mouse=False) or 0)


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
        fail("Run miranabot migrate from the project root.")
    configure_logging(settings)
    migration_errors = (ConfigurationError, ValidationError, CommandError) + DATABASE_ERRORS
    try:
        command.upgrade(AlembicConfig("alembic.ini"), "head")
    except migration_errors as error:
        original = error.orig if isinstance(error, DBAPIError) else error
        state = getattr(original, "sqlstate", None)
        identifier = type(error).__name__
        if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state):
            identifier += f", PostgreSQL {state}"
        if state == "28P01":
            fail(f"Migration failed ({identifier}). PostgreSQL rejected the database password.")
        fail(f"Migration failed ({identifier}). Check PostgreSQL and DATABASE_URL.")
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
        fail(f"Seed failed ({type(error).__name__}). Check PostgreSQL and run miranabot migrate.")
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
        fail("Run miranabot config set from the project root.")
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
        fail("Invalid settings for this operation.")
    except DATABASE_ERRORS as error:
        fail(f"Database operation failed ({type(error).__name__}).")


def _payment_transaction[T](
    settings: Settings,
    operation: Callable[[AsyncSession, SecretBox], Awaitable[T]],
) -> T:
    async def run() -> T:
        cipher = SecretBox(settings)
        engine = create_engine(settings, pooled=False)
        try:
            async with create_session_factory(engine).begin() as session:
                return await operation(session, cipher)
        finally:
            await engine.dispose()

    return _run_panel(run(), settings)


def _credentials() -> tuple[str, SecretStr, SecretStr]:
    return (
        typer.prompt("Administrator username").strip(),
        SecretStr(typer.prompt("Administrator password", hide_input=True)),
        SecretStr(typer.prompt("Fresh authenticator code", hide_input=True).strip()),
    )


@app.command("create-owner")
def create_owner() -> None:
    """Create the first owner. Local development supports enrollment from the web panel."""
    settings = load_settings()
    _setup_owner(settings, enroll_totp=not settings.allows_local_owner_password)


@payments_app.command("setup")
def payments_setup() -> None:
    """Create the first owner with TOTP and an optional Telegram binding."""
    _setup_owner(load_settings(), enroll_totp=True)


def _setup_owner(settings: Settings, *, enroll_totp: bool) -> None:
    username = typer.prompt("Owner username").strip()
    telegram_id = (
        typer.prompt("Owner Telegram numeric ID (0 to skip)", type=int, default=0) or None
        if enroll_totp
        else None
    )
    try:
        payment_admins.validate_owner_identity(username, telegram_id)
    except InvalidOperation as error:
        fail(str(error))
    while True:
        password = SecretStr(
            typer.prompt(
                "New owner password (12-128 characters)", hide_input=True, confirmation_prompt=True
            )
        )
        try:
            payment_admins.validate_owner_password(password)
        except InvalidOperation as error:
            typer.echo(str(error), err=True)
        else:
            break
    if typer.prompt("Create this owner account? 1 yes / 2 no", default="2") != "1":
        return
    secret, code = None, None
    if enroll_totp:
        secret = SecretStr(pyotp.random_base32())
        typer.echo("Add this key to your authenticator as a time-based account (TOTP).")
        typer.echo(secret.get_secret_value())
        code = SecretStr(
            typer.prompt("6-digit code from your authenticator", hide_input=True).strip()
        )

    async def register(session: AsyncSession, cipher: SecretBox) -> int:
        return await payment_admins.bootstrap_owner(
            session,
            username=username,
            password=password,
            telegram_id=telegram_id,
            seed=secret,
            code=code,
            cipher=cipher,
        )

    admin_id = _payment_transaction(settings, register)
    typer.echo(f"Created administrator {admin_id}.")
    if not enroll_totp:
        typer.echo(
            "Sign in to the local web panel and manage two-step verification in Account Security."
        )
    if telegram_id:
        typer.echo("Open a private chat with the bot and send /start to receive receipt reviews.")


@payments_app.command("bind-reviewer")
def payments_bind_reviewer(
    admin_id: int = typer.Argument(min=1, max=2**63 - 1),
    telegram_id: int = typer.Argument(min=0, max=2**63 - 1),
) -> None:
    """Bind an existing administrator to a Telegram ID. Use 0 to revoke the binding."""
    settings = load_settings()
    if (
        typer.prompt(
            f"Update Telegram binding for administrator {admin_id}? 1 yes / 2 no", default="2"
        )
        != "1"
    ):
        return
    username, password, code = _credentials()

    async def bind(session: AsyncSession, cipher: SecretBox) -> None:
        proof = await payment_admins.authenticate(session, username, password, code, cipher)
        await payment_admins.bind_reviewer(session, proof, admin_id, telegram_id or None)

    _payment_transaction(settings, bind)
    typer.echo("Updated the administrator's Telegram binding.")


@payments_app.command("review-mode")
def payments_review_mode() -> None:
    """Choose how receipt submissions are reviewed."""
    settings = load_settings()
    choices: dict[str, defaults.ReceiptReviewMode] = {
        "1": "manual",
        "2": "assisted",
        "3": "auto_approve",
    }
    typer.echo("1) Manual  2) Assisted  3) Automatic when eligible  0) Back")
    mode = choices.get(typer.prompt("Review mode", default="0"))
    if (
        mode is None
        or typer.prompt(f"Set receipt review to {mode}? 1 yes / 2 no", default="2") != "1"
    ):
        return
    username, password, code = _credentials()

    async def change(session: AsyncSession, cipher: SecretBox) -> None:
        proof = await payment_admins.authenticate(session, username, password, code, cipher)
        actor = await payment_admins.authorize_step_up(session, proof, "settings.write")
        await SettingsStore().set(session, defaults.REVIEW_MODE, mode, actor=actor)

    _payment_transaction(settings, change)
    typer.echo(f"Receipt review mode is {mode}.")


@payments_app.command("risk-policy")
def payments_risk_policy(path: Path | None = None) -> None:
    """Read the receipt risk policy or apply a validated JSON policy file."""
    settings = load_settings()
    if path is None:

        async def read_policy(session: AsyncSession, cipher: SecretBox) -> RiskPolicy:
            return await SettingsStore().get(session, defaults.RECEIPT_RISK)

        typer.echo(_payment_transaction(settings, read_policy).model_dump_json(indent=2))
        return
    try:
        policy = RiskPolicy.model_validate_json(path.read_text(encoding="utf-8"), strict=True)
    except (OSError, ValidationError):
        fail("Choose a valid receipt policy JSON file.")
    typer.echo(policy.model_dump_json(indent=2))
    if typer.prompt("Apply this receipt policy? 1 yes / 2 no", default="2") != "1":
        return
    username, password, code = _credentials()

    async def write_policy(session: AsyncSession, cipher: SecretBox) -> None:
        proof = await payment_admins.authenticate(session, username, password, code, cipher)
        actor = await payment_admins.authorize_step_up(session, proof, "settings.write")
        await SettingsStore().set(session, defaults.RECEIPT_RISK, policy, actor=actor)

    _payment_transaction(settings, write_policy)
    typer.echo("Updated the receipt risk policy.")


@cards_app.command("add")
def cards_add(
    daily_limit: int | None = typer.Option(
        None, min=1, max=2**63 - 1, help="Daily assigned amount in rials."
    ),
    priority: int = typer.Option(0, min=-(2**31), max=2**31 - 1),
) -> None:
    """Add an encrypted destination card and enable it for checkout."""
    settings = load_settings()
    label = typer.prompt("Card label").strip()
    bank = typer.prompt("Bank").strip()
    holder = typer.prompt("Card holder").strip()
    number = SecretStr(typer.prompt("Card number", hide_input=True))
    if typer.prompt("Add and enable this payment card? 1 yes / 2 no", default="2") != "1":
        return
    username, password, code = _credentials()

    async def add_card(session: AsyncSession, cipher: SecretBox) -> int:
        proof = await payment_admins.authenticate(session, username, password, code, cipher)
        return await bank_cards.add(
            session,
            proof=proof,
            cipher=cipher,
            label=label,
            bank=bank,
            holder=holder,
            number=number,
            daily_limit=daily_limit,
            priority=priority,
        )

    card_id = _payment_transaction(settings, add_card)
    typer.echo(f"Added payment card {card_id}.")


@cards_app.command("list")
def cards_list() -> None:
    """List payment card IDs, masked numbers, limits and active status."""
    settings = load_settings()

    async def cards(session: AsyncSession, cipher: SecretBox) -> list[str]:
        lines = []
        for card in await session.scalars(
            select(BankCard).order_by(BankCard.priority.desc(), BankCard.id)
        ):
            mask = cipher.decrypt(card.number_enc).get_secret_value()[-4:]
            state = "active" if card.active else "inactive"
            limit = f"{card.daily_limit:,} rial" if card.daily_limit is not None else "unlimited"
            lines.append(f"{card.id}) {card.label[:28]} · ••••{mask} · {state} · limit {limit}")
        return lines

    for line in _payment_transaction(settings, cards):
        typer.echo(line)


@cards_app.command("set-active")
def change_card_status(card_id: int = typer.Argument(min=1, max=2**63 - 1)) -> None:
    """Enable or disable a card for future payment reservations."""
    settings = load_settings()
    choice = typer.prompt(f"Card {card_id} status 1 enable / 2 disable / 0 back", default="0")
    if choice not in {"1", "2"}:
        return
    if typer.prompt("Apply this card status? 1 yes / 2 no", default="2") != "1":
        return
    username, password, code = _credentials()

    async def change(session: AsyncSession, cipher: SecretBox) -> None:
        proof = await payment_admins.authenticate(session, username, password, code, cipher)
        await bank_cards.set_active(session, proof=proof, card_id=card_id, enabled=choice == "1")

    _payment_transaction(settings, change)
    typer.echo("Updated the payment card status.")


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
