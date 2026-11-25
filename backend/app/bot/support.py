from dataclasses import dataclass

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.views import BotContext, BotViews
from app.core.errors import AppError, InvalidOperation
from app.models import Job, Ticket, TicketMessage, User
from app.services import audit, defaults, support
from app.services.bot_content import clip_text, render_text
from app.services.bot_users import language_code
from app.services.provisioning import payload_id
from app.services.settings import SettingsStore


class SupportInput(StatesGroup):
    waiting = State()


@dataclass(slots=True)
class SupportView:
    message: Message
    ctx: BotContext
    views: BotViews
    state: FSMContext

    async def button(self, key: str, route: str, **values: str | int) -> list[InlineKeyboardButton]:
        caption = await self.views.texts.render(key, self.ctx.user.language, values, html=False)
        return [
            InlineKeyboardButton(
                text=clip_text(caption, 64),
                callback_data=self.views.sign(self.message, self.ctx, "s", route),
            )
        ]

    async def label(self, key: str) -> str:
        return await self.views.texts.render(key, self.ctx.user.language, html=False)

    async def home(self, offset: int = 0) -> None:
        await self.state.clear()
        async with self.views.sessions() as db:
            user = await support.telegram_user(db, self.ctx.user.telegram_id)
            tickets = list(
                await db.scalars(
                    select(Ticket)
                    .where(Ticket.user_id == user.id)
                    .order_by(Ticket.updated_at.desc(), Ticket.id.desc())
                    .offset(offset)
                    .limit(8)
                )
            )
        rows = [await self.button("support_new", "n")]
        for ticket in tickets[:7]:
            rows.append(
                await self.button(
                    "support_ticket",
                    f"v:{ticket.id}",
                    id=ticket.id,
                    status=await self.label(f"support_{ticket.status}"),
                )
            )
        if offset:
            rows.append(await self.button("previous_page", f"l:{offset - 7}"))
        if len(tickets) > 7:
            rows.append(await self.button("next_page", f"l:{offset + 7}"))
        rows.append(await self.views.back_button(self.message, self.ctx))
        await self.views.send(self.message, self.ctx, "support_home", rows=rows)

    async def thread(self, ticket_id: int, before: int | None = None) -> None:
        await self.state.clear()
        async with self.views.sessions() as db:
            user = await support.telegram_user(db, self.ctx.user.telegram_id)
            ticket = await support.get_ticket(db, ticket_id, user.id)
            query = select(TicketMessage).where(TicketMessage.ticket_id == ticket_id)
            if before is not None:
                query = query.where(TicketMessage.id < before)
            messages = list(await db.scalars(query.order_by(TicketMessage.id.desc()).limit(2)))
        if not messages:
            raise InvalidOperation("Message not found.")
        item = messages[0]
        rows: list[list[InlineKeyboardButton]] = []
        if ticket.status == "open":
            rows.append(await self.button("support_reply", f"r:{ticket.id}"))
        if len(messages) > 1:
            rows.append(await self.button("support_older", f"v:{ticket.id}:{item.id}"))
        if before is not None:
            rows.append(await self.button("support_latest", f"v:{ticket.id}"))
        rows.append(await self.button("support_list", "l:0"))
        await self.views.send(
            self.message,
            self.ctx,
            "support_thread",
            {
                "id": ticket.id,
                "status": await self.label(f"support_{ticket.status}"),
                "author": await self.label(
                    "support_agent" if item.admin_id is not None else "support_you"
                ),
                "body": item.body,
            },
            rows,
        )

    async def compose(self, ticket_id: int | None = None) -> None:
        if ticket_id is not None:
            async with self.views.sessions() as db:
                user = await support.telegram_user(db, self.ctx.user.telegram_id)
                ticket = await support.get_ticket(db, ticket_id, user.id)
                if ticket.status != "open":
                    raise InvalidOperation("This ticket is closed.")
        await self.state.set_state(SupportInput.waiting)
        await self.state.set_data({"ticket": ticket_id})
        await self.views.send(
            self.message,
            self.ctx,
            "support_write",
            rows=[await self.button("back", f"v:{ticket_id}" if ticket_id else "l:0")],
        )

    async def submit(self) -> None:
        try:
            value = support.message_body(self.message.text or "")
        except InvalidOperation:
            await self.views.send(self.message, self.ctx, "support_invalid")
            return
        raw = (await self.state.get_data()).get("ticket")
        ticket_id = raw if type(raw) is int and raw > 0 else None
        try:
            async with self.views.sessions.begin() as db:
                user = await support.telegram_user(db, self.ctx.user.telegram_id)
                item = await support.post(
                    db,
                    body=value,
                    ticket_id=ticket_id,
                    actor=audit.Actor("user", user.id),
                    request_key=f"telegram-{self.message.message_id}",
                )
        except AppError:
            await self.state.clear()
            await self.views.send(
                self.message,
                self.ctx,
                "unavailable",
                rows=[await self.button("support_list", "l:0")],
            )
            return
        await self.state.clear()
        await self.views.send(
            self.message,
            self.ctx,
            "support_saved",
            {"id": item.ticket_id},
            [
                await self.button("support_latest", f"v:{item.ticket_id}"),
                await self.button("support_list", "l:0"),
            ],
        )

    async def callback(self, value: str) -> None:
        parts = value.split(":")
        try:
            match parts:
                case ["n"]:
                    await self.compose()
                case ["l", offset]:
                    await self.home(int(offset))
                case ["v", ticket_id]:
                    await self.thread(int(ticket_id))
                case ["v", ticket_id, previous]:
                    await self.thread(int(ticket_id), int(previous))
                case ["r", ticket_id]:
                    await self.compose(int(ticket_id))
                case _:
                    raise InvalidOperation("Unknown support action.")
        except (AppError, ValueError):
            await self.views.send(
                self.message,
                self.ctx,
                "unavailable",
                rows=[await self.button("support_list", "l:0")],
            )


async def send_reply(bot: Bot, db: AsyncSession, job: Job) -> None:
    item = await db.get(TicketMessage, payload_id(job, "message_id"))
    if item is None or item.admin_id is None:
        return
    ticket = await db.get(Ticket, item.ticket_id)
    user = await db.get(User, ticket.user_id) if ticket is not None else None
    if user is None or user.status != "active" or ticket is None:
        return
    language = language_code(user.lang)
    text = await render_text(
        db, "support_notice", language, {"id": ticket.id, "body": item.body}, html=False
    )
    await bot.send_message(user.telegram_id, text, parse_mode=None)


async def send_alert(bot: Bot, db: AsyncSession, job: Job) -> None:
    key, chat_id, panel_id = (job.payload.get(name) for name in ("key", "chat_id", "panel_id"))
    if (
        not isinstance(key, str)
        or key
        not in {"ops_panel_down", "ops_panel_up", "ops_maintenance_on", "ops_maintenance_off"}
        or type(chat_id) is not int
        or type(panel_id) is not int
    ):
        raise InvalidOperation("Invalid operations alert.")
    language = await SettingsStore().get(db, defaults.DEFAULT_LANGUAGE)
    text = await render_text(db, str(key), language, {"panel": panel_id}, html=False)
    await bot.send_message(chat_id, text, parse_mode=None)
