import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, HttpUrl, IPvAnyNetwork, PrivateAttr, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.storefront import StorefrontScope

TOKEN_PATTERN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_-]{25,}")
LinkDelivery = Literal["subscription", "config"]


class Settings(BaseSettings):
    _storefront: StorefrontScope | None = PrivateAttr(default=None)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr | None = None
    app_environment: Literal["development", "production"] = "development"
    enable_dev_payments: bool = False
    app_encryption_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_mode: Literal["polling", "webhook"] = "polling"
    telegram_polling_in_web: bool = False
    telegram_webhook_secret: SecretStr | None = None
    telegram_proxy_url: SecretStr | None = None
    telegram_api_base_url: HttpUrl = HttpUrl("https://api.telegram.org")
    api_port: int = Field(default=8000, ge=1, le=65535)
    web_dist_dir: Path | None = None
    backup_dir: Path | None = None
    backup_secondary_dir: Path | None = None
    admin_origin: HttpUrl | None = None
    admin_ip_allowlist: list[IPvAnyNetwork] = Field(default_factory=list)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    postgres_bin_dir: Path | None = None
    tesseract_path: Path | None = None

    @property
    def storefront(self) -> StorefrontScope | None:
        return self._storefront

    def for_storefront(
        self, scope: StorefrontScope, token: SecretStr, webhook_secret: SecretStr
    ) -> "Settings":
        scoped = self.model_copy(
            update={"telegram_bot_token": token, "telegram_webhook_secret": webhook_secret}
        )
        scoped._storefront = scope
        return scoped

    @property
    def allows_local_owner_password(self) -> bool:
        return self.app_environment == "development" and (
            self.admin_origin is None or self.admin_origin.host == "localhost"
        )

    @field_validator("admin_origin")
    @classmethod
    def validate_admin_origin(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is None:
            return None
        if (
            url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or url.path not in {"", "/"}
            or url.scheme != "https"
            and url.host != "localhost"
            or (url.scheme == "https" and not url.host)
        ):
            raise ValueError("Use a single HTTPS admin origin, or HTTP localhost for development.")
        return url

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None

        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("Use a postgresql+asyncpg database URL") from None
        if url.drivername != "postgresql+asyncpg" or not url.database:
            raise ValueError("Use a postgresql+asyncpg URL with a database name")
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError("Use a database port from 1 to 65535")
        return value

    @field_validator("telegram_bot_token")
    @classmethod
    def validate_token(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not TOKEN_PATTERN.fullmatch(value.get_secret_value()):
            raise ValueError("Use a Telegram Bot API token")
        return value

    @field_validator("telegram_webhook_secret")
    @classmethod
    def validate_webhook_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not re.fullmatch(
            r"[A-Za-z0-9_-]{1,256}", value.get_secret_value()
        ):
            raise ValueError("Use a Telegram-compatible webhook secret")
        return value

    @field_validator("app_encryption_key")
    @classmethod
    def validate_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            try:
                Fernet(value.get_secret_value())
            except ValueError:
                raise ValueError("Use a valid Fernet key for APP_ENCRYPTION_KEY") from None
        return value

    @field_validator("telegram_proxy_url")
    @classmethod
    def validate_proxy(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None

        try:
            url = urlsplit(value.get_secret_value())
            valid = (
                url.scheme in {"http", "https", "socks5", "socks5h"}
                and url.hostname is not None
                and (url.port is None or 1 <= url.port <= 65535)
                and url.path in {"", "/"}
                and not url.query
                and not url.fragment
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Use an HTTP(S) or SOCKS5 proxy URL")
        return value

    @field_validator("telegram_api_base_url")
    @classmethod
    def validate_telegram_base_url(cls, url: HttpUrl) -> HttpUrl:
        if url.username is not None or url.password is not None or url.query or url.fragment:
            raise ValueError("Use an API base URL without credentials, a query, or a fragment")
        return url
