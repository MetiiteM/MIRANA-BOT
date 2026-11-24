from app.core.errors import PaymentError
from app.core.security import SecretBox
from app.payments.base import PaymentProvider
from app.payments.card_to_card import KEY, CardToCard


def provider_for(key: str, cipher: SecretBox) -> PaymentProvider:
    if key == KEY:
        return CardToCard(cipher)
    raise PaymentError("This payment provider is not registered.")
