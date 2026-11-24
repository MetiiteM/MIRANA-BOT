from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import ConfigurationError, SecretDecryptionError


class SecretBox:
    """Authenticated application-level encryption for DB fields."""

    def __init__(self, settings: Settings) -> None:
        key = settings.app_encryption_key
        if key is None:
            raise ConfigurationError("Set APP_ENCRYPTION_KEY before storing secrets.")
        self._cipher = Fernet(key.get_secret_value())

    def encrypt(self, secret: SecretStr) -> str:
        return self._cipher.encrypt(secret.get_secret_value().encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> SecretStr:
        try:
            plaintext = self._cipher.decrypt(ciphertext).decode("utf-8")
        except (InvalidToken, ValueError):
            raise SecretDecryptionError("Unable to decrypt the stored secret.") from None
        return SecretStr(plaintext)
