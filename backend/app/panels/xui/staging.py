from datetime import UTC, datetime, timedelta
from secrets import randbelow, token_urlsafe

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.panels.base import CreateClient, PanelConfigurationError, PanelNotFound, PanelResponseError
from app.panels.xui.config import XuiCredentials, base_url
from app.panels.xui.driver import open_xui


class XuiStagingSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="XUI_STAGING_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    url: str | None = None
    username: SecretStr | None = None
    password: SecretStr | None = None
    totp_secret: SecretStr | None = None

    def target(self) -> tuple[str, XuiCredentials]:
        if not self.url or not self.username or not self.password:
            raise PanelConfigurationError("Separate staging URL and credentials are required.")
        return base_url(self.url), XuiCredentials(
            username=self.username,
            password=self.password,
            totp_secret=self.totp_secret,
            identity_key=SecretStr(token_urlsafe(32)),
        )


async def exercise_staging(url: str, credentials: XuiCredentials, inbound_id: str) -> None:
    expiry = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    request = CreateClient(randbelow(2**63 - 1) + 1, inbound_id, expiry, 1_048_576)
    async with open_xui(url, credentials) as driver:
        if not any(
            inbound.id == inbound_id and inbound.enabled and inbound.client_count
            for inbound in await driver.list_inbounds()
        ):
            raise PanelConfigurationError(
                "Select an enabled staging inbound with an existing test client."
            )
        ref = await driver.create_client(request)
        try:
            await driver.renew(ref, 1)
            await driver.add_traffic(ref, 1_048_576)
            await driver.reset_traffic(ref)
            state = await driver.get_client(ref)
            usage = (await driver.get_usage_bulk([ref])).get(ref)
            if (
                state.expires_at != expiry + timedelta(days=1)
                or state.traffic_bytes != 2_097_152
                or not state.enabled
                or usage is None
                or usage.used_bytes != 0
            ):
                raise PanelResponseError(
                    "The staging changes did not match the expected client state."
                )
        finally:
            await driver.delete_client(ref)
        try:
            await driver.get_client(ref)
        except PanelNotFound:
            return
    raise PanelResponseError("The staging client was still present after deletion.")
