from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import SecretStr
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import PaymentError, ReceiptError, WalletQuoteChanged
from app.core.security import SecretBox
from app.jobs import queue
from app.models import BankCard, Order, Payment, Receipt, WalletEntry
from app.payments.base import NOTICE_JOB, REVIEW_JOB, VERIFY_JOB, Checkout, ReceiptImage
from app.payments.card_to_card import KEY, REVIEW_STATES, receipt_in_another_bot, transition
from app.payments.registry import provider_for
from app.payments.verification.rules import Assessment
from app.services import (
    audit,
    catalog,
    defaults,
    ledger,
    orders,
    payment_admins,
    payment_summary,
    receipt_abuse,
    topic_reports,
)
from app.services.settings import SettingsStore


class Rejection(StrEnum):
    MISMATCH = "mismatch"
    UNREADABLE = "unreadable"
    DUPLICATE = "duplicate"
    FORGED = "forged"


@dataclass(frozen=True, slots=True)
class Instructions:
    payment_id: int
    order_id: int | None
    number: SecretStr
    holder: str
    bank: str
    amount: int
    expires_at: datetime
    resume_order_id: int | None = None


async def _lock_order(session: AsyncSession, order_id: int, user_id: int) -> Order:
    order = await session.scalar(
        select(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise PaymentError("The order was not found.")
    return order


async def locked_payment(
    session: AsyncSession,
    payment_id: int,
    *,
    user_id: int | None = None,
) -> tuple[Payment, Order | None]:
    identity = await session.execute(
        select(Payment.user_id, Payment.order_id).where(
            Payment.id == payment_id,
            Payment.provider == KEY,
        )
    )
    row = identity.one_or_none()
    if row is None or user_id is not None and row.user_id != user_id:
        raise PaymentError("The payment was not found.")
    order = await _lock_order(session, row.order_id, row.user_id) if row.order_id else None
    payment = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if payment is None:
        raise PaymentError("The payment was not found.")
    return payment, order


async def _open_payment(session: AsyncSession, order_id: int, now: datetime) -> Payment | None:
    return await session.scalar(
        select(Payment)
        .where(
            Payment.order_id == order_id,
            or_(
                Payment.status.in_(REVIEW_STATES),
                and_(Payment.status == "pending", Payment.expires_at > now),
            ),
        )
        .order_by(Payment.id)
        .limit(1)
    )


def _check_window(order: Order, now: datetime) -> None:
    if (
        order.status != "awaiting_payment"
        or order.expires_at is not None
        and order.expires_at <= now
    ):
        raise PaymentError("The order cannot be paid now.")


async def _require_reviewers(session: AsyncSession) -> None:
    if not await payment_admins.reviewers(session):
        raise PaymentError("No manual reviewer is configured for card payments.")


async def bank_order(
    session: AsyncSession,
    telegram_id: int,
    order_id: int,
    key: str,
    cipher: SecretBox,
) -> Payment:
    user = await catalog.user_for(session, telegram_id)
    order = await _lock_order(session, order_id, user.id)
    now = await queue.database_now(session)
    active = await _open_payment(session, order.id, now)
    if active is not None:
        return active
    _check_window(order, now)
    await orders.checkout_service(session, order, orders.intent_for(order).offer)
    await receipt_abuse.require_checkout(session, user.id)
    await _require_reviewers(session)
    return await provider_for(KEY, cipher).create(
        session,
        Checkout(user.id, order.final_amount, key, order.id, order.expires_at),
    )


async def topup(
    session: AsyncSession,
    telegram_id: int,
    amount: int,
    key: str,
    cipher: SecretBox,
    *,
    resume_order_id: int | None = None,
) -> Payment:
    user = await catalog.user_for(session, telegram_id)
    if resume_order_id is not None:
        order = await session.get(Order, resume_order_id)
        if order is None or order.user_id != user.id:
            raise PaymentError("The order was not found.")
    if amount not in await SettingsStore().get(session, defaults.TOPUP_PRESETS):
        raise PaymentError("Select an available top-up amount.")
    await _require_reviewers(session)
    await receipt_abuse.require_checkout(session, user.id)
    return await provider_for(KEY, cipher).create(
        session, Checkout(user.id, amount, key, resume_order_id=resume_order_id)
    )


async def instructions(
    session: AsyncSession,
    telegram_id: int,
    payment_id: int,
    cipher: SecretBox,
) -> Instructions:
    user = await catalog.user_for(session, telegram_id)
    payment = await session.scalar(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.user_id == user.id,
            Payment.provider == KEY,
            Payment.status == "pending",
            Payment.expires_at > await queue.database_now(session),
        )
    )
    if (
        payment is None
        or payment.bank_card_id is None
        or payment.expires_at is None
        or payment.unique_amount is None
    ):
        raise PaymentError("This payment has no active instructions.")
    card = await session.get(BankCard, payment.bank_card_id)
    if card is None:
        raise PaymentError("The payment card is unavailable.")
    return Instructions(
        payment.id,
        payment.order_id,
        cipher.decrypt(card.number_enc),
        card.holder,
        card.bank,
        payment.unique_amount,
        payment.expires_at,
        payment.resume_order_id,
    )


async def pay_wallet(
    session: AsyncSession, telegram_id: int, order_id: int, *, expected_amount: int | None = None
) -> Order:
    user = await catalog.user_for(session, telegram_id)
    order = await _lock_order(session, order_id, user.id)
    key = f"wallet-order:{order.id}"
    now = await queue.database_now(session)
    if await session.scalar(select(Payment.id).where(Payment.idempotency_key == key)) is not None:
        return order
    if order.final_amount == 0 and order.status in {*orders.ACTIVE_ADJUSTMENT, "completed"}:
        return order
    _check_window(order, now)
    if expected_amount is not None and expected_amount != order.final_amount:
        raise WalletQuoteChanged("The order amount changed. Review it before confirming.")
    if await _open_payment(session, order.id, now) is not None:
        raise PaymentError("A card payment is still active or being reviewed.")
    actor = audit.Actor("user", user.id)
    await orders.confirm_funded(session, order, actor, received_at=now)
    if not order.final_amount:
        return order
    payment = Payment(
        user_id=user.id,
        order_id=order.id,
        kind="order",
        provider="wallet",
        amount=order.final_amount,
        status="approved",
        captured_at=now,
        idempotency_key=key,
    )
    session.add(payment)
    await session.flush()
    await ledger.debit(
        session,
        user.id,
        payment.amount,
        reason="purchase",
        idempotency_key=key,
        ref=ledger.LedgerReference("payment", payment.id),
    )
    await audit.log(
        session,
        actor=actor,
        action="payment.wallet",
        entity="payment",
        entity_id=payment.id,
        after={"order_id": order.id, "amount": payment.amount},
    )
    return order


async def submit_receipt(
    session: AsyncSession,
    telegram_id: int,
    payment_id: int,
    image: ReceiptImage,
    cipher: SecretBox,
) -> Receipt:
    user = await catalog.user_for(session, telegram_id)
    payment, order = await locked_payment(session, payment_id, user_id=user.id)
    initial = payment.status == "pending"
    if initial and order is not None:
        _check_window(order, await queue.database_now(session))
    receipt = await provider_for(payment.provider, cipher).handle_user_submission(
        session, payment, image
    )
    if initial and payment.status == "receipt_submitted":
        store = SettingsStore()
        language = await store.get(session, defaults.DEFAULT_LANGUAGE)
        summary = await payment_summary.describe(session, payment=payment, order=order)
        fields = await payment_summary.format_fields(session, summary, language)
        card = await session.get(BankCard, payment.bank_card_id) if payment.bank_card_id else None
        card_last4 = (
            cipher.decrypt(card.number_enc).get_secret_value()[-4:] if card is not None else "—"
        )
        await topic_reports.enqueue(
            session,
            "receipts",
            "topic_receipt",
            f"receipt:{payment.id}",
            payment=payment.id,
            amount_rial=payment.unique_amount or payment.amount,
            card=card_last4,
            **fields,
        )
        mode = await store.get(session, defaults.REVIEW_MODE)
        if mode == "manual":
            await queue_reviewers(session, payment.id)
        await queue.enqueue(
            session,
            VERIFY_JOB,
            {"payment_id": payment.id, "auto_at_submission": mode == "auto_approve"},
            dedupe_key=f"receipt-verification:{payment.id}",
            max_attempts=3,
        )
    return receipt


async def queue_reviewers(session: AsyncSession, payment_id: int) -> None:
    for reviewer in await payment_admins.reviewers(session):
        await queue.enqueue(
            session,
            REVIEW_JOB,
            {"payment_id": payment_id, "admin_id": reviewer.id},
            dedupe_key=f"review:{payment_id}:{reviewer.id}:{reviewer.telegram_id}",
        )


async def receipt_for(session: AsyncSession, payment_id: int) -> Receipt:
    row = await session.scalar(
        select(Receipt)
        .where(
            Receipt.payment_id == payment_id,
        )
        .order_by(Receipt.id.desc())
        .limit(1)
    )
    if row is None:
        raise ReceiptError("No receipt is available for this payment.")
    return row


async def decide(
    session: AsyncSession,
    reviewer_id: int,
    payment_id: int,
    *,
    rejection: Rejection | None = None,
) -> Payment:
    reviewer = await payment_admins.reviewer(session, reviewer_id)
    return await decide_as(session, reviewer.id, payment_id, rejection=rejection)


async def decide_as(
    session: AsyncSession,
    admin_id: int,
    payment_id: int,
    *,
    rejection: Rejection | None = None,
) -> Payment:
    reviewer = await payment_admins.reviewer_by_id(session, admin_id)
    return await review_as(session, payment_id, audit.Actor("admin", reviewer.id), rejection)


async def review_as(
    session: AsyncSession, payment_id: int, actor: audit.Actor, rejection: Rejection | None
) -> Payment:
    payment, order = await locked_payment(session, payment_id)
    if payment.status in {"approved", "auto_approved", "rejected"}:
        return payment
    if payment.status not in {"receipt_submitted", "needs_review"}:
        raise PaymentError("This payment is unavailable for manual review.")
    receipt = await receipt_for(session, payment.id)
    if rejection is None:
        await _settle(session, payment, order, receipt, actor)
    else:
        await _record_decision(session, payment, receipt, "rejected", actor, rejection)
        await receipt_abuse.record_rejection(
            session,
            payment.user_id,
            payment.id,
            actor=actor,
            forged=rejection == Rejection.FORGED,
        )
    return payment


async def approve_verified(
    session: AsyncSession,
    payment: Payment,
    order: Order | None,
    receipt: Receipt,
    assessment: Assessment,
) -> bool:
    await lock_key(session, "settings", defaults.REVIEW_MODE.key)
    if not assessment.eligible or payment.status not in {"receipt_submitted", "needs_review"}:
        raise PaymentError("The receipt no longer qualifies for automatic approval.")
    if await SettingsStore().get(session, defaults.REVIEW_MODE) != "auto_approve":
        return False
    await _settle(session, payment, order, receipt, audit.SYSTEM)
    return True


async def _settle(
    session: AsyncSession,
    payment: Payment,
    order: Order | None,
    receipt: Receipt,
    actor: audit.Actor,
) -> None:
    if (
        payment.expires_at is None
        or receipt.created_at >= payment.expires_at
        or payment.unique_amount is None
    ):
        raise PaymentError("The receipt was not submitted within the payment window.")
    await lock_key(session, "shared-payments", f"image:{receipt.sha256}")
    if await receipt_in_another_bot(session, "sha256", receipt.sha256, approved_only=True):
        raise PaymentError("This receipt has already been used.")
    if receipt.tracking_digest:
        await lock_key(session, "shared-payments", f"tracking:{receipt.tracking_digest}")
        if await receipt_in_another_bot(
            session, "tracking_digest", receipt.tracking_digest, approved_only=True
        ):
            raise PaymentError("This transfer has already been credited.")
    if order is None:
        await ledger.credit(
            session,
            payment.user_id,
            payment.unique_amount,
            reason="topup",
            idempotency_key=f"topup:{payment.id}",
            ref=ledger.LedgerReference("payment", payment.id),
        )
    else:
        await orders.confirm_funded(session, order, actor, received_at=receipt.created_at)
    payment.captured_at = await queue.database_now(session)
    await _record_decision(
        session,
        payment,
        receipt,
        "auto_approved" if actor.kind == "system" else "approved",
        actor,
    )


async def _record_decision(
    session: AsyncSession,
    payment: Payment,
    receipt: Receipt,
    target: str,
    actor: audit.Actor,
    rejection: Rejection | None = None,
) -> None:
    payment.decided_by = actor.id
    payment.decision_reason = rejection
    receipt.verdict = target
    receipt.reviewed_by = actor.id
    await transition(session, payment, target, actor)
    await queue.enqueue(
        session,
        NOTICE_JOB,
        {"payment_id": payment.id, "status": target},
        dedupe_key=f"payment:{payment.id}:{target}",
    )


async def refund_failed_order(
    session: AsyncSession,
    proof: payment_admins.AdminProof,
    payment_id: int,
    reason: str,
) -> WalletEntry:
    actor = await payment_admins.authorize(session, proof, payment_admins.REFUND)
    identity = await session.get(Payment, payment_id)
    if identity is None or identity.order_id is None or not reason.strip() or len(reason) > 300:
        raise PaymentError("Select a paid order and supply a refund reason.")
    order = await _lock_order(session, identity.order_id, identity.user_id)
    payment = await session.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    if (
        payment is None
        or order.status != "failed"
        or payment.status not in {"approved", "auto_approved"}
        or payment.captured_at is None
    ):
        raise PaymentError("Only captured payments for failed orders can be refunded here.")
    key = f"refund-payment:{payment.id}"
    prior = await session.scalar(select(WalletEntry).where(WalletEntry.idempotency_key == key))
    if prior is not None:
        return prior
    entry = await ledger.credit(
        session,
        order.user_id,
        payment.unique_amount or payment.amount,
        reason="refund",
        idempotency_key=key,
        ref=ledger.LedgerReference("payment", payment.id),
    )
    await audit.log(
        session,
        actor=actor,
        action="payment.refund",
        entity="payment",
        entity_id=payment.id,
        after={"ledger_id": entry.id, "reason": reason.strip()},
    )
    return entry
