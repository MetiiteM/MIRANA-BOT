import base64
import hmac
import re
from dataclasses import dataclass
from typing import Literal

from app.core.config import Settings
from app.core.errors import ConfigurationError

type CallbackKind = Literal["m", "l", "j", "c", "p", "s", "a"]
_DATA = re.compile(
    r"(?:m\.[1-9][0-9]{0,18}|l\.(?:fa|en)|j\.0|[acps]\.[A-Za-z0-9_:-]{1,45})\.[A-Za-z0-9_-]{16}"
)


@dataclass(frozen=True, slots=True)
class CallbackTarget:
    kind: CallbackKind
    value: str


class CallbackSigner:
    def __init__(self, settings: Settings) -> None:
        if settings.app_encryption_key is None:
            raise ConfigurationError("Set APP_ENCRYPTION_KEY before starting the bot.")
        key = settings.app_encryption_key.get_secret_value().encode("ascii")
        self._key = hmac.digest(key, b"mirana:telegram:callback:v1", "sha256")

    def _signature(self, payload: str, bot_id: int, chat_id: int, user_id: int) -> str:
        data = f"{bot_id}:{chat_id}:{user_id}:{payload}".encode("ascii")
        return base64.urlsafe_b64encode(hmac.digest(self._key, data, "sha256")[:12]).decode("ascii")

    def sign(
        self, kind: CallbackKind, value: str, *, bot_id: int, chat_id: int, user_id: int
    ) -> str:
        payload = f"{kind}.{value}"
        return f"{payload}.{self._signature(payload, bot_id, chat_id, user_id)}"

    def resolve(
        self, data: str | None, *, bot_id: int, chat_id: int, user_id: int
    ) -> CallbackTarget | None:
        if data is None or len(data) > 64 or not _DATA.fullmatch(data):
            return None
        payload, _, signature = data.rpartition(".")
        if not hmac.compare_digest(signature, self._signature(payload, bot_id, chat_id, user_id)):
            return None
        kind, value = payload.split(".", 1)
        if kind == "m":
            return CallbackTarget("m", value)
        if kind == "l":
            return CallbackTarget("l", value)
        if kind == "c":
            return CallbackTarget("c", value)
        if kind == "p":
            return CallbackTarget("p", value)
        if kind == "s":
            return CallbackTarget("s", value)
        if kind == "a":
            return CallbackTarget("a", value)
        return CallbackTarget("j", value)
