import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import partial
from io import BytesIO
from itertools import count
from typing import Any

import pyotp
import pytest
from aiogram import Bot
from aiogram.methods import GetFile, SendPhoto
from aiogram.methods.base import TelegramMethod
from aiogram.types import BufferedInputFile, File, InlineKeyboardMarkup
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import topic_delivery
from app.bot.callbacks import CallbackSigner
from app.bot.dispatcher import build_bot
from app.bot.middleware import Throttle
from app.bot.payment_delivery import PaymentDelivery
from app.core.errors import (
    AuthorizationError,
    InsufficientFunds,
    PaymentError,
    ReceiptError,
    WalletQuoteChanged,
)
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Admin, BankCard, Job, Order, Payment, Receipt, Service, User, WalletEntry
from app.payments.base import NOTICE_JOB, REVIEW_JOB, VERIFY_JOB
from app.payments.card_to_card import expire_due
from app.payments.receipts import sanitize
from app.payments.verification.ocr import OcrError
from app.services import (
    audit,
    bank_cards,
    checkout,
    defaults,
    ledger,
    orders,
    payment_admins,
    topic_reports,
)
from app.services.receipt_verification import ReceiptVerifier
from app.services.seed import seed
from app.services.settings import SettingsStore
from tests.integration.test_bot_runtime import (
    StubTelegram,
    callback_payload,
    command_payload,
    feed,
    settings,
    text_payload,
)
from tests.integration.test_commerce import CHAT, Sessions, configure, first_callback

pytestmark = pytest.mark.asyncio
REVIEWER = CHAT + 10
_PASSWORD = SecretStr("synthetic-owner-only")


def card_number(index: int) -> SecretStr:
    prefix = f"999999999999{index:03d}"
    checksum = sum(
        int(digit) if i % 2 else sum(divmod(int(digit) * 2, 10)) for i, digit in enumerate(prefix)
    )
    return SecretStr(prefix + str(-checksum % 10))


def sample_image(color: str) -> bytes:
    with BytesIO() as buffer, Image.new("RGB", (64, 32), color) as image:
        image.save(buffer, "PNG")
        return buffer.getvalue()


class Owner:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.seed = SecretStr(pyotp.random_base32())
        self.clock = datetime(2026, 1, 1, tzinfo=UTC)
        owner = self

        class Frozen(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return owner.clock.astimezone(tz) if tz else owner.clock.replace(tzinfo=None)

        monkeypatch.setattr(payment_admins, "datetime", Frozen)

    def code(self, *, advance: bool = False) -> SecretStr:
        if advance:
            self.clock += timedelta(seconds=30)
        return SecretStr(pyotp.TOTP(self.seed.get_secret_value()).at(self.clock))

    async def proof(self, session: AsyncSession) -> payment_admins.AdminProof:
        return await payment_admins.local_owner(session)


async def test_bootstrap_owner_without_telegram_id(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = Owner(monkeypatch)
    cipher = SecretBox(settings())
    async with sessions.begin() as session:
        await seed(session)
        admin_id = await payment_admins.bootstrap_owner(
            session,
            username="fixture-owner",
            password=_PASSWORD,
            telegram_id=None,
            seed=owner.seed,
            code=owner.code(),
            cipher=cipher,
        )
    async with sessions.begin() as session:
        assert (await session.get_one(Admin, admin_id)).telegram_id is None
        assert (await owner.proof(session)).admin_id == admin_id


async def setup(
    sessions: Sessions,
    cipher: SecretBox,
    monkeypatch: pytest.MonkeyPatch,
    *,
    limits: tuple[int | None, ...] = (None,),
) -> Owner:
    owner = Owner(monkeypatch)
    async with sessions.begin() as session:
        await seed(session)
        await payment_admins.bootstrap_owner(
            session,
            username="fixture-owner",
            password=_PASSWORD,
            telegram_id=REVIEWER,
            seed=owner.seed,
            code=owner.code(),
            cipher=cipher,
        )
    async with sessions.begin() as session:
        proof = await owner.proof(session)
        for index, limit in enumerate(limits):
            await bank_cards.add(
                session,
                proof=proof,
                cipher=cipher,
                label=f"Fixture {index}",
                bank="Fixture bank",
                holder="Synthetic account",
                number=card_number(index),
                daily_limit=limit,
            )
    return owner


async def test_reservation_overlap_rotation_limits_and_expiry(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cipher = SecretBox(settings())
    await setup(sessions, cipher, monkeypatch, limits=(1_001_000, 1_001_000))
    async with sessions.begin() as session:
        session.add(User(telegram_id=CHAT))
        await SettingsStore().set(
            session, defaults.TOPUP_PRESETS, [500_000, 500_001], actor=audit.SYSTEM
        )

    async def reserve(key: str, price: int) -> Payment:
        async with sessions.begin() as session:
            return await checkout.topup(session, CHAT, price, key, cipher)

    results = await asyncio.gather(
        reserve("a", 500_000),
        reserve("b", 500_001),
        reserve("c", 500_000),
        reserve("d", 500_001),
        reserve("a", 500_000),
    )
    unique = {item.id: item for item in results}
    assert len(unique) == 4 and len({item.unique_amount for item in unique.values()}) == 4
    assert sorted(Counter(item.bank_card_id for item in unique.values()).values()) == [2, 2]
    with pytest.raises(PaymentError, match="capacity"):
        await reserve("fifth", 500_000)
    async with sessions.begin() as session:
        first = results[0]
        await session.execute(
            update(Payment)
            .where(Payment.id == first.id)
            .values(
                expires_at=func.clock_timestamp() - timedelta(seconds=1),
            )
        )
        assert [row.id for row in await expire_due(session, await queue.database_now(session))] == [
            first.id
        ]
    again = await reserve("after-expiry", 500_000)
    assert again.bank_card_id == first.bank_card_id and again.id != first.id
    async with sessions() as session:
        notice = await session.scalar(
            select(Job).where(Job.dedupe_key == f"payment:{first.id}:expired")
        )
        assert notice is not None


async def test_review_after_deadline_rejects_duplicates_and_commits_once(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = settings()
    cipher = SecretBox(config)
    owner = await setup(sessions, cipher, monkeypatch)
    _, plan, location, harness = await configure(sessions, cipher)
    image = await sanitize(sample_image("purple"))
    async with sessions.begin() as session:
        user = User(telegram_id=CHAT)
        session.add_all([user, User(telegram_id=CHAT + 1)])
        await session.flush()
        user_id = user.id
        order = await orders.quote_new(session, CHAT, plan, location, "order")
        bank = await checkout.bank_order(session, CHAT, order.id, "transfer", cipher)
        second = await checkout.topup(session, CHAT + 1, 500_000, "other", cipher)
        payment_id, order_id, amount = bank.id, order.id, bank.unique_amount
        other_payment_id = second.id
        with pytest.raises(PaymentError, match="card payment"):
            await checkout.pay_wallet(session, CHAT, order.id)
        await checkout.submit_receipt(session, CHAT, bank.id, image, cipher)
        with pytest.raises(ReceiptError, match="already been used"):
            await checkout.submit_receipt(session, CHAT + 1, second.id, image, cipher)
        with pytest.raises(AuthorizationError):
            await checkout.decide(session, CHAT, bank.id)
        ago = timedelta(minutes=5)
        now = await queue.database_now(session)
        await session.execute(
            update(Receipt).where(Receipt.payment_id == bank.id).values(created_at=now - ago)
        )
        await session.execute(
            update(Payment).where(Payment.id == bank.id).values(expires_at=now - ago / 2)
        )
        order.expires_at = now - ago / 2
        await queue.enqueue(session, "commerce.maintain", {})
    await harness.job("commerce.maintain", harness.service.maintain)

    async def confirm() -> str:
        async with sessions.begin() as session:
            return (await checkout.decide(session, REVIEWER, payment_id)).status

    assert await asyncio.gather(confirm(), confirm()) == ["approved", "approved"]
    async with sessions.begin() as session:
        order = await session.get(Order, order_id)
        assert order is not None and order.status == "paid"
        assert (
            await session.scalar(
                select(func.count()).select_from(Job).where(Job.type == orders.PROVISION)
            )
            == 1
        )
        assert (
            await checkout.decide(
                session, REVIEWER, payment_id, rejection=checkout.Rejection.DUPLICATE
            )
        ).status == "approved"
        await orders.transition(session, order, "failed", audit.SYSTEM)
        proof = await owner.proof(session)
        first = await checkout.refund_failed_order(session, proof, payment_id, "Fixture refund")
        second_refund = await checkout.refund_failed_order(
            session, proof, payment_id, "Fixture refund"
        )
        assert first.id == second_refund.id and first.delta == amount
        assert await ledger.balance(session, user_id) == amount
    async with sessions.begin() as session:
        with pytest.raises(AuthorizationError):
            await checkout.refund_failed_order(session, proof, payment_id, "Replayed proof")
        await checkout.submit_receipt(
            session,
            CHAT + 1,
            other_payment_id,
            await sanitize(sample_image("green")),
            cipher,
        )
        rejected = await checkout.decide(
            session,
            REVIEWER,
            other_payment_id,
            rejection=checkout.Rejection.MISMATCH,
        )
        assert rejected.status == "rejected" and rejected.decision_reason == "mismatch"
        assert (await checkout.decide(session, REVIEWER, other_payment_id)).status == "rejected"
        assert await ledger.balance(session, rejected.user_id) == 0


async def test_wallet_checkout_retries_without_partial_debit_and_topup_replays(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cipher = SecretBox(settings())
    await setup(sessions, cipher, monkeypatch)
    _, plan, location, _ = await configure(sessions, cipher)
    async with sessions.begin() as session:
        row = User(telegram_id=CHAT)
        session.add(row)
        await session.flush()
        user_id = row.id
        order_id = (await orders.quote_new(session, CHAT, plan, location, "wallet")).id
    with pytest.raises(InsufficientFunds):
        async with sessions.begin() as session:
            await checkout.pay_wallet(session, CHAT, order_id)
    async with sessions.begin() as session:
        assert await session.scalar(select(func.count()).select_from(Service)) == 0
        assert await session.scalar(select(func.count()).select_from(Payment)) == 0
        topup = await checkout.topup(session, CHAT, 500_000, "topup-retry", cipher)
        topup_id = topup.id
        await checkout.submit_receipt(
            session, CHAT, topup.id, await sanitize(sample_image("blue")), cipher
        )

    async def approve() -> str:
        async with sessions.begin() as session:
            return (await checkout.decide(session, REVIEWER, topup_id)).status

    class Interrupted(Exception):
        pass

    with pytest.raises(Interrupted):
        async with sessions.begin() as session:
            assert (await checkout.decide(session, REVIEWER, topup_id)).status == "approved"
            raise Interrupted
    async with sessions() as session:
        assert await ledger.balance(session, user_id) == 0
    assert await asyncio.gather(approve(), approve()) == ["approved", "approved"]
    with pytest.raises(WalletQuoteChanged):
        async with sessions.begin() as session:
            await checkout.pay_wallet(session, CHAT, order_id, expected_amount=400_000)

    async def buy() -> str:
        async with sessions.begin() as session:
            return (await checkout.pay_wallet(session, CHAT, order_id)).status

    assert await asyncio.gather(buy(), buy()) == ["paid", "paid"]
    async with sessions() as session:
        assert await ledger.balance(session, user_id) == topup.unique_amount - 500_000
        assert await session.scalar(select(func.count()).select_from(Service)) == 1
        assert await session.scalar(select(func.count()).select_from(WalletEntry)) == 2


class ReceiptTelegram(StubTelegram):
    data = sample_image("red")

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        if isinstance(method, GetFile):
            return File(
                file_id="fixture",
                file_unique_id="fixture",
                file_path="fixture.png",
                file_size=len(self.data),
            )
        return await super().make_request(bot, method, timeout)

    async def stream_content(self, *args: Any, **kwargs: Any):
        yield self.data


async def test_telegram_checkout_topup_receipt_and_wallet_purchase(
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = settings()
    cipher = SecretBox(config)
    await setup(sessions, cipher, monkeypatch)
    receipts = defaults.TopicDestination(chat_id=-1001234567890, thread_id=12)
    async with sessions.begin() as db:
        await SettingsStore().set(
            db, defaults.ADMIN_TOPICS, defaults.TopicRoutes(receipts=receipts), actor=audit.SYSTEM
        )
    _, _, _, harness = await configure(sessions, cipher)
    stub = ReceiptTelegram()
    ticks = count()
    ids = count(100)
    runtime = build_bot(
        config, sessions, session=stub, throttle=Throttle(lambda: float(next(ticks)))
    )
    delivery = PaymentDelivery(runtime.bot, CallbackSigner(config), cipher)

    class OfflineOcr:
        async def read(self, image: bytes):
            raise OcrError("Synthetic OCR outage")

    verifier = ReceiptVerifier(cipher, OfflineOcr())

    async def click(data: str, who: int = CHAT) -> None:
        payload = callback_payload(next(ids), data)
        call = payload["callback_query"]
        call["from"] = {**call["from"], "id": who}
        call["message"]["chat"] = {**call["message"]["chat"], "id": who}
        await feed(runtime, payload)

    def button(label: str) -> str:
        markup = stub.screens[-1].reply_markup
        assert isinstance(markup, InlineKeyboardMarkup)
        item = next(item for row in markup.inline_keyboard for item in row if item.text == label)
        assert item.callback_data is not None
        return item.callback_data

    async def send_receipt(color: str) -> None:
        stub.data = sample_image(color)
        message = command_payload(next(ids))
        del message["message"]["text"]
        del message["message"]["entities"]
        message["message"]["photo"] = [
            {"file_id": "fixture", "file_unique_id": "fixture", "width": 64, "height": 32},
        ]
        await feed(runtime, message)
        assert "در انتظار بررسی" in stub.screens[-1].text

    async def review_receipt(*markers: str) -> SendPhoto:
        await harness.job(topic_reports.DELIVER, partial(topic_delivery.send_report, runtime.bot))
        message = stub.sends[-1]
        assert (
            message.chat_id == receipts.chat_id and message.message_thread_id == receipts.thread_id
        )
        assert message.parse_mode == "HTML"
        assert "رسید برای پرداخت" in message.text and message.reply_markup is None
        assert str(CHAT) in message.text
        assert card_number(0).get_secret_value()[-4:] in message.text
        assert card_number(0).get_secret_value() not in message.text
        for marker in markers:
            assert marker in message.text
        await harness.job(VERIFY_JOB, verifier.verify)
        await harness.job(REVIEW_JOB, delivery.review)
        photo = stub.requests[-1]
        assert isinstance(photo, SendPhoto) and photo.chat_id == REVIEWER and photo.protect_content
        assert photo.parse_mode == "HTML" and photo.caption is not None
        assert isinstance(photo.photo, BufferedInputFile) and photo.photo.data.startswith(
            b"\xff\xd8"
        )
        assert card_number(0).get_secret_value() not in photo.caption
        assert str(CHAT) in photo.caption
        assert card_number(0).get_secret_value()[-4:] in photo.caption
        assert "تومان" in photo.caption and "ریال" in photo.caption
        assert "تحلیل خودکار" in photo.caption
        for marker in markers:
            assert marker in photo.caption
        assert isinstance(photo.reply_markup, InlineKeyboardMarkup)
        review = photo.reply_markup.inline_keyboard[0][0].callback_data
        assert review is not None
        await click(review)
        await click(review, REVIEWER)
        confirm = button("تأیید")
        await click(confirm, REVIEWER)
        await click(confirm, REVIEWER)
        await harness.job(NOTICE_JOB, delivery.notice)
        assert stub.sends[-1].chat_id == CHAT
        return photo

    await feed(runtime, command_payload(next(ids)))
    buy = button("🛒 خرید اشتراک")
    await click(buy)
    await click(first_callback(stub.screens[-1]))
    await click(first_callback(stub.screens[-1]))
    await click(button("✏️ تغییر نام کانفیگ"))
    await feed(runtime, text_payload(next(ids), "Wallet plan"))
    wallet = button("پرداخت از کیف پول")
    await click(wallet)
    assert "موجودی فعلی: 0 تومان" in stub.screens[-1].text
    assert "کسری موجودی: 50,000 تومان" in stub.screens[-1].text
    markup = stub.screens[-1].reply_markup
    assert markup and all(item.text != "تأیید" for row in markup.inline_keyboard for item in row)
    await click(button("افزایش موجودی"))
    charge = first_callback(stub.screens[-1])
    await click(charge)
    await click(charge)
    assert card_number(0).get_secret_value() in stub.screens[-1].text
    assert "مبلغ دقیق" in stub.screens[-1].text
    assert stub.screens[-1].text.startswith("<b>💳 کارت‌به‌کارت")
    assert "\nشمارهٔ کارت مقصد\n" in stub.screens[-1].text
    await send_receipt("red")
    photo = await review_receipt("شارژ کیف پول", "Wallet plan", "30 روز · 10 گیگابایت")
    resume = button("باز کردن همان سفارش")
    await click(resume, CHAT + 1)
    await click(resume)
    assert "Wallet plan" in stub.screens[-1].text
    await click(button("پرداخت از کیف پول"))
    assert "موجودی فعلی: 50,000.1 تومان" in stub.screens[-1].text
    assert "مانده پس از پرداخت: 0.1 تومان" in stub.screens[-1].text
    pay = button("تأیید")
    await click(pay)
    await click(pay)
    await harness.job(orders.PROVISION, harness.service.apply_order)
    await click(buy)
    await click(first_callback(stub.screens[-1]))
    await click(first_callback(stub.screens[-1]))
    await click(button("✏️ تغییر نام کانفیگ"))
    await feed(runtime, text_payload(next(ids), "Card plan"))
    await click(button("کارت‌به‌کارت"))
    await send_receipt("orange")
    await review_receipt("خرید جدید", "Card plan", "30 روز · 10 گیگابایت")
    await click(button("باز کردن همان سفارش"))
    assert "Card plan" in stub.screens[-1].text
    await harness.job(orders.PROVISION, harness.service.apply_order)
    async with sessions() as session:
        payments = list(await session.scalars(select(Payment).order_by(Payment.id)))
        assert [item.provider for item in payments] == ["card_to_card", "wallet", "card_to_card"]
        assert all(item.status == "approved" for item in payments)
        assert payments[0].order_id is None and payments[0].resume_order_id == payments[1].order_id
        assert payments[0].resume_order_id is not None
        images = list(await session.scalars(select(Receipt.image_enc).order_by(Receipt.id)))
        assert (
            len(images) == 2
            and images[0] is not None
            and isinstance(photo.photo, BufferedInputFile)
        )
        assert images[0] != photo.photo.data and cipher.unseal(images[0]) == photo.photo.data
        user = await session.scalar(select(User).where(User.telegram_id == CHAT))
        assert user and user.balance_cached == await ledger.balance(session, user.id)
        entries = list(await session.scalars(select(WalletEntry).order_by(WalletEntry.id)))
        assert [entry.reason for entry in entries] == ["topup", "purchase"]
        assert entries[-1].balance_after == payments[0].unique_amount - payments[1].amount
        assert await session.scalar(select(func.count()).select_from(Service)) == 2
        assert await session.scalar(select(func.count()).select_from(Admin)) == 1
        assert await session.scalar(select(func.count()).select_from(BankCard)) == 1
