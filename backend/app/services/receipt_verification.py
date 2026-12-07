import asyncio
import logging
from datetime import timedelta

from sqlalchemy import String, cast, func, literal, select
from sqlalchemy.dialects.postgresql import BIT
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import AppError
from app.core.security import SecretBox
from app.jobs import queue
from app.models import BankCard, Job, Payment, Receipt, User
from app.payments.base import VERIFY_JOB
from app.payments.card_to_card import KEY, REVIEW_STATES, receipt_in_another_bot, transition
from app.payments.verification.image import inspect
from app.payments.verification.ocr import OcrError, OcrProvider
from app.payments.verification.parser import ReceiptFields, parse
from app.payments.verification.rules import IMAGE_SIGNALS, Expected, RiskPolicy, Signal, assess
from app.services import audit, checkout, defaults
from app.services.provisioning import payload_id
from app.services.settings import SettingsStore

logger = logging.getLogger(__name__)
FALLBACK_JOB = "payments.verify_fallback"


def _summary(fields: ReceiptFields) -> dict[str, object]:
    return {
        "amount_rial": fields.amount.value if fields.amount else None,
        "destination_last4": fields.destination.value[-4:] if fields.destination else None,
        "source_last4": fields.source_last4.value if fields.source_last4 else None,
        "tracking_last4": fields.tracking.value[-4:] if fields.tracking else None,
        "timestamp_utc": fields.timestamp.value.at.isoformat() if fields.timestamp else None,
        "successful": fields.successful.value if fields.successful else None,
        "confidence": {
            name: item.confidence
            for name, item in (
                ("amount", fields.amount),
                ("destination", fields.destination),
                ("date", fields.timestamp),
                ("status", fields.successful),
                ("tracking", fields.tracking),
            )
            if item is not None
        },
    }


async def _duplicates(
    session: AsyncSession,
    receipt: Receipt,
    hash_value: str,
    digest: str | None,
    fields: ReceiptFields,
    policy: RiskPolicy,
) -> set[Signal]:
    flags = set()
    others = select(Receipt.id).where(Receipt.payment_id != receipt.payment_id)
    if await session.scalar(others.where(Receipt.sha256 == receipt.sha256).limit(1)) is not None:
        flags.add(Signal.DUPLICATE_SHA)
    if digest and (
        await session.scalar(others.where(Receipt.tracking_digest == digest).limit(1)) is not None
        or await receipt_in_another_bot(session, "tracking_digest", digest)
    ):
        flags.add(Signal.DUPLICATE_TRACKING)
    hashed = cast(literal("x") + Receipt.phash, BIT(64))
    target = cast(literal(f"x{hash_value}"), BIT(64))
    near = others.where(
        Receipt.phash.regexp_match(r"^[0-9a-f]{16}$"),
        func.bit_count(hashed.op("#")(target)) <= policy.phash_distance,
    )
    if await session.scalar(near.limit(1)) is not None:
        flags.add(Signal.DUPLICATE_IMAGE)
    if fields.amount is not None and fields.timestamp is not None:
        minute = fields.timestamp.value.at.replace(second=0, microsecond=0)
        if (
            await session.scalar(
                others.where(
                    Receipt.observed_amount == fields.amount.value,
                    Receipt.transferred_at >= minute,
                    Receipt.transferred_at < minute + timedelta(minutes=1),
                    Receipt.verdict.in_(("approved", "auto_approved")),
                ).limit(1)
            )
            is not None
        ):
            flags.add(Signal.DUPLICATE_AMOUNT_TIME)
    return flags


async def _review(session: AsyncSession, payment: Payment) -> None:
    if payment.status in REVIEW_STATES:
        if payment.status != "needs_review":
            await transition(session, payment, "needs_review", audit.SYSTEM)
        await checkout.queue_reviewers(session, payment.id)


async def _fallback(session: AsyncSession, payment: Payment, receipt: Receipt) -> None:
    receipt.risk_score = 100
    flags = set(receipt.risk_flags)
    flags.add(Signal.PIPELINE_FAILED)
    receipt.risk_flags = sorted(flags)
    await _review(session, payment)


class ReceiptVerifier:
    def __init__(self, cipher: SecretBox, ocr: OcrProvider) -> None:
        self.cipher = cipher
        self.ocr = ocr
        self.settings = SettingsStore()

    async def verify(self, session: AsyncSession, job: Job) -> None:
        payment_id = payload_id(job, "payment_id")
        receipt = await checkout.receipt_for(session, payment_id)
        if receipt.risk_score is not None:
            return
        encrypted = await session.scalar(select(Receipt.image_enc).where(Receipt.id == receipt.id))
        try:
            if encrypted is None:
                raise OcrError("Receipt image is unavailable.")
            raw = await asyncio.to_thread(self.cipher.unseal, encrypted)
            hash_value, image_signals = await asyncio.to_thread(inspect, raw)
            fields = await asyncio.to_thread(parse, await self.ocr.read(raw))
        except Exception as error:
            # Keep private OCR output outside logs and send a manual review fallback.
            logger.warning("Receipt analysis failed (%s)", type(error).__name__)
            payment, _ = await checkout.locked_payment(session, payment_id)
            await session.refresh(receipt)
            if receipt.risk_score is None:
                await _fallback(session, payment, receipt)
            return

        payment, order = await checkout.locked_payment(session, payment_id)
        await session.refresh(receipt)
        if receipt.risk_score is not None:
            return
        await lock_key(session, "receipt", "verification")
        card = await session.get(BankCard, payment.bank_card_id) if payment.bank_card_id else None
        user = await session.get(
            User, payment.user_id, with_for_update=True, populate_existing=True
        )
        if (
            card is None
            or user is None
            or payment.expires_at is None
            or payment.unique_amount is None
        ):
            await _fallback(session, payment, receipt)
            return
        try:
            card_number = self.cipher.decrypt(card.number_enc).get_secret_value()
            digest = (
                self.cipher.receipt_tracking_digest(fields.tracking.value)
                if fields.tracking
                else None
            )
        except AppError:
            await _fallback(session, payment, receipt)
            return
        if job.payload.get("auto_at_submission") is True:
            await lock_key(session, "settings", defaults.RECEIPT_RISK.key)
        policy = await self.settings.get(session, defaults.RECEIPT_RISK)
        signals = await _duplicates(session, receipt, hash_value, digest, fields, policy)
        signals.update(
            flag for flag in IMAGE_SIGNALS if flag in (*receipt.source_signals, *image_signals)
        )
        approvals = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.user_id == user.id,
                Payment.provider == KEY,
                Payment.status == "approved",
                Payment.decided_by.is_not(None),
            )
        )
        now = await queue.database_now(session)
        restricted = (
            user.receipt_restricted_until is not None and user.receipt_restricted_until > now
        )
        expected = Expected(
            payment.unique_amount,
            card_number,
            payment.created_at,
            payment.expires_at,
            receipt.created_at,
            user.created_at,
            user.trust_level,
            approvals or 0,
            restricted or user.status != "active",
        )
        result = assess(fields, expected, policy, frozenset(signals))
        receipt.phash = hash_value
        receipt.tracking_digest = digest
        receipt.observed_amount = fields.amount.value if fields.amount else None
        receipt.transferred_at = fields.timestamp.value.at if fields.timestamp else None
        receipt.extracted_json = _summary(fields)
        receipt.risk_flags = list(result.flags)
        receipt.risk_score = result.score
        if (
            result.eligible
            and payment.status in {"receipt_submitted", "needs_review"}
            and job.payload.get("auto_at_submission") is True
            and await self.settings.get(session, defaults.REVIEW_MODE) == "auto_approve"
        ):
            try:
                async with session.begin_nested():
                    captured = await checkout.approve_verified(
                        session, payment, order, receipt, result
                    )
                if captured:
                    return
            except (AppError, IntegrityError) as error:
                logger.warning("Automatic receipt approval deferred (%s)", type(error).__name__)
                await session.refresh(payment)
                await session.refresh(receipt)
                await _fallback(session, payment, receipt)
                return
        await _review(session, payment)


async def recover_failed(session: AsyncSession, job: Job) -> None:
    ids = await session.scalars(
        select(Payment.id)
        .join(Job, Job.payload["payment_id"].as_string() == cast(Payment.id, String))
        .where(
            Job.type == VERIFY_JOB,
            Job.status == "dead_letter",
            Payment.status.in_(("receipt_submitted", "verifying")),
        )
        .order_by(Payment.id)
        .limit(50)
    )
    for payment_id in sorted(set(ids)):
        payment, _ = await checkout.locked_payment(session, payment_id)
        if payment.status in {"receipt_submitted", "verifying"}:
            receipt = await checkout.receipt_for(session, payment.id)
            await _fallback(session, payment, receipt)
