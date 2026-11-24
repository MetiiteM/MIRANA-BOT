import pytest
from typer.testing import CliRunner

from app.cli import main
from app.core.config import Settings


@pytest.mark.parametrize(
    ("command", "skip_telegram"),
    [(["create-owner"], ""), (["payments", "setup"], "\n")],
)
def test_owner_reprompts_for_a_valid_password_before_totp_enrollment(
    command: list[str], skip_telegram: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Settings(app_environment="development")
    monkeypatch.setattr(main, "load_settings", lambda: config)
    short = "short"
    valid = "synthetic-owner-password"
    result = CliRunner().invoke(
        main.app,
        command,
        input=f"fixture-owner\n{skip_telegram}{short}\n{short}\n{valid}\n{valid}\n2\n",
    )
    assert result.exit_code == 0, result.output
    assert result.output.count("New owner password (12-128 characters)") == 2
    error_at = result.output.index("Owner password must be 12-128 characters.")
    assert error_at < result.output.index("Create this owner account?")
    assert "time-based account" not in result.output
    assert short not in result.output and valid not in result.output


def test_local_owner_creation_requires_only_username_and_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = Settings(app_environment="development")
    monkeypatch.setattr(main, "load_settings", lambda: config)
    monkeypatch.setattr(main, "_payment_transaction", lambda *_: 1)
    password = "synthetic-owner-password"
    result = CliRunner().invoke(
        main.app, ["create-owner"], input=f"fixture-owner\n{password}\n{password}\n1\n"
    )
    assert result.exit_code == 0, result.output
    assert "Created administrator 1." in result.output
    assert "Telegram numeric ID" not in result.output
    assert "6-digit code" not in result.output
    assert password not in result.output
