import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import Settings
from app.core.config_name import full_name, panel_label, random_tag
from app.core.errors import ConfigurationError, InvalidOperation, SecretDecryptionError
from app.core.money import format_money, parse_toman, require_amount
from app.core.security import SecretBox
from app.services.audit import sanitize


def test_encryption_roundtrip_and_wrong_key() -> None:
    with pytest.raises(ConfigurationError):
        SecretBox(Settings())
    key = SecretStr(Fernet.generate_key().decode("ascii"))
    box = SecretBox(Settings(app_encryption_key=key))
    plain = SecretStr("sample text")
    ciphertext = box.encrypt(plain)
    assert ciphertext != box.encrypt(plain)
    assert "sample text" not in ciphertext
    assert box.decrypt(ciphertext) == plain

    other = SecretBox(Settings(app_encryption_key=SecretStr(Fernet.generate_key().decode("ascii"))))
    with pytest.raises(SecretDecryptionError):
        other.decrypt(ciphertext)


def test_exact_rial_and_toman_formatting() -> None:
    assert format_money(123456, "rial", label="IRR") == "123,456 IRR"
    assert format_money(-123456, "toman") == "-12,345.6"
    assert format_money(10, "toman") == "1"
    assert parse_toman("۵۰٬۰۰۰٫۱") == 500_001
    assert parse_toman("٠.١") == 1
    for invalid in ("", "5,e3", "1.01", "-1", "922337203685477580.8"):
        with pytest.raises(InvalidOperation):
            parse_toman(invalid)
    with pytest.raises(InvalidOperation):
        require_amount(True)
    with pytest.raises(InvalidOperation):
        require_amount(2**63)


def test_audit_redaction_applies_recursively() -> None:
    value = {
        "name": "Sample",
        "credentials_enc": "opaque text",
        "children": [{"card_number": "synthetic"}],
    }
    assert sanitize(value) == {
        "name": "Sample",
        "credentials_enc": "[REDACTED]",
        "children": [{"card_number": "[REDACTED]"}],
    }


def test_config_name_formatting_random_tags_and_panel_labels() -> None:
    assert full_name("Femify -", "ali", "") == "Femify - ali"
    assert full_name("Femify -", "ali", "VIP", random_value="4821") == "Femify - ali-VIP-4821"
    assert (
        full_name("Femify -", "ali", "", random_value="991", random_position="prefix")
        == "991-Femify - ali"
    )
    assert full_name("Femify", "خانه ۲", "VIP") == "Femify-خانه ۲-VIP"
    assert panel_label("Femify - ali", "a" * 24) == f"Femify-ali-{'a' * 24}"

    assert random_tag("off", 4) == ""
    digits = random_tag("digits", 6)
    assert len(digits) == 6 and digits.isdigit()
    alpha = random_tag("alpha", 5)
    assert len(alpha) == 5 and alpha.isalnum() and alpha.islower()
