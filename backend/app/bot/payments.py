from collections.abc import Buffer, Mapping
from io import BytesIO
from secrets import token_urlsafe

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, Message
from sqlalchemy import func, or_, select

from app.bot.payment_delivery import send_review
from app.bot.service_media import compact_id, jalali_date, jalali_time
from app.bot.views import BotContext, BotViews, ButtonStyle
from app.core.errors import (
    AppError,
    InsufficientFunds,
    PaymentError,
    ReceiptError,
    WalletQuoteChanged,
)
from app.core.money import format_money
from app.models import Order, Payment, Receipt, WalletEntry
from app.payments.card_to_card import KEY, REVIEW_STATES
from app.payments.receipts import MAX_UPLOAD_BYTES, sanitize
from app.services import catalog, checkout, defaults, ledger, payment_admins
from app.services.bot_content import clip_text
from app.services.receipt_abuse import ReceiptRestricted
from app.services.settings import SettingsStore

_PAGE = 7
_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "application/octet-stream"}


class ReceiptInput(StatesGroup):
    waiting = State()


def payment_button(
    message: Message,
    ctx: BotContext,
    views: BotViews,
    label: str,
    value: str,
    *,
    style: ButtonStyle | None = None,
) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=clip_text(label, 64),
        callback_data=views.sign(message, ctx, "p", value),
        style=style,
    )


def _number(source: str, *, zero: bool = False) -> int:
    number = int(source, 36)
    if not int(not zero) <= number < 2**63:
        raise ValueError("Invalid payment argument.")
    return number


class _BoundedBuffer(BytesIO):
    def write(self, buffer: Buffer, /) -> int:
        if self.tell() + memoryview(buffer).nbytes > MAX_UPLOAD_BYTES:
            raise ReceiptError("The receipt is too large.")
        return super().write(buffer)


async def _download(message: Message, bot: Bot) -> bytes:
    media = message.photo[-1] if message.photo else message.document
    if (
        media is None
        or media.file_size is not None
        and media.file_size > MAX_UPLOAD_BYTES
        or message.document is not None
        and message.document.mime_type not in _MIME_TYPES
    ):
        raise ReceiptError("The receipt image is not supported.")
    with _BoundedBuffer() as target:
        await bot.download(media.file_id, destination=target, timeout=15)
        return target.getvalue()


async def accept_receipt(
    message: Message, ctx: BotContext, views: BotViews, state: FSMContext
) -> None:
    payment_id = (await state.get_data()).get("payment_id")
    if type(payment_id) is not int or message.bot is None:
        await state.clear()
        await views.send(message, ctx, "unavailable")
        return
    try:
        image = await sanitize(await _download(message, message.bot))
        async with views.sessions.begin() as session:
            await checkout.submit_receipt(
                session, ctx.user.telegram_id, payment_id, image, views.cipher
            )
    except (AppError, TelegramAPIError, OSError, TimeoutError):
        await views.send(message, ctx, "payment_receipt_invalid")
        return
    await state.clear()
    await views.send(message, ctx, "payment_waiting_review", {"id": payment_id})


class PaymentView:
    def __init__(
        self, message: Message, ctx: BotContext, views: BotViews, state: FSMContext
    ) -> None:
        self.message, self.ctx, self.views, self.state = message, ctx, views, state
        self.telegram_id = ctx.user.telegram_id

    async def text(self, key: str, values: Mapping[str, str | int] | None = None) -> str:
        return await self.views.texts.render(key, self.ctx.user.language, values, html=False)

    def button(
        self,
        label: str,
        value: str,
        *,
        style: ButtonStyle | None = None,
    ) -> InlineKeyboardButton:
        return payment_button(self.message, self.ctx, self.views, label, value, style=style)

    async def action(
        self,
        key: str,
        value: str,
        *,
        style: ButtonStyle | None = None,
    ) -> list[InlineKeyboardButton]:
        return [self.button(await self.text(key), value, style=style)]

    async def send(
        self,
        key: str,
        values: Mapping[str, str | int] | None = None,
        rows: list[list[InlineKeyboardButton]] | None = None,
    ) -> None:
        await self.views.send(self.message, self.ctx, key, values, rows)

    async def currency(self, amount: int, unit: defaults.Currency = "rial") -> str:
        return format_money(amount, unit, label=await self.text(f"currency_{unit}"))

    async def wallet(self) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            amount = await ledger.balance(session, user.id)
            currency = await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
        await self.send(
            "wallet_summary",
            {"amount": await self.currency(amount, currency)},
            [
                await self.action("wallet_topup", "t", style="primary"),
                await self.action("wallet_history", "v:0"),
                await self.action("payment_open", "l:0"),
                await self.views.back_button(self.message, self.ctx),
            ],
        )

    async def choices(self, resume_order_id: int | None = None) -> None:
        async with self.views.sessions() as session:
            store = SettingsStore()
            amounts = await store.get(session, defaults.TOPUP_PRESETS)
            currency = await store.get(session, defaults.CURRENCY_DISPLAY)
            if resume_order_id is not None:
                user = await catalog.user_for(session, self.telegram_id)
                order = await session.get(Order, resume_order_id)
                if order is None or order.user_id != user.id:
                    raise PaymentError("The order was not found.")
        suffix = f":{compact_id(resume_order_id)}" if resume_order_id is not None else ""
        rows = [
            [
                self.button(
                    await self.currency(amount, currency),
                    f"u:{compact_id(amount)}:{token_urlsafe(6)}{suffix}",
                )
            ]
            for amount in sorted(set(amounts))
        ]
        back = (
            await self.order_back(resume_order_id)
            if resume_order_id is not None
            else await self.action("back", "h")
        )
        await self.send("topup_amount", rows=[*rows, back])

    async def page_rows(
        self, page: int, more: bool, command: str
    ) -> list[list[InlineKeyboardButton]]:
        row = []
        if page:
            row.extend(await self.action("previous_page", f"{command}:{compact_id(page - 1)}"))
        if more:
            row.extend(await self.action("next_page", f"{command}:{compact_id(page + 1)}"))
        back = await self.action("back", "h")
        return [row, back] if row else [back]

    async def history(self, page: int) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            currency = await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
            items = list(
                await session.scalars(
                    select(WalletEntry)
                    .where(WalletEntry.user_id == user.id)
                    .order_by(WalletEntry.id.desc())
                    .offset(page * _PAGE)
                    .limit(_PAGE + 1)
                )
            )
        rows = await self.page_rows(page, len(items) > _PAGE, "v")
        if not items:
            await self.send("wallet_history_empty", rows=rows)
            return
        details = []
        for entry in items[:_PAGE]:
            reason = entry.reason if entry.reason in {"topup", "purchase", "refund"} else "other"
            details.append(
                await self.text(
                    "wallet_entry",
                    {
                        "date": jalali_date(entry.created_at),
                        "reason": await self.text(f"wallet_reason_{reason}"),
                        "amount": await self.currency(entry.delta, currency),
                        "balance": await self.currency(entry.balance_after, currency),
                    },
                )
            )
        await self.send("wallet_history_list", {"entries": "\n\n".join(details)}, rows)

    async def pending(self, page: int) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            items = list(
                await session.scalars(
                    select(Payment)
                    .where(
                        Payment.user_id == user.id,
                        Payment.provider == KEY,
                        Payment.status == "pending",
                        Payment.expires_at > func.clock_timestamp(),
                    )
                    .order_by(Payment.id.desc())
                    .offset(page * _PAGE)
                    .limit(_PAGE + 1)
                )
            )
        rows = []
        for item in items[:_PAGE]:
            label = await self.text(
                "payment_item",
                {"id": item.id, "amount": await self.currency(item.unique_amount or item.amount)},
            )
            rows.append([self.button(label, f"i:{compact_id(item.id)}")])
        rows.extend(await self.page_rows(page, len(items) > _PAGE, "l"))
        await self.send("payment_open" if items else "payment_open_empty", rows=rows)

    async def show_instructions(self, payment_id: int) -> None:
        async with self.views.sessions() as session:
            info = await checkout.instructions(
                session, self.telegram_id, payment_id, self.views.cipher
            )
        await self.state.set_data({"payment_id": payment_id})
        await self.state.set_state(ReceiptInput.waiting)
        return_order = info.order_id or info.resume_order_id
        back = (
            await self.order_back(return_order)
            if return_order is not None
            else await self.action("back", "l:0")
        )
        await self.send(
            "payment_instructions",
            {
                "id": payment_id,
                "card": info.number.get_secret_value(),
                "holder": info.holder,
                "bank": info.bank,
                "deadline": jalali_time(info.expires_at),
                "amount": await self.currency(info.amount),
                "toman": await self.currency(info.amount, "toman"),
            },
            [back],
        )

    async def begin_payment(
        self, command: str, target: int, key: str, *, resume_order_id: int | None = None
    ) -> None:
        async with self.views.sessions.begin() as session:
            if command == "u":
                payment = await checkout.topup(
                    session,
                    self.telegram_id,
                    target,
                    key,
                    self.views.cipher,
                    resume_order_id=resume_order_id,
                )
            else:
                payment = await checkout.bank_order(
                    session, self.telegram_id, target, key, self.views.cipher
                )
        if payment.status in REVIEW_STATES:
            await self.send("payment_waiting_review", {"id": payment.id})
        else:
            await self.show_instructions(payment.id)

    async def confirm_wallet(self, order_id: int) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            order = await session.scalar(
                select(Order).where(
                    Order.id == order_id,
                    Order.user_id == user.id,
                    Order.status == "awaiting_payment",
                    or_(Order.expires_at.is_(None), Order.expires_at > func.now()),
                )
            )
            if order is None:
                raise PaymentError("The order cannot be paid now.")
            balance = await ledger.balance(session, user.id)
            currency = await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
        remainder = balance - order.final_amount
        amounts = {
            "balance": await self.currency(balance, currency),
            "result": await self.currency(abs(remainder), currency),
        }
        if remainder < 0:
            await self.send(
                "wallet_confirm_short",
                {**amounts, "amount": await self.currency(order.final_amount, currency)},
                [
                    await self.action("wallet_topup", f"t:{compact_id(order.id)}", style="primary"),
                    await self.order_back(order.id),
                ],
            )
            return
        summary = await self.text(
            "wallet_confirm",
            {"order": order.id, "amount": await self.currency(order.final_amount, currency)},
        )
        await self.send(
            "wallet_confirm_funded",
            {**amounts, "summary": summary},
            [
                await self.action(
                    "confirm",
                    f"p:{compact_id(order.id)}:{compact_id(order.final_amount)}",
                    style="success",
                ),
                await self.order_back(order.id),
            ],
        )

    async def order_back(self, order_id: int) -> list[InlineKeyboardButton]:
        return [
            InlineKeyboardButton(
                text=clip_text(await self.text("back"), 64),
                callback_data=self.views.sign(
                    self.message, self.ctx, "c", f"o:{compact_id(order_id)}"
                ),
            )
        ]

    async def review_action(self, command: str, payment_id: int, reason: str | None) -> None:
        if command in {"y", "n"}:
            async with self.views.sessions.begin() as session:
                payment = await checkout.decide(
                    session,
                    self.telegram_id,
                    payment_id,
                    rejection=checkout.Rejection(reason or "") if command == "n" else None,
                )
            await self.send(
                "payment_review_result",
                {
                    "id": payment.id,
                    "status": await self.text(f"payment_state_{payment.status}"),
                },
                [await self.action("back", "k:0")],
            )
            return
        async with self.views.sessions() as session:
            await payment_admins.reviewer(session, self.telegram_id)
            reviewed = await session.get(Payment, payment_id)
        if reviewed is None or reviewed.status not in REVIEW_STATES or reviewed.provider != KEY:
            raise PaymentError("The payment is unavailable for review.")
        ref = compact_id(payment_id)
        if command == "a":
            await self.send(
                "payment_review_confirm",
                {
                    "id": payment_id,
                    "amount": await self.currency(reviewed.unique_amount or reviewed.amount),
                },
                [await self.action("confirm", f"y:{ref}"), await self.action("back", "k:0")],
            )
        else:
            await self.send(
                "payment_review_reason",
                rows=[
                    await self.action(f"payment_reason_{item}", f"n:{ref}:{item}")
                    for item in checkout.Rejection
                ]
                + [await self.action("back", "k:0")],
            )

    async def review_queue(self, page: int = 0) -> None:
        async with self.views.sessions() as session:
            await payment_admins.reviewer(session, self.telegram_id)
            mode = await SettingsStore().get(session, defaults.REVIEW_MODE)
            risk = func.max(Receipt.risk_score)
            query = (
                select(Payment, risk)
                .outerjoin(Receipt, Receipt.payment_id == Payment.id)
                .where(Payment.provider == KEY, Payment.status.in_(REVIEW_STATES))
                .group_by(Payment.id)
            )
            if mode != "manual":
                query = query.order_by(risk.desc().nulls_last())
            items = (
                await session.execute(
                    query.order_by(Payment.id).offset(page * _PAGE).limit(_PAGE + 1)
                )
            ).all()
        rows = []
        for item, score in items[:_PAGE]:
            label = await self.text(
                "payment_item",
                {"id": item.id, "amount": await self.currency(item.unique_amount or item.amount)},
            )
            if score is not None and mode != "manual":
                label = await self.text("payment_review_risk_item", {"item": label, "score": score})
            rows.append([self.button(label, f"e:{compact_id(item.id)}")])
        pages = await self.page_rows(page, len(items) > _PAGE, "k")
        await self.send(
            "payment_review_queue" if items else "payment_review_empty", rows=[*rows, *pages[:-1]]
        )

    async def callback(self, value: str) -> None:
        command, *args = value.split(":")
        try:
            if command == "h" and not args:
                await self.wallet()
            elif command == "t" and len(args) <= 1:
                await self.choices(_number(args[0]) if args else None)
            elif command == "v" and len(args) == 1:
                await self.history(_number(args[0], zero=True))
            elif command == "l" and len(args) == 1:
                await self.pending(_number(args[0], zero=True))
            elif command in {"u", "b"} and (len(args) == 2 or command == "u" and len(args) == 3):
                await self.begin_payment(
                    command,
                    _number(args[0]),
                    f"bot-payment:{self.telegram_id}:{value}",
                    resume_order_id=_number(args[2]) if len(args) == 3 else None,
                )
            elif command == "i" and len(args) == 1:
                await self.show_instructions(_number(args[0]))
            elif command == "w" and len(args) == 1:
                await self.confirm_wallet(_number(args[0]))
            elif command == "p" and len(args) == 1:
                await self.confirm_wallet(_number(args[0]))
            elif command == "p" and len(args) == 2:
                async with self.views.sessions.begin() as session:
                    order = await checkout.pay_wallet(
                        session,
                        self.telegram_id,
                        _number(args[0]),
                        expected_amount=_number(args[1], zero=True),
                    )
                await self.send("wallet_pay_done", {"order": order.id})
            elif command in {"a", "r", "y"} and len(args) == 1:
                await self.review_action(command, _number(args[0]), None)
            elif command == "n" and len(args) == 2:
                await self.review_action(command, _number(args[0]), args[1])
            elif command == "k" and len(args) == 1:
                await self.review_queue(_number(args[0], zero=True))
            elif command == "e" and len(args) == 1 and self.message.bot is not None:
                async with self.views.sessions() as session:
                    sent = await send_review(
                        session,
                        self.message.bot,
                        self.views.signer,
                        self.views.cipher,
                        self.telegram_id,
                        _number(args[0]),
                    )
                if not sent:
                    await self.send("unavailable")
            else:
                await self.send("unavailable")
        except (InsufficientFunds, WalletQuoteChanged):
            if command == "p" and args:
                try:
                    await self.confirm_wallet(_number(args[0]))
                    return
                except (PaymentError, ValueError):
                    pass
            await self.send("unavailable")
        except ReceiptRestricted:
            await self.send("payment_receipt_restricted")
        except (AppError, ValueError):
            await self.send("unavailable")
