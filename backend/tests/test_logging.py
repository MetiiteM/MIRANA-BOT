import json
import logging

import pytest

from app.core.config import Settings
from app.core.logging import JsonFormatter, correlation_id


def test_json_logging_removes_secrets_and_preserves_correlation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = "123450000:" + "X" * 32
    proxy = "http://test:synthetic%40proxy@localhost:3434"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    monkeypatch.setenv("TELEGRAM_PROXY_URL", proxy)
    formatter = JsonFormatter(Settings())
    record = logging.LogRecord(
        "test",
        logging.ERROR,
        "",
        0,
        "bot%s proxy=%s password=%s extra=%s Authorization: Bearer %s card=%s",
        (token, proxy, "labelled-fake", "synthetic@proxy", "fake-access", "1111 2222 3333 4444"),
        None,
    )
    context = correlation_id.set("test-request")
    try:
        line = formatter.format(record)
    finally:
        correlation_id.reset(context)

    entry = json.loads(line)
    for secret in (
        token,
        proxy,
        "labelled-fake",
        "synthetic@proxy",
        "fake-access",
        "1111 2222 3333 4444",
    ):
        assert secret not in line
    assert entry["timestamp"].endswith("+00:00")
    assert entry["level"] == "ERROR"
    assert entry["correlation_id"] == "test-request"
    assert "[REDACTED]" in entry["message"]


def test_json_exception_keeps_only_its_type() -> None:
    formatter = JsonFormatter(Settings())
    error = ValueError("unstructured private exception data")
    record = logging.LogRecord(
        "test", logging.ERROR, "", 0, "Request failed", (), (type(error), error, None)
    )
    data = json.loads(formatter.format(record))
    assert data["error_type"] == "ValueError"
    assert "private" not in json.dumps(data)
