import hmac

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
        self._receipt_key = hmac.digest(
            key.get_secret_value().encode("ascii"),
            b"mirana:receipt-tracking:v1",
            "sha256",
        )

    def encrypt(self, secret: SecretStr) -> str:
        return self.seal(secret.get_secret_value().encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> SecretStr:
        try:
            plaintext = self.unseal(ciphertext.encode("ascii")).decode("utf-8")
        except ValueError:
            raise SecretDecryptionError("Unable to decrypt the stored secret.") from None
        return SecretStr(plaintext)

    def seal(self, data: bytes) -> bytes:
        return self._cipher.encrypt(data)

    def unseal(self, data: bytes) -> bytes:
        try:
            return self._cipher.decrypt(data)
        except InvalidToken:
            raise SecretDecryptionError("Unable to decrypt the stored secret.") from None

    def receipt_tracking_digest(self, tracking: str) -> str:
        return hmac.digest(self._receipt_key, tracking.encode("ascii"), "sha256").hex()
