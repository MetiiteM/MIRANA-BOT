from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PaymentError
from app.jobs import queue
from app.models import User
from app.services import audit, defaults
from app.services.settings import SettingsStore


class ReceiptRestricted(PaymentError):
    pass


async def require_checkout(session: AsyncSession, user_id: int) -> None:
    user = await session.get(User, user_id, with_for_update=True, populate_existing=True)
    if (
        user
        and user.receipt_restricted_until
        and user.receipt_restricted_until > await queue.database_now(session)
    ):
        raise ReceiptRestricted("Card transfers are temporarily restricted for this user.")


async def record_rejection(
    session: AsyncSession,
    user_id: int,
    payment_id: int,
    *,
    actor: audit.Actor,
    forged: bool,
) -> None:
    user = await session.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        return
    policy = await SettingsStore().get(session, defaults.RECEIPT_RISK)
    now = await queue.database_now(session)
    if user.receipt_restricted_until and user.receipt_restricted_until <= now:
        user.receipt_restricted_until = None
        user.receipt_strikes = 0
    user.receipt_strikes = min(
        user.receipt_strikes + (policy.strike_limit if forged else 1), 2**31 - 1
    )
    if user.receipt_strikes >= policy.strike_limit:
        user.trust_level = max(0, user.trust_level - 1)
        user.receipt_restricted_until = now + timedelta(hours=policy.restriction_hours)
    await audit.log(
        session,
        actor=actor,
        action="payment.receipt_strike",
        entity="payment",
        entity_id=payment_id,
        after={
            "strikes": user.receipt_strikes,
            "restricted": user.receipt_restricted_until is not None,
        },
    )
