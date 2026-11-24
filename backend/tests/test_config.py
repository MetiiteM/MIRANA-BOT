from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from app.cli.main import app
from app.core.config import Settings


def test_defaults_and_environment_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = Settings()
    assert defaults.database_url is None
    assert defaults.telegram_proxy_url is None
    assert str(defaults.telegram_api_base_url) == "https://api.telegram.org/"

    Path(".env").write_text(
        "LOG_LEVEL=WARNING\nTELEGRAM_PROXY_URL=socks5://localhost:1080\n", encoding="utf-8"
    )
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    settings = Settings()
    assert settings.log_level == "DEBUG"
    assert settings.telegram_proxy_url is not None
    assert settings.telegram_proxy_url.get_secret_value() == "socks5://localhost:1080"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("DATABASE_URL", "postgresql://demo:synthetic-password@localhost/db"),
        ("DATABASE_URL", "postgresql+asyncpg://localhost"),
        ("DATABASE_URL", "postgresql+asyncpg://localhost:65536/db"),
        ("TELEGRAM_BOT_TOKEN", "synthetic-invalid-token"),
        ("TELEGRAM_PROXY_URL", "ftp://demo:synthetic-password@localhost:1080"),
        ("TELEGRAM_PROXY_URL", "socks5://localhost:65536"),
        ("TELEGRAM_API_BASE_URL", "https://demo:synthetic-password@localhost/bot"),
        ("TELEGRAM_API_BASE_URL", "https://localhost/?token=synthetic-invalid-token"),
        ("LOG_LEVEL", "TRACE"),
        ("API_PORT", "0"),
    ],
)
def test_rejects_invalid_setting_without_displaying_input(
    monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    monkeypatch.setenv(field, value)
    with pytest.raises(ValidationError) as info:
        Settings()
    assert info.value.errors(include_input=False)[0]["loc"] == (field.lower(),)
    assert "synthetic-password" not in str(info.value)
    assert "synthetic-invalid-token" not in str(info.value)


def test_cli_validates_and_hides_secret_value() -> None:
    Path(".env.example").touch()
    runner = CliRunner()
    synthetic_proxy = "https://demo:synthetic-password@localhost:8080"
    set_result = runner.invoke(
        app, ["config", "set", "TELEGRAM_PROXY_URL"], input=f"{synthetic_proxy}\n"
    )
    assert set_result.exit_code == 0, set_result.output
    assert "synthetic-password" not in set_result.output
    get_result = runner.invoke(app, ["config", "get", "TELEGRAM_PROXY_URL"])
    assert get_result.exit_code == 0
    assert get_result.output.strip() == "set"

    invalid = runner.invoke(app, ["config", "set", "TELEGRAM_PROXY_URL"], input="ftp://localhost\n")
    assert invalid.exit_code == 1
    assert "ftp://localhost" not in invalid.output
    settings = Settings()
    assert settings.telegram_proxy_url is not None
    assert settings.telegram_proxy_url.get_secret_value() == synthetic_proxy
