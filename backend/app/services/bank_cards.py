import unicodedata

from pydantic import JsonValue, SecretStr
from sqlalchemy import column, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import PaymentError
from app.core.money import require_amount
from app.core.security import SecretBox
from app.models import BankCard
from app.services import audit, payment_admins, storefronts


def normalize_number(value: SecretStr) -> SecretStr:
    try:
        digits = [
            unicodedata.decimal(char) for char in value.get_secret_value() if char not in " -"
        ]
    except ValueError:
        raise PaymentError("Enter a valid 16-digit card number.") from None
    checksum = sum(digit if i % 2 else sum(divmod(digit * 2, 10)) for i, digit in enumerate(digits))
    if len(digits) != 16 or not any(digits) or checksum % 10:
        raise PaymentError("Enter a valid 16-digit card number.")
    return SecretStr("".join(map(str, digits)))


async def add(
    session: AsyncSession,
    *,
    proof: payment_admins.StepUp,
    cipher: SecretBox,
    label: str,
    bank: str,
    holder: str,
    number: SecretStr,
    daily_limit: int | None,
    priority: int = 0,
) -> int:
    actor = await payment_admins.authorize_step_up(session, proof, payment_admins.CARDS)
    label, bank, holder = label.strip(), bank.strip(), holder.strip()
    if any(not item or len(item) > 128 or not item.isprintable() for item in (label, bank, holder)):
        raise PaymentError("Card label, bank and holder are required.")
    if daily_limit is not None:
        require_amount(daily_limit)
        if not daily_limit:
            raise PaymentError("The daily limit must be positive.")
    if not -(2**31) <= priority < 2**31:
        raise PaymentError("The card priority is out of range.")
    normalized = normalize_number(number)
    await lock_key(session, "payment-card-owner", "registration")
    await lock_key(session, "payments", "allocation")
    await _require_unregistered(session, cipher, normalized)
    card = BankCard(
        label=label,
        bank=bank,
        holder=holder,
        number_enc=cipher.encrypt(normalized),
        daily_limit=daily_limit,
        priority=priority,
    )
    session.add(card)
    await session.flush()
    await audit.log(
        session,
        actor=actor,
        action="card.add",
        entity="bank_card",
        entity_id=card.id,
        after={"daily_limit": daily_limit, "priority": priority},
    )
    return card.id


async def _require_unregistered(
    session: AsyncSession, cipher: SecretBox, number: SecretStr
) -> None:
    for encrypted in await session.scalars(select(BankCard.number_enc)):
        if cipher.decrypt(encrypted).get_secret_value() == number.get_secret_value():
            raise PaymentError("This payment card is already registered.")
    for schema in await storefronts.other_schemas(session):
        cards = table("bank_cards", column("number_enc"), schema=schema)
        for encrypted in await session.scalars(select(cards.c.number_enc)):
            if cipher.decrypt(encrypted).get_secret_value() == number.get_secret_value():
                raise PaymentError("This payment card is already registered in the installation.")


async def set_active(
    session: AsyncSession, *, proof: payment_admins.StepUp, card_id: int, enabled: bool
) -> None:
    actor = await payment_admins.authorize_step_up(session, proof, payment_admins.CARDS)
    await lock_key(session, "payments", "allocation")
    card = await session.get(BankCard, card_id, with_for_update=True)
    if card is None:
        raise PaymentError("The payment card was not found.")
    if card.active != enabled:
        await audit.log(
            session,
            actor=actor,
            action="card.active",
            entity="bank_card",
            entity_id=card.id,
            before={"active": card.active},
            after={"active": enabled},
        )
        card.active = enabled


async def configure_card(
    session: AsyncSession,
    *,
    proof: payment_admins.StepUp,
    card_id: int,
    active: bool | None,
    priority: int | None,
    limit: int | None,
    change_limit: bool,
) -> BankCard:
    actor = await payment_admins.authorize_step_up(session, proof, payment_admins.CARDS)
    await lock_key(session, "payments", "allocation")
    card = await session.get(BankCard, card_id, with_for_update=True)
    if card is None:
        raise PaymentError("The payment card was not found.")
    if limit is not None:
        require_amount(limit)
        if not limit:
            raise PaymentError("The daily limit must be positive.")
    if priority is not None and not -(2**31) <= priority < 2**31:
        raise PaymentError("The card priority is out of range.")
    before: dict[str, JsonValue] = {
        "active": card.active,
        "daily_limit": card.daily_limit,
        "priority": card.priority,
    }
    if active is not None:
        card.active = active
    if priority is not None:
        card.priority = priority
    if change_limit:
        card.daily_limit = limit
    after: dict[str, JsonValue] = {
        "active": card.active,
        "daily_limit": card.daily_limit,
        "priority": card.priority,
    }
    if before != after:
        await audit.log(
            session,
            actor=actor,
            action="card.configure",
            entity="bank_card",
            entity_id=card.id,
            before=before,
            after=after,
        )
    return card
