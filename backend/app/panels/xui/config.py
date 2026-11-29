import base64
import binascii
import json
import re
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

from app.panels.base import PanelConfigurationError

MANAGED_PROTOCOLS = frozenset({"vless", "vmess"})


class XuiCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    username: SecretStr | None = None
    password: SecretStr | None = None
    totp_secret: SecretStr | None = None
    session_cookie: SecretStr | None = None
    identity_key: SecretStr
    subscription_base_url: str | None = None
    proxy_url: SecretStr | None = None
    ca_file: Path | None = None

    @field_validator("identity_key")
    @classmethod
    def valid_identity_key(cls, key: SecretStr) -> SecretStr:
        if len(key.get_secret_value()) < 32:
            raise ValueError("Identity key must have at least 32 characters")
        return key

    @field_validator("subscription_base_url")
    @classmethod
    def valid_subscription_url(cls, value: str | None) -> str | None:
        if value is not None:
            return base_url(value, secure_only=False)
        return None

    @field_validator("proxy_url")
    @classmethod
    def valid_proxy(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            url = urlsplit(value.get_secret_value())
            if url.scheme not in {"http", "https", "socks5", "socks5h"} or not url.hostname:
                raise ValueError("Use a valid HTTP(S) or SOCKS5 proxy URL")
            if url.path not in {"", "/"} or url.query or url.fragment or url.port == 0:
                raise ValueError("Use a proxy URL without path, query or fragment")
        return value

    @field_validator("totp_secret")
    @classmethod
    def valid_totp_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        seed = value.get_secret_value().replace(" ", "").upper()
        try:
            if len(base64.b32decode(seed + "=" * (-len(seed) % 8))) < 10:
                raise ValueError
        except (ValueError, binascii.Error):
            raise ValueError("Use a valid Base32 TOTP key") from None
        return SecretStr(seed)

    @field_validator("session_cookie")
    @classmethod
    def valid_session_cookie(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not re.fullmatch(
            r"[\x21\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]{1,8192}",
            value.get_secret_value(),
        ):
            raise ValueError("Use a valid session cookie value")
        return value

    @model_validator(mode="after")
    def valid_auth(self) -> "XuiCredentials":
        if self.session_cookie is not None:
            if (
                self.username is not None
                or self.password is not None
                or self.totp_secret is not None
            ):
                raise ValueError("Use one panel authentication method")
        elif not self.username or not self.password:
            raise ValueError("Provide panel credentials or a session cookie")
        return self

    @property
    def auth_mode(self) -> str:
        return "session_cookie" if self.session_cookie is not None else "cookie_login"

    def plaintext_for_encryption(self) -> SecretStr:
        data = self.model_dump(mode="json")
        for key in (
            "username",
            "password",
            "totp_secret",
            "session_cookie",
            "identity_key",
            "proxy_url",
        ):
            value = getattr(self, key)
            if isinstance(value, SecretStr):
                data[key] = value.get_secret_value()
        return SecretStr(json.dumps(data))


def base_url(value: str, *, secure_only: bool = True) -> str:
    try:
        if "\\" in value or "?" in value or "#" in value or any(ord(char) <= 32 for char in value):
            raise ValueError
        parsed = urlsplit(value)
        host = parsed.hostname
        if not host or parsed.port == 0 or parsed.scheme not in {"https", "http"}:
            raise ValueError
        if parsed.username is not None or parsed.password is not None:
            raise ValueError
        if not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", parsed.path):
            raise ValueError
        if {".", ".."}.intersection(parsed.path.split("/")):
            raise ValueError
        if secure_only and parsed.scheme == "http" and not ip_address(host).is_loopback:
            raise ValueError
    except ValueError:
        raise PanelConfigurationError(
            "Use a valid panel URL with HTTPS or a loopback HTTP tunnel."
        ) from None
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def parse_credentials(value: SecretStr) -> XuiCredentials:
    try:
        return XuiCredentials.model_validate_json(value.get_secret_value())
    except ValidationError:
        raise PanelConfigurationError(
            "Invalid 3x-ui authentication or connection settings."
        ) from None
