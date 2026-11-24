import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from urllib.parse import unquote, urlsplit

from app.core.config import TOKEN_PATTERN, Settings

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_URL_CREDENTIALS = re.compile(r"([a-z][a-z0-9+.-]*://)[^/\s@]+@", re.IGNORECASE)
_AUTH_HEADER = re.compile(r"\b(?:Bearer|Basic)\s+[^\s,;\"']+", re.IGNORECASE)
_SECRET_FIELD = re.compile(
    r"(\b[\w.-]*(?:password|passwd|token|secret|api[-_ ]?key|card[-_ ]?number|"
    r"authorization|cookie)\b[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;&}\]]+)",
    re.IGNORECASE,
)
_CARD_NUMBER = re.compile(r"(?<!\d)(?:\d[ -]?){15}\d(?!\d)")


def redact_text(message: str) -> str:
    message = TOKEN_PATTERN.sub("[REDACTED]", message)
    message = _URL_CREDENTIALS.sub(r"\1[REDACTED]@", message)
    message = _AUTH_HEADER.sub("[REDACTED]", message)
    message = _SECRET_FIELD.sub(r"\1[REDACTED]", message)
    return _CARD_NUMBER.sub("[REDACTED]", message)


class JsonFormatter(logging.Formatter):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        secrets: set[str] = set()
        for secret in (settings.database_url, settings.telegram_proxy_url):
            if secret is not None:
                value = secret.get_secret_value()
                secrets.add(value)
                password = urlsplit(value).password
                if password:
                    secrets.update((password, unquote(password)))
        for secret in (
            settings.telegram_bot_token,
            settings.app_encryption_key,
            settings.telegram_webhook_secret,
        ):
            if secret is not None:
                secrets.add(secret.get_secret_value())
        self.secrets = sorted(secrets, key=len, reverse=True)

    def redact(self, message: str) -> str:
        for secret in self.secrets:
            message = message.replace(secret, "[REDACTED]")
        return redact_text(message)

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": self.redact(record.name),
            "message": self.redact(record.getMessage()),
            "correlation_id": correlation_id.get(),
        }
        if record.exc_info and record.exc_info[0]:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(settings))
    logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
    for namespace in ("httpx", "httpcore", "sqlalchemy.engine"):
        logging.getLogger(namespace).setLevel(logging.WARNING)
    for namespace in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(namespace)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.CRITICAL)
