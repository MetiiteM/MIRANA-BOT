from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import CallbackSigner
from app.bot.service_media import compact_id, gibibytes, jalali_date, qr_photo
from app.core.config import Settings
from app.core.errors import CommerceError
from app.core.security import SecretBox
from app.models import Job, Service, User
from app.services import defaults, subscriptions
from app.services.bot_content import clip_text, render_text
from app.services.provisioning import payload_id
from app.services.settings import SettingsStore


class TelegramDelivery:
    def __init__(self, bot: Bot, settings: Settings, cipher: SecretBox) -> None:
        self.bot = bot
        self.signer = CallbackSigner(settings)
        self.cipher = cipher

    async def send(self, session: AsyncSession, job: Job) -> None:
        chat_id = job.payload.get("chat_id")
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or not chat_id:
            raise CommerceError("The notification has no recipient.")
        kind = job.payload.get("kind")
        if kind == "admin":
            language = await SettingsStore().get(session, defaults.DEFAULT_LANGUAGE)
            message = await render_text(
                session,
                "notice_admin",
                language,
                {
                    "order": payload_id(job, "order_id") if job.payload.get("order_id") else "—",
                    "job": payload_id(job, "source_job_id"),
                },
                html=False,
            )
            await self.bot.send_message(chat_id, message, parse_mode=None)
            return
        if kind not in (
            "ready",
            "adjusted",
            "deleted",
            "expiry",
            "traffic",
            "failed",
            "delete_failed",
        ):
            raise CommerceError("The notification has no supported type.")
        service = await session.get(Service, payload_id(job, "service_id"))
        user = await session.get(User, service.user_id) if service is not None else None
        if (
            service is None
            or user is None
            or user.telegram_id != chat_id
            or user.status != "active"
        ):
            return
        if service.status == "deleted" and kind != "deleted":
            return
        language = "en" if user.lang == "en" else "fa"
        total = await render_text(
            session,
            "unlimited" if service.traffic_total is None else "quantity_gib",
            language,
            {"amount": gibibytes(service.traffic_total or 0)},
            html=False,
        )
        used = await render_text(
            session,
            "quantity_gib",
            language,
            {"amount": gibibytes(service.traffic_used_cached)},
            html=False,
        )
        message = await render_text(
            session,
            f"notice_{kind}",
            language,
            {
                "id": service.id,
                "order": payload_id(job, "order_id") if job.payload.get("order_id") else "—",
                "expires": jalali_date(service.expires_at) if service.expires_at else "—",
                "used": used,
                "total": total,
            },
            html=False,
        )
        if kind in {"expiry", "traffic"} and service.source != "external":
            label = await render_text(session, "operation_renew", language, html=False)
            signed = self.signer.sign(
                "c",
                f"r:{compact_id(service.id)}:{compact_id(job.id)}",
                bot_id=self.bot.id,
                chat_id=chat_id,
                user_id=chat_id,
            )
            markup = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=clip_text(label, 64),
                            callback_data=signed,
                        )
                    ]
                ]
            )
            await self.bot.send_message(chat_id, message, reply_markup=markup, parse_mode=None)
            return
        url = None
        if kind == "ready":
            use_panel = await subscriptions.use_panel_subscription(session)
            display_name = subscriptions.display_name(service, self.cipher, use_panel)
            if display_name:
                name = await render_text(
                    session,
                    "config_name_display",
                    language,
                    {"name": display_name},
                    html=False,
                )
                message = f"{name}\n{message}"
            mode = await subscriptions.link_delivery(session, service)
            url = await subscriptions.delivery_url(
                session, service, self.cipher, use_panel and mode == "subscription"
            )
            url = await subscriptions.connection_link(service, self.cipher, mode, url, display_name)
            if mode == "config" and url is None:
                unavailable = await render_text(session, "config_unavailable", language, html=False)
                message = f"{message}\n\n{unavailable}"
        if url:
            guide = await render_text(session, "connection_guide", language, html=False)
            caption = f"{clip_text(message, 160)}\n{url}\n\n{guide}"
            guide_label = await render_text(session, "guide_open", language, html=False)
            guide_action = self.signer.sign(
                "c", "g:0", bot_id=self.bot.id, chat_id=chat_id, user_id=chat_id
            )
            markup = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=clip_text(guide_label, 64), callback_data=guide_action
                        )
                    ]
                ]
            )
            if len(caption.encode("utf-16-le")) <= 2048:
                await self.bot.send_photo(
                    chat_id,
                    await qr_photo(url),
                    caption=caption,
                    parse_mode=None,
                    reply_markup=markup,
                )
            else:
                await self.bot.send_message(chat_id, caption, parse_mode=None, reply_markup=markup)
        else:
            await self.bot.send_message(chat_id, message, parse_mode=None)
