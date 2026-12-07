from base64 import b64encode

from app.panels.xui.share_links import config_from_subscription


def test_only_the_users_raw_or_encoded_config_is_delivered() -> None:
    client = "11111111-1111-4111-8111-111111111111"
    wrong = "vless://22222222-2222-4222-8222-222222222222@x.example.invalid:443#Other"
    right = f"vless://{client}@x.example.invalid:443#Matching"
    raw = f"{wrong}\r\n{right}\r\n".encode()
    assert config_from_subscription(raw, client) == right
    assert config_from_subscription(b64encode(raw), client) == right
    assert config_from_subscription(wrong.encode(), client) is None
    assert config_from_subscription(b"<html>invalid page</html>", client) is None
