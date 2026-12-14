from html import escape

from aiogram import Bot
from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import func, select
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
        mode = None
        display_name = None
        details = None
        is_first = False
        if kind == "ready":
            store = SettingsStore()
            use_panel = await subscriptions.use_panel_subscription(session)
            display_name = subscriptions.display_name(service, self.cipher, use_panel)
            mode = await subscriptions.link_delivery(session, service)
            stats_mode = await store.get(session, defaults.CONFIG_STATS_MODE)
            url = await subscriptions.delivery_url(
                session, service, self.cipher, use_panel and mode == "subscription"
            )
            url = await subscriptions.connection_link(
                service,
                self.cipher,
                mode,
                url,
                display_name,
                stats_mode=stats_mode,
                language=language,
            )
            service_count = (
                await session.scalar(
                    select(func.count(Service.id)).where(Service.user_id == user.id)
                )
                or 0
            )
            is_first = service_count <= 1
            plan_raw = service.plan_snapshot.get("name")
            if isinstance(plan_raw, str) and plan_raw.strip():
                plan_label = plan_raw
            else:
                plan_label = await render_text(session, "subscription", language, html=False)
            location_raw = service.plan_snapshot.get("location")
            location_label = str(location_raw).strip() if location_raw else "—"
            if service.expires_at is not None:
                expires_label = jalali_date(service.expires_at)
            elif service.plan_snapshot.get("starts_on_first_use"):
                expires_label = await render_text(
                    session, "service_link_first_use", language, html=False
                )
            else:
                expires_label = await render_text(session, "unlimited", language, html=False)
            details = await render_text(
                session,
                "delivery_details",
                language,
                {
                    "plan": plan_label,
                    "location": location_label,
                    "quota": total,
                    "expires": expires_label,
                },
                html=True,
            )
            if mode == "subscription" and stats_mode != "off":
                stats = await render_text(
                    session,
                    "subscription_stats",
                    language,
                    {"stats": subscriptions.format_stats_text(service, language)},
                    html=True,
                )
                separator = {"inline": " · ", "separate": "\n\n", "both": "\n"}[stats_mode]
                details = f"{details}{separator}{stats}"
            if mode == "config" and url is None:
                unavailable = await render_text(session, "config_unavailable", language, html=False)
                message = f"{message}\n\n{unavailable}"
        if url:
            headline = escape(message)
            header_lines = [f"<b>{headline}</b>"]
            if is_first:
                header_lines.append(
                    await render_text(session, "delivery_first_welcome", language, html=True)
                )
            meta_lines: list[str] = []
            if display_name:
                meta_lines.append(
                    await render_text(
                        session,
                        "config_name_display",
                        language,
                        {"name": display_name},
                        html=True,
                    )
                )
            if details:
                meta_lines.append(details)
            guide = await render_text(session, "connection_guide", language, html=True)
            blocks = ["\n".join(header_lines)]
            if meta_lines:
                blocks.append("\n".join(meta_lines))
            blocks.append(f"<code>{escape(url, quote=False)}</code>")
            blocks.append(guide)
            caption = "\n\n".join(blocks)
            rows: list[list[InlineKeyboardButton]] = []
            qr_target = subscriptions.connectable_url(url)
            copy_target = (
                url
                if len(url.encode("utf-16-le")) <= 512
                else (qr_target if len(qr_target.encode("utf-16-le")) <= 512 else "")
            )
            if copy_target:
                copy_key = "copy_config" if mode == "config" else "copy_subscription"
                copy_label = await render_text(session, copy_key, language, html=False)
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=clip_text(copy_label, 64),
                            copy_text=CopyTextButton(text=copy_target),
                            style="primary",
                        )
                    ]
                )
            open_label = await render_text(session, "open_service", language, html=False)
            guide_label = await render_text(session, "guide_open", language, html=False)
            open_action = self.signer.sign(
                "c",
                f"s:{compact_id(service.id)}:0",
                bot_id=self.bot.id,
                chat_id=chat_id,
                user_id=chat_id,
            )
            guide_action = self.signer.sign(
                "c", "g:0", bot_id=self.bot.id, chat_id=chat_id, user_id=chat_id
            )
            rows.append(
                [
                    InlineKeyboardButton(text=clip_text(open_label, 64), callback_data=open_action),
                    InlineKeyboardButton(
                        text=clip_text(guide_label, 64), callback_data=guide_action
                    ),
                ]
            )
            markup = InlineKeyboardMarkup(inline_keyboard=rows)
            if len(caption.encode("utf-16-le")) <= 2048:
                await self.bot.send_photo(
                    chat_id,
                    await qr_photo(qr_target),
                    caption=caption,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
            else:
                await self.bot.send_message(
                    chat_id, caption, parse_mode="HTML", reply_markup=markup
                )
        elif kind == "ready":
            header = f"<b>{escape(message)}</b>"
            if display_name:
                name_line = await render_text(
                    session,
                    "config_name_display",
                    language,
                    {"name": display_name},
                    html=True,
                )
                header = f"{header}\n\n{name_line}"
            if details:
                header = f"{header}\n{details}"
            await self.bot.send_message(chat_id, header, parse_mode="HTML")
        else:
            await self.bot.send_message(chat_id, message, parse_mode=None)
