import json
from base64 import b64decode, b64encode

from app.panels.xui.share_links import config_from_subscription, with_display_name


def test_vmess_name_does_not_change_connection_fields() -> None:
    fields = {"id": "fixture", "ps": "Original", "add": "example.invalid", "port": "443"}
    link = "vmess://" + b64encode(json.dumps(fields).encode()).decode()
    renamed = with_display_name(link, "ربات-نام")
    data = json.loads(b64decode(renamed.removeprefix("vmess://")))
    assert data == {**fields, "ps": "ربات-نام"}


def test_only_the_users_raw_or_encoded_config_is_delivered() -> None:
    client = "11111111-1111-4111-8111-111111111111"
    wrong = "vless://22222222-2222-4222-8222-222222222222@x.example.invalid:443#Other"
    right = f"vless://{client}@x.example.invalid:443#Matching"
    raw = f"{wrong}\r\n{right}\r\n".encode()
    assert config_from_subscription(raw, client) == right
    assert config_from_subscription(b64encode(raw), client) == right
    assert config_from_subscription(wrong.encode(), client) is None
    assert config_from_subscription(b"<html>invalid page</html>", client) is None
