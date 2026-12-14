from html import escape

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import CallbackSigner
from app.bot.service_media import compact_id, jalali_time
from app.core.errors import AuthorizationError
from app.core.money import format_money
from app.core.security import SecretBox
from app.models import Admin, BankCard, Job, Order, Payment, Receipt, User
from app.payments.card_to_card import KEY, REVIEW_STATES
from app.payments.verification.rules import Signal
from app.services import checkout, defaults, payment_admins, payment_summary
from app.services.bot_content import clip_text, render_text
from app.services.provisioning import payload_id
from app.services.settings import SettingsStore


async def send_review(
    session: AsyncSession,
    bot: Bot,
    signer: CallbackSigner,
    cipher: SecretBox,
    telegram_id: int,
    payment_id: int,
    *,
    keyboard: InlineKeyboardMarkup | None = None,
) -> bool:
    content = await review_content(
        session, bot, signer, cipher, telegram_id, payment_id, keyboard=keyboard
    )
    if content is None:
        return False
    photo, caption, controls = content
    await bot.send_photo(
        telegram_id,
        photo,
        caption=caption,
        parse_mode=ParseMode.HTML,
        protect_content=True,
        reply_markup=controls,
    )
    return True


async def review_content(
    session: AsyncSession,
    bot: Bot,
    signer: CallbackSigner,
    cipher: SecretBox,
    telegram_id: int,
    payment_id: int,
    *,
    keyboard: InlineKeyboardMarkup | None = None,
) -> tuple[BufferedInputFile, str, InlineKeyboardMarkup] | None:
    await payment_admins.reviewer(session, telegram_id)
    payment = await session.get(Payment, payment_id)
    if payment is None or payment.provider != KEY or payment.status not in REVIEW_STATES:
        return None
    receipt = await checkout.receipt_for(session, payment.id)
    image = await session.scalar(select(Receipt.image_enc).where(Receipt.id == receipt.id))
    if image is None:
        return None
    reviewer_user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    language: defaults.Language = "en" if reviewer_user and reviewer_user.lang == "en" else "fa"
    card = await session.get(BankCard, payment.bank_card_id) if payment.bank_card_id else None
    invoice_rial = payment.unique_amount or payment.amount
    primary_amt, alt_amt = await payment_summary.dual_amounts(session, invoice_rial, language)
    summary = await payment_summary.describe(session, payment=payment)
    fields = await payment_summary.format_fields(session, summary, language)
    caption_values = {
        "id": str(payment.id),
        "customer": escape(fields["customer"]),
        "subject": escape(fields["subject"]),
        "plan": escape(fields["plan"]),
        "specs": escape(fields["specs"]),
        "config": escape(fields["config"]),
        "amount": escape(primary_amt),
        "amount_alt": escape(alt_amt),
        "card": escape(cipher.decrypt(card.number_enc).get_secret_value()[-4:]) if card else "—",
        "bank": escape(clip_text(card.bank or card.label, 32)) if card else "—",
        "deadline": escape(jalali_time(payment.expires_at)) if payment.expires_at else "—",
    }
    caption = await render_text(
        session,
        "payment_review_caption",
        language,
        caption_values,
        html=False,
    )
    if receipt.risk_score is not None:
        names = [flag for flag in receipt.risk_flags if flag in Signal]
        last4 = (receipt.extracted_json or {}).get("destination_last4")
        reasons = [
            await render_text(session, f"receipt_flag_{flag}", language, html=False)
            for flag in names[:4]
        ]
        if receipt.observed_amount is not None:
            obs_primary, obs_alt = await payment_summary.dual_amounts(
                session, receipt.observed_amount, language
            )
            observed_label = f"{obs_primary} ({obs_alt})"
        else:
            observed_label = "—"
        flags_text = " · ".join(reasons) or await render_text(
            session, "receipt_flag_clear", language, html=False
        )
        risk = await render_text(
            session,
            "payment_review_risk",
            language,
            {
                "score": str(receipt.risk_score),
                "amount": escape(observed_label),
                "card": escape(last4)
                if isinstance(last4, str) and len(last4) == 4 and last4.isdecimal()
                else "—",
                "flags": escape(clip_text(flags_text, 220)),
            },
            html=False,
        )
        combined = f"{caption}\n\n{risk}"
        caption = combined if len(combined.encode("utf-16-le")) <= 2048 else caption
    if keyboard is None:
        rows = []
        for command, key in (("a", "payment_review_approve"), ("r", "payment_review_reject")):
            label = await render_text(session, key, language, html=False)
            signed = signer.sign(
                "p",
                f"{command}:{compact_id(payment.id)}",
                bot_id=bot.id,
                chat_id=telegram_id,
                user_id=telegram_id,
            )
            rows.append([InlineKeyboardButton(text=clip_text(label, 64), callback_data=signed)])
        keyboard = InlineKeyboardMarkup(inline_keyboard=rows)
    return (
        BufferedInputFile(cipher.unseal(image), filename="receipt.jpg"),
        clip_text(
            caption,
            1024,
        ),
        keyboard,
    )


class PaymentDelivery:
    def __init__(self, bot: Bot, signer: CallbackSigner, cipher: SecretBox) -> None:
        self.bot = bot
        self.signer = signer
        self.cipher = cipher

    async def review(self, session: AsyncSession, job: Job) -> None:
        admin = await session.get(Admin, payload_id(job, "admin_id"))
        if admin is None or admin.telegram_id is None or admin.status != "active":
            return
        try:
            await send_review(
                session,
                self.bot,
                self.signer,
                self.cipher,
                admin.telegram_id,
                payload_id(job, "payment_id"),
            )
        except AuthorizationError:
            return

    async def notice(self, session: AsyncSession, job: Job) -> None:
        status = job.payload.get("status")
        if status == "wallet_mismatch":
            chat_id = job.payload.get("chat_id")
            store = SettingsStore()
            chat_ids = await store.get(session, defaults.ALERT_CHAT_IDS)
            if type(chat_id) is int and chat_id in chat_ids:
                alert_language = await store.get(session, defaults.DEFAULT_LANGUAGE)
                message = await render_text(
                    session,
                    "wallet_mismatch_notice",
                    alert_language,
                    {"count": payload_id(job, "count")},
                    html=False,
                )
                await self.bot.send_message(chat_id, message, parse_mode=None)
            return
        payment = await session.get(Payment, payload_id(job, "payment_id"))
        if (
            payment is None
            or status not in ("approved", "auto_approved", "rejected", "expired")
            or payment.status != status
        ):
            return
        user = await session.get(User, payment.user_id)
        if user is None or user.status != "active":
            return
        language: defaults.Language = "en" if user.lang == "en" else "fa"
        label = await render_text(session, "currency_rial", language, html=False)
        reason = payment.decision_reason or "other"
        if reason not in tuple(checkout.Rejection):
            reason = "other"
        message = await render_text(
            session,
            f"payment_notice_{'approved' if status == 'auto_approved' else status}",
            language,
            {
                "id": payment.id,
                "amount": format_money(
                    payment.unique_amount or payment.amount, "rial", label=label
                ),
                "reason": await render_text(
                    session, f"payment_reason_{reason}", language, html=False
                ),
            },
            html=False,
        )
        markup = None
        order_id = payment.order_id or payment.resume_order_id
        if order_id is not None:
            order = await session.get(Order, order_id)
            if order is not None and order.user_id == user.id:
                button = await render_text(session, "payment_resume_order", language, html=False)
                callback = self.signer.sign(
                    "c",
                    f"o:{compact_id(order.id)}",
                    bot_id=self.bot.id,
                    chat_id=user.telegram_id,
                    user_id=user.telegram_id,
                )
                markup = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text=clip_text(button, 64), callback_data=callback
                            ),
                        ]
                    ]
                )
        await self.bot.send_message(user.telegram_id, message, parse_mode=None, reply_markup=markup)
