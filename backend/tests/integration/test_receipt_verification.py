from datetime import timedelta
from io import BytesIO
from random import Random
from zoneinfo import ZoneInfo

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import func, select, update

from app.core.security import SecretBox
from app.jobs import queue
from app.jobs.worker import execute_claim
from app.models import Admin, Job, Payment, User, WalletEntry
from app.payments.base import REVIEW_JOB, VERIFY_JOB
from app.payments.receipts import sanitize
from app.payments.verification.ocr import Line, OcrError
from app.payments.verification.rules import IMAGE_SIGNALS, RiskPolicy, Signal
from app.services import audit, checkout, defaults
from app.services.receipt_abuse import ReceiptRestricted
from app.services.receipt_verification import ReceiptVerifier, recover_failed
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import settings
from tests.integration.test_commerce import CHAT, Sessions
from tests.integration.test_payments import REVIEWER, card_number, setup

pytestmark = pytest.mark.asyncio
TEHRAN = ZoneInfo("Asia/Tehran")


class StaticOcr:
    def __init__(self, lines: list[Line] | None) -> None:
        self.lines = lines

    async def read(self, image: bytes) -> list[Line]:
        if self.lines is None:
            raise OcrError("Synthetic provider timeout")
        return self.lines


def sample(seed: int, size: int = 480) -> bytes:
    random = Random(seed)
    with BytesIO() as file, Image.new("L", (size, size), 255) as img:
        draw = ImageDraw.Draw(img)
        side = size // 8
        for x in range(8):
            for y in range(8):
                draw.rectangle(
                    (x * side, y * side, (x + 1) * side - 1, (y + 1) * side - 1),
                    fill=random.randrange(256),
                )
        img.save(file, "PNG")
        return file.getvalue()


async def run_verification(sessions: Sessions, verifier: ReceiptVerifier) -> int:
    async with sessions.begin() as session:
        claim = await queue.claim(session, "receipt-test", [VERIFY_JOB])
    assert claim is not None
    assert await execute_claim(sessions, claim, {VERIFY_JOB: verifier.verify})
    return claim.job_id


async def test_runtime_mode_auto_credit_replay_and_duplicates(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cipher = SecretBox(settings())
    await setup(sessions, cipher, monkeypatch)
    policy = RiskPolicy(auto_max_rial=1_000_000, weights={item.value: 0 for item in IMAGE_SIGNALS})
    async with sessions.begin() as session:
        now = (await queue.database_now(session)).replace(second=30, microsecond=0) - timedelta(
            minutes=1
        )
        user = User(telegram_id=CHAT, created_at=now - timedelta(days=30), trust_level=2)
        session.add(user)
        await session.flush()
        user_id = user.id
        reviewer = await session.scalar(select(Admin).where(Admin.telegram_id == REVIEWER))
        assert reviewer is not None
        for index in range(policy.min_manual_approvals):
            session.add(
                Payment(
                    user_id=user_id,
                    kind="wallet_topup",
                    provider="card_to_card",
                    amount=100,
                    status="approved",
                    decided_by=reviewer.id,
                    idempotency_key=f"old:{index}",
                    created_at=now - timedelta(days=14),
                )
            )
        await SettingsStore().set(session, defaults.RECEIPT_RISK, policy, actor=audit.SYSTEM)

    async def submit(key: str, tracking: str, seed: int, size: int = 480) -> tuple[int, list[Line]]:
        async with sessions.begin() as session:
            payment = await checkout.topup(session, CHAT, 500_000, key, cipher)
            payment.created_at = now - timedelta(seconds=10)
            await checkout.submit_receipt(
                session, CHAT, payment.id, await sanitize(sample(seed, size)), cipher
            )
            local = now.astimezone(TEHRAN)
            card = card_number(0).get_secret_value()
            lines = [
                Line(f"Amount {payment.unique_amount:,} IRR", 98),
                Line(f"Destination {card}", 99),
                Line(f"Date {local:%Y/%m/%d} Time {local:%H:%M:%S}", 99),
                Line("Status successful", 99),
                Line(f"Tracking {tracking}", 99),
            ]
            return payment.id, lines

    prior_id, prior = await submit("assisted", "628391438102", 281)
    async with sessions.begin() as session:
        await SettingsStore().set(session, defaults.REVIEW_MODE, "auto_approve", actor=audit.SYSTEM)
    await run_verification(sessions, ReceiptVerifier(cipher, StaticOcr(prior)))
    async with sessions() as session:
        assert (await session.get_one(Payment, prior_id)).status == "needs_review"

    reference = "629558394102"
    approved_id, data = await submit("automatic", reference, 81)
    verifier = ReceiptVerifier(cipher, StaticOcr(data))
    job_id = await run_verification(sessions, verifier)
    async with sessions.begin() as session:
        await verifier.verify(session, await session.get_one(Job, job_id))
        assert (await checkout.decide(session, REVIEWER, approved_id)).status == "auto_approved"
        receipt = await checkout.receipt_for(session, approved_id)
        assert receipt.risk_score == 0 and receipt.tracking_digest != reference
        assert receipt.extracted_json is not None
        assert reference not in str(receipt.extracted_json)
        assert card_number(0).get_secret_value() not in str(receipt.extracted_json)
        assert await session.scalar(select(func.count()).select_from(WalletEntry)) == 1

    duplicate_id, duplicate = await submit("duplicate", reference, 81, 240)
    await run_verification(sessions, ReceiptVerifier(cipher, StaticOcr(duplicate)))
    async with sessions() as session:
        assert (await session.get_one(Payment, duplicate_id)).status == "needs_review"
        row = await checkout.receipt_for(session, duplicate_id)
        assert {
            Signal.DUPLICATE_TRACKING,
            Signal.DUPLICATE_IMAGE,
            Signal.DUPLICATE_AMOUNT_TIME,
        }.issubset(row.risk_flags)
        assert await session.scalar(select(func.count()).select_from(WalletEntry)) == 1


async def test_provider_failure_dead_job_and_abuse_fall_back_safely(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cipher = SecretBox(settings())
    await setup(sessions, cipher, monkeypatch)
    async with sessions.begin() as session:
        user = User(telegram_id=CHAT, trust_level=2)
        session.add(user)
        await session.flush()
        user_id = user.id
        store = SettingsStore()
        await store.set(session, defaults.REVIEW_MODE, "auto_approve", actor=audit.SYSTEM)
        await store.set(
            session,
            defaults.RECEIPT_RISK,
            RiskPolicy(auto_max_rial=900_000),
            actor=audit.SYSTEM,
        )
        first = await checkout.topup(session, CHAT, 500_000, "unreadable", cipher)
        second = await checkout.topup(session, CHAT, 500_000, "interrupted", cipher)
        first_id, second_id = first.id, second.id
        for index, payment in enumerate((first, second)):
            await checkout.submit_receipt(
                session, CHAT, payment.id, await sanitize(sample(9 + index)), cipher
            )
    await run_verification(sessions, ReceiptVerifier(cipher, StaticOcr(None)))
    async with sessions.begin() as session:
        await session.execute(
            update(Job)
            .where(
                Job.dedupe_key == f"receipt-verification:{second_id}",
            )
            .values(status="dead_letter")
        )
        fallback = await queue.enqueue(session, "synthetic-fallback", {})
        await recover_failed(session, fallback)
        for payment_id in (first_id, second_id):
            assert (await session.get_one(Payment, payment_id)).status == "needs_review"
            receipt = await checkout.receipt_for(session, payment_id)
            assert receipt.risk_flags == [Signal.PIPELINE_FAILED]
        assert (
            await session.scalar(
                select(func.count()).select_from(Job).where(Job.type == REVIEW_JOB)
            )
            == 2
        )
        await checkout.decide(session, REVIEWER, first_id, rejection=checkout.Rejection.FORGED)
        await checkout.decide(session, REVIEWER, first_id, rejection=checkout.Rejection.FORGED)
        user = await session.get_one(User, user_id)
        assert user.receipt_strikes == 3 and user.trust_level == 1 and user.receipt_restricted_until
        with pytest.raises(ReceiptRestricted):
            await checkout.topup(session, CHAT, 500_000, "too-soon", cipher)
        assert await session.scalar(select(func.count()).select_from(WalletEntry)) == 0
        assert (await checkout.decide(session, REVIEWER, second_id)).status == "approved"
        user.receipt_restricted_until = (await queue.database_now(session)) - timedelta(seconds=1)
        await session.flush()
        assert (
            await checkout.topup(session, CHAT, 500_000, "now-allowed", cipher)
        ).status == "pending"
