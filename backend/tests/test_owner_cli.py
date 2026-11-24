import pytest
from typer.testing import CliRunner

from app.cli import main


@pytest.mark.parametrize("command", [["create-owner"], ["payments", "setup"]])
def test_owner_reprompts_for_a_valid_password_before_totp_enrollment(
    command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "load_settings", lambda: object())
    short = "short"
    valid = "synthetic-owner-password"
    result = CliRunner().invoke(
        main.app,
        command,
        input=f"fixture-owner\n\n{short}\n{short}\n{valid}\n{valid}\n2\n",
    )
    assert result.exit_code == 0, result.output
    assert result.output.count("New owner password (12-128 characters)") == 2
    error_at = result.output.index("Owner password must be 12-128 characters.")
    assert error_at < result.output.index("Create this owner account?")
    assert "time-based account" not in result.output
    assert short not in result.output and valid not in result.output
