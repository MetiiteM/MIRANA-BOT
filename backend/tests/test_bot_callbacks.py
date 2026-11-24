from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.bot.callbacks import CallbackSigner, CallbackTarget
from app.core.config import Settings
from app.services.bot_content import Audience, MenuItem, MenuTree, Visibility


def test_signature_is_compact_and_bound_to_bot_chat_and_user() -> None:
    signer = CallbackSigner(
        Settings(app_encryption_key=SecretStr(Fernet.generate_key().decode("ascii")))
    )
    value = str(2**63 - 1)
    data = signer.sign("m", value, bot_id=1, chat_id=2, user_id=3)
    assert len(data.encode()) <= 64
    assert signer.resolve(data, bot_id=1, chat_id=2, user_id=3) == CallbackTarget("m", value)
    assert signer.resolve(data, bot_id=9, chat_id=2, user_id=3) is None
    assert signer.resolve(data, bot_id=1, chat_id=9, user_id=3) is None
    assert signer.resolve(data, bot_id=1, chat_id=2, user_id=9) is None
    assert signer.resolve(data + "a", bot_id=1, chat_id=2, user_id=3) is None


def test_menu_ancestor_visibility_cycles_and_safe_url_rules() -> None:
    root = MenuItem(1, None, "main", "submenu", None, {}, Visibility(), True)
    group = MenuItem(2, 1, "group", "submenu", None, {}, Visibility(flags=["demo"]), True)
    leaf = MenuItem(3, 2, "leaf", "url", None, {"url": "javascript:alert(1)"}, Visibility(), True)
    tree = MenuTree({1: root, 2: group, 3: leaf}, 1)
    blocked = Audience(0, frozenset())
    allowed = Audience(0, frozenset({"demo"}))
    assert tree.resolve(3, blocked) is None
    assert tree.resolve(3, allowed) is leaf
    assert leaf.url() is None
    leaf.payload["url"] = "https://links.example.invalid/help"
    assert leaf.url() is not None
    group.parent_id = 2
    assert tree.resolve(3, allowed) is None
