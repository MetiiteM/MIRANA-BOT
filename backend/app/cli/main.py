import asyncio
from enum import StrEnum
from pathlib import Path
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
from app.core.errors import ConfigurationError
from app.core.logging import configure_logging
from app.core.telegram import check_telegram
from app.services.seed import seed as seed_defaults

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)
config_app = typer.Typer(no_args_is_help=True)
app.add_typer(config_app, name="config", help="Inspect and edit local environment settings.")


class SettingKey(StrEnum):
    DATABASE_URL = "DATABASE_URL"
    APP_ENCRYPTION_KEY = "APP_ENCRYPTION_KEY"
    TELEGRAM_BOT_TOKEN = "TELEGRAM_BOT_TOKEN"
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
        SettingKey.TELEGRAM_PROXY_URL,
    }
    value = typer.prompt(key.value, hide_input=secret, default="", show_default=False).strip()
    optional = key not in {
        SettingKey.TELEGRAM_API_BASE_URL,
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


if __name__ == "__main__":
    app()
