from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import BigInteger, column, func, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict, PaymentError, ReceiptError
from app.core.money import MAX_RIAL, require_amount
from app.core.security import SecretBox
from app.jobs import queue
from app.models import BankCard, Payment, Receipt
from app.payments.base import NOTICE_JOB, Checkout, ReceiptImage
from app.services import audit, defaults, storefronts
from app.services.settings import SettingsStore

KEY = "card_to_card"
REVIEW_STATES = ("receipt_submitted", "verifying", "needs_review")
RESERVED_STATES = ("pending", *REVIEW_STATES)
_COUNTED_STATES = (*RESERVED_STATES, "approved", "auto_approved")
_TEHRAN = ZoneInfo("Asia/Tehran")
_TRANSITIONS = {
    "pending": {"receipt_submitted", "expired"},
    "receipt_submitted": {"approved", "rejected", "needs_review", "auto_approved"},
    "verifying": {"needs_review"},
    "needs_review": {"approved", "rejected", "auto_approved"},
}


async def transition(
    session: AsyncSession,
    payment: Payment,
    target: str,
    actor: audit.Actor,
) -> None:
    previous = payment.status
    if target not in _TRANSITIONS.get(previous, set()):
        raise PaymentError("The payment cannot move to this state.")
    payment.status = target
    if target in {"approved", "auto_approved", "rejected"}:
        payment.decided_at = await queue.database_now(session)
    await audit.log(
        session,
        actor=actor,
        action="payment.transition",
        entity="payment",
        entity_id=payment.id,
        before={"status": previous},
        after={"status": target},
    )


async def expire_due(session: AsyncSession, now: datetime) -> list[Payment]:
    stale = await session.scalars(
        select(Payment)
        .where(
            Payment.provider == KEY,
            Payment.status == "pending",
            Payment.expires_at <= now,
        )
        .order_by(Payment.expires_at, Payment.id)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    rows = list(stale)
    for payment in rows:
        await transition(session, payment, "expired", audit.SYSTEM)
        await queue.enqueue(
            session,
            NOTICE_JOB,
            {"payment_id": payment.id, "status": "expired"},
            dedupe_key=f"payment:{payment.id}:expired",
        )
    return rows


async def receipt_in_another_bot(
    session: AsyncSession,
    field: Literal["sha256", "tracking_digest"],
    value: str,
    *,
    approved_only: bool = False,
) -> bool:
    for schema in await storefronts.other_schemas(session):
        receipts = table("receipts", column(field), column("verdict"), schema=schema)
        query = select(receipts.c[field]).where(receipts.c[field] == value)
        if approved_only:
            query = query.where(receipts.c.verdict.in_(("approved", "auto_approved")))
        if await session.scalar(query.limit(1)) is not None:
            return True
    return False


class CardToCard:
    key = KEY

    def __init__(self, cipher: SecretBox) -> None:
        self.cipher = cipher

    async def create(self, session: AsyncSession, request: Checkout) -> Payment:
        require_amount(request.amount)
        if not request.amount or not request.key.strip() or len(request.key) > 190:
            raise PaymentError("A positive payment and its idempotency key are required.")
        await lock_key(session, "shared-payments", "allocation")
        await lock_key(session, "payments", "allocation")
        now = await queue.database_now(session)
        await expire_due(session, now)
        existing = await session.scalar(
            select(Payment).where(Payment.idempotency_key == request.key)
        )
        if existing is not None:
            if (existing.provider, existing.user_id, existing.amount, existing.order_id) != (
                KEY,
                request.user_id,
                request.amount,
                request.order_id,
            ) or existing.resume_order_id != request.resume_order_id:
                raise IdempotencyConflict("The payment key belongs to another checkout.")
            return existing
        settings = SettingsStore()
        minutes = await settings.get(session, defaults.PAYMENT_WINDOW)
        deadline = now + timedelta(minutes=minutes)
        if request.deadline is not None:
            deadline = min(deadline, request.deadline)
        if deadline <= now:
            raise PaymentError("The order payment window has expired.")
        first = await settings.get(session, defaults.UNIQUE_AMOUNT_MIN)
        last = await settings.get(session, defaults.UNIQUE_AMOUNT_MAX)
        if first > last or first > MAX_RIAL - request.amount:
            raise PaymentError("The unique amount range is unavailable.")
        card, total = await self._allocate(
            session,
            now,
            request.amount + first,
            request.amount + min(last, MAX_RIAL - request.amount),
        )
        payment = Payment(
            provider=KEY,
            status="pending",
            user_id=request.user_id,
            order_id=request.order_id,
            resume_order_id=request.resume_order_id,
            kind="order" if request.order_id is not None else "wallet_topup",
            bank_card_id=card.id,
            amount=request.amount,
            unique_amount=total,
            expires_at=deadline,
            idempotency_key=request.key,
        )
        session.add(payment)
        await session.flush()
        await audit.log(
            session,
            actor=audit.Actor("user", request.user_id),
            action="payment.create",
            entity="payment",
            entity_id=payment.id,
            after={"card_id": card.id, "amount": total},
        )
        return payment

    async def _allocate(
        self,
        session: AsyncSession,
        now: datetime,
        first: int,
        last: int,
    ) -> tuple[BankCard, int]:
        occupied = set(
            await session.scalars(
                select(Payment.unique_amount).where(
                    Payment.provider == KEY,
                    Payment.bank_card_id.is_not(None),
                    Payment.status.in_(RESERVED_STATES),
                    Payment.unique_amount.between(first, last),
                )
            )
        )
        for schema in await storefronts.other_schemas(session):
            payments = table(
                "payments",
                column("unique_amount", BigInteger),
                column("provider"),
                column("status"),
                column("bank_card_id"),
                schema=schema,
            )
            occupied.update(
                await session.scalars(
                    select(payments.c.unique_amount).where(
                        payments.c.provider == KEY,
                        payments.c.bank_card_id.is_not(None),
                        payments.c.status.in_(RESERVED_STATES),
                        payments.c.unique_amount.between(first, last),
                    )
                )
            )
        total = first
        while total in occupied:
            total += 1
        if total > last:
            raise PaymentError("All payable amounts for this price are reserved.")
        day = now.astimezone(_TEHRAN).replace(hour=0, minute=0, second=0, microsecond=0)
        rows = await session.execute(
            select(
                BankCard,
                func.coalesce(
                    func.sum(func.coalesce(Payment.unique_amount, Payment.amount)).filter(
                        Payment.created_at >= day, Payment.status.in_(_COUNTED_STATES)
                    ),
                    0,
                ),
            )
            .outerjoin(Payment, Payment.bank_card_id == BankCard.id)
            .where(BankCard.active)
            .group_by(BankCard.id)
            .order_by(
                BankCard.priority.desc(),
                func.max(Payment.id).asc().nulls_first(),
                BankCard.id,
            )
        )
        for card, daily in rows:
            if card.daily_limit is None or daily + total <= card.daily_limit:
                return card, total
        raise PaymentError("No bank card has available capacity.")

    async def handle_user_submission(
        self,
        session: AsyncSession,
        payment: Payment,
        image: ReceiptImage,
    ) -> Receipt:
        await lock_key(session, "shared-payments", f"image:{image.sha256}")
        previous = await session.scalar(
            select(Receipt).where(Receipt.sha256 == image.sha256).order_by(Receipt.id)
        )
        if previous is not None:
            if previous.payment_id == payment.id:
                return previous
            raise ReceiptError("This receipt has already been used.")
        if await receipt_in_another_bot(session, "sha256", image.sha256):
            raise ReceiptError("This receipt has already been used.")
        now = await queue.database_now(session)
        if payment.status != "pending" or payment.expires_at is None or payment.expires_at <= now:
            raise ReceiptError("The payment is unavailable or has expired.")
        receipt = Receipt(
            payment_id=payment.id,
            file_path="private-db",
            sha256=image.sha256,
            source_signals=list(image.source_signals),
            image_enc=self.cipher.seal(image.data),
            created_at=now,
        )
        session.add(receipt)
        await transition(
            session, payment, "receipt_submitted", audit.Actor("user", payment.user_id)
        )
        return receipt

    async def handle_callback(
        self,
        session: AsyncSession,
        headers: Mapping[str, str],
        body: bytes,
    ) -> None:
        raise PaymentError("The card transfer provider has no webhook.")
