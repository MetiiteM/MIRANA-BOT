from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from secrets import token_urlsafe

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

from app.bot.payments import payment_button
from app.bot.service_media import (
    compact_id,
    gibibytes,
    jalali_date,
    qr_photo,
    service_indicator,
    usage_bar,
)
from app.bot.views import BotContext, BotViews, ButtonStyle
from app.core.errors import CommerceError
from app.core.money import format_money
from app.models import Order, Service
from app.services import catalog, defaults, orders, referrals, subscriptions
from app.services.bot_content import clip_text
from app.services.settings import SettingsStore

_PAGE = 8
_OTHER_FAMILY = "other"
_PLAN_BUTTON_TEXT = {
    "name": "plan_choice_name",
    "details": "plan_choice_details",
    "both": "plan_choice",
}
_KINDS = {
    "r": orders.OrderKind.RENEW,
    "g": orders.OrderKind.ADD_TRAFFIC,
    "a": orders.OrderKind.ADD_DAYS,
}


def _id(value: str) -> int:
    result = int(value, 36)
    if not 1 <= result < 2**63:
        raise ValueError("Invalid ID.")
    return result


class CommerceView:
    def __init__(self, message: Message, ctx: BotContext, views: BotViews) -> None:
        self.message = message
        self.ctx = ctx
        self.views = views
        self.telegram_id = ctx.user.telegram_id

    async def text(self, key: str, values: Mapping[str, str | int] | None = None) -> str:
        return await self.views.texts.render(key, self.ctx.user.language, values, html=False)

    def button(
        self,
        label: str,
        command: str,
        *,
        style: ButtonStyle | None = None,
    ) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            text=clip_text(label, 64),
            callback_data=self.views.sign(self.message, self.ctx, "c", command),
            style=style,
        )

    async def action(
        self,
        key: str,
        command: str,
        *,
        style: ButtonStyle | None = None,
    ) -> list[InlineKeyboardButton]:
        return [self.button(await self.text(key), command, style=style)]

    async def send(
        self,
        key: str,
        values: Mapping[str, str | int] | None = None,
        rows: list[list[InlineKeyboardButton]] | None = None,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        await self.views.send(
            self.message, self.ctx, key, values, rows, edit_message_id=edit_message_id
        )

    async def page_rows(
        self, page: int, more: bool, command: Callable[[int], str]
    ) -> list[list[InlineKeyboardButton]]:
        row = []
        if page:
            row.extend(await self.action("previous_page", command(page - 1)))
        if more:
            row.extend(await self.action("next_page", command(page + 1)))
        return [row] if row else []

    async def price(self, amount: int, currency: defaults.Currency) -> str:
        return format_money(amount, currency, label=await self.text(f"currency_{currency}"))

    async def quota(self, value: int | None) -> str:
        return (
            await self.text("unlimited")
            if value is None
            else await self.text(
                "quantity_gib",
                {"amount": gibibytes(value)},
            )
        )

    async def plans(
        self, page: int = 0, *, plan_id: int | None = None, family_key: str | None = None
    ) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            store = SettingsStore()
            flags = await store.get(session, defaults.BOT_FEATURE_FLAGS)
            currency = await store.get(session, defaults.CURRENCY_DISPLAY)
            style = await store.get(session, defaults.PLAN_BUTTON_STYLE)
            families = await store.get(session, defaults.PLAN_FAMILIES)
            offers = await catalog.offers(session, user, flags=frozenset(flags), plan_id=plan_id)
            memberships = await catalog.family_by_plan(
                session, {offer.plan_id for offer in offers}, [family.key for family in families]
            )
        if families and plan_id is None:
            await self.family_plans(
                page, family_key, families, offers, memberships, currency, style
            )
            return
        if not offers:
            await self.send(
                "no_plans", rows=[await self.action("back", "b:0" if families else "h")]
            )
            return
        if plan_id is None:
            rows = await self.plan_rows(offers, page, currency, _PLAN_BUTTON_TEXT[style])
            await self.send("choose_plan", rows=rows)
            return
        items = offers[page * _PAGE : (page + 1) * _PAGE + 1]
        plan = compact_id(plan_id)
        rows = [
            [
                self.button(
                    offer.location, f"n:{plan}:{compact_id(offer.location_id)}:{token_urlsafe(6)}"
                )
            ]
            for offer in items[:_PAGE]
        ]
        rows.extend(
            await self.page_rows(page, len(items) > _PAGE, lambda index: f"p:{plan}:{index}")
        )
        family = memberships.get(plan_id, _OTHER_FAMILY)
        rows.append(await self.action("back", f"b:0:{family}" if families else "b:0"))
        await self.send(
            "choose_location",
            {
                "name": offers[0].name,
                "description": offers[0].description or "",
                "days": offers[0].days,
                "quota": await self.quota(offers[0].traffic_bytes),
                "price": await self.price(offers[0].price, currency),
            },
            rows,
        )

    async def plan_rows(
        self,
        offers: list[catalog.Offer],
        page: int,
        currency: defaults.Currency,
        template: str,
        family: str | None = None,
    ) -> list[list[InlineKeyboardButton]]:
        plans: dict[int, catalog.Offer] = {}
        for offer in offers:
            plans.setdefault(offer.plan_id, offer)
        items = list(plans.values())[page * _PAGE : (page + 1) * _PAGE + 1]
        rows = []
        for offer in items[:_PAGE]:
            label = await self.text(
                template,
                {
                    "name": clip_text(offer.name, 20 if template == "plan_choice" else 36),
                    "days": offer.days,
                    "quota": await self.quota(offer.traffic_bytes),
                    "price": await self.price(offer.price, currency),
                },
            )
            rows.append([self.button(label, f"p:{compact_id(offer.plan_id)}:0")])
        suffix = f":{family}" if family else ""
        rows.extend(
            await self.page_rows(page, len(items) > _PAGE, lambda index: f"b:{index}{suffix}")
        )
        rows.append(await self.action("back", "b:0" if family else "h"))
        return rows

    async def family_plans(
        self,
        page: int,
        family_key: str | None,
        families: list[defaults.PlanFamily],
        offers: list[catalog.Offer],
        memberships: dict[int, str],
        currency: defaults.Currency,
        style: defaults.PlanButtonStyle,
    ) -> None:
        selected = next((family for family in families if family.key == family_key), None)
        if family_key == _OTHER_FAMILY:
            uncategorized = [offer for offer in offers if offer.plan_id not in memberships]
            if uncategorized:
                rows = await self.plan_rows(
                    uncategorized, page, currency, _PLAN_BUTTON_TEXT[style], _OTHER_FAMILY
                )
                await self.send("choose_plan", rows=rows)
                return
        if selected is None:
            rows = [[self.button(family.title, f"b:0:{family.key}")] for family in families]
            if any(offer.plan_id not in memberships for offer in offers):
                rows.append(await self.action("plan_family_other", f"b:0:{_OTHER_FAMILY}"))
            rows.append(await self.action("back", "h"))
            await self.send("choose_plan_families", rows=rows)
            return
        matches = [offer for offer in offers if memberships.get(offer.plan_id) == selected.key]
        description = selected.description
        if self.ctx.user.language == "en" and selected.description_en:
            description = selected.description_en
        values: dict[str, str | int] = {"title": selected.title, "description": description}
        if not matches:
            await self.send("plan_family_empty", values, [await self.action("back", "b:0")])
            return
        durations = {offer.days for offer in matches}
        template = "plan_family_details" if len(durations) == 1 else "plan_family_mixed"
        values["days"] = matches[0].days
        buttons = "plan_family_choice" if len(durations) == 1 else "plan_choice_details"
        rows = await self.plan_rows(matches, page, currency, buttons, selected.key)
        await self.send(template, values, rows)

    async def quote(
        self, order: Order, currency: defaults.Currency, *, edit_message_id: int | None = None
    ) -> None:
        intent = orders.intent_for(order)
        offer = intent.offer
        quota = await self.quota(offer.traffic_bytes)
        values: dict[str, str | int] = {
            "id": order.id,
            "plan": offer.name,
            "location": offer.location,
            "days": offer.days,
            "quota": quota,
            "price": await self.price(order.final_amount, currency),
            "operation": await self.text(f"operation_{order.kind}"),
            "status": await self.text(f"order_status_{order.status}"),
        }
        key = f"quote_{order.kind}" if order.kind in {"add_days", "add_traffic"} else "order_quote"
        rows = []
        if order.service_id is not None and order.status in {"paid", "provisioning", "completed"}:
            rows.append(await self.action("service_link_open", f"s:{compact_id(order.service_id)}"))
        if order.status == "awaiting_payment" and not order.is_trial:
            ref = compact_id(order.id)
            for label, command in (
                ("pay_wallet", f"w:{ref}"),
                ("pay_card", f"b:{ref}:{token_urlsafe(6)}"),
            ):
                if label == "pay_card" and not order.final_amount:
                    continue
                button = payment_button(
                    self.message,
                    self.ctx,
                    self.views,
                    await self.text(label),
                    command,
                    style="primary" if label == "pay_wallet" else None,
                )
                rows.append([button])
            tools_row: list[InlineKeyboardButton] = []
            if order.amount:
                tools_row.extend(await self.action("discount_enter", f"k:{ref}"))
            if order.kind == orders.OrderKind.NEW:
                tools_row.extend(await self.action("edit_config_name", f"e:{ref}"))
            if tools_row:
                rows.append(tools_row)
        back = "h"
        if order.kind in _KINDS.values() and order.service_id is not None:
            back = f"s:{compact_id(order.service_id)}"
        elif order.kind == orders.OrderKind.NEW and not order.is_trial:
            back = f"p:{compact_id(offer.plan_id)}:0"
        rows.append(await self.action("back", back))
        if intent.config_name:
            values["config_name"] = intent.config_name
            body = await self.text(key, values)
            key = "named_quote"
            values = {"quote": body, "config_name": intent.config_name}
        if order.discount:
            await self.send(
                "discounted_quote",
                {
                    "quote": await self.text(key, values),
                    "discount": await self.price(order.discount, currency),
                },
                rows,
                edit_message_id=edit_message_id,
            )
        else:
            await self.send(key, values, rows, edit_message_id=edit_message_id)

    async def discount_prompt(
        self, order_id: int, *, invalid: bool = False, edit_message_id: int | None = None
    ) -> None:
        rows = [await self.action("back", f"o:{compact_id(order_id)}")]
        await self.send(
            "discount_invalid" if invalid else "discount_prompt",
            rows=rows,
            edit_message_id=edit_message_id,
        )

    async def show_quote(self, order_id: int) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            order = await session.scalar(
                select(Order).where(Order.id == order_id, Order.user_id == user.id)
            )
            currency = await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
        if order is None:
            raise CommerceError("The order is unavailable.")
        await self.quote(order, currency)

    async def services(self, page: int = 0) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            items = await subscriptions.list_owned(session, user.id, offset=page * _PAGE)
            use_panel = await subscriptions.use_panel_subscription(session)
        rows = []
        now = datetime.now(UTC)
        for service in items[:_PAGE]:
            label = await self.text(
                "service_name",
                {
                    "id": service.id,
                    "plan": subscriptions.display_name(service, self.views.cipher, use_panel)
                    or await self.plan_name(service),
                },
            )
            icon = service_indicator(
                service.status,
                service.traffic_used_cached,
                service.traffic_total,
                service.expires_at,
                now,
            )
            rows.append([self.button(f"{icon} {label}", f"s:{compact_id(service.id)}:{page}")])
        rows.extend(await self.page_rows(page, len(items) > _PAGE, lambda index: f"v:{index}"))
        if not items and page == 0:
            tree = await self.views.menu()
            if tree.root_id is not None:
                buy = next(
                    (
                        node
                        for node in tree.children(tree.root_id, self.ctx.audience)
                        if node.kind == "action" and node.action == "buy"
                    ),
                    None,
                )
                if buy is not None and (label := buy.button_label(self.ctx.user.language)):
                    rows.append(
                        [
                            InlineKeyboardButton(
                                text=label,
                                callback_data=self.views.sign(
                                    self.message, self.ctx, "m", str(buy.id)
                                ),
                                style="primary",
                            )
                        ]
                    )
        rows.append(await self.action("service_link_button", "i"))
        rows.append(await self.action("back", "h"))
        await self.send("services_list" if items or page else "services_empty", rows=rows)

    async def plan_name(self, service: Service) -> str:
        if service.source == "external":
            return await self.text("service_link_name")
        name = service.plan_snapshot.get("name")
        return name if isinstance(name, str) else await self.text("subscription")

    async def show_service(self, service_id: int, command: str, page: int = 0) -> None:
        async with self.views.sessions() as session:
            user = await catalog.user_for(session, self.telegram_id)
            service = await orders.owned_service(session, user.id, service_id)
            delivery = await subscriptions.link_delivery(session, service)
            stats_mode = await SettingsStore().get(session, defaults.CONFIG_STATS_MODE)
            use_panel = await subscriptions.use_panel_subscription(session)
            name = subscriptions.display_name(service, self.views.cipher, use_panel)
            url = await subscriptions.delivery_url(
                session, service, self.views.cipher, use_panel and delivery == "subscription"
            )
            has_gift = (
                command == "s"
                and service.source != "external"
                and service.status in {"active", "expired"}
                and service.expires_at is not None
                and not service.deletion_requested
                and await session.scalar(referrals.day_rewards(user.id).limit(1)) is not None
            )
        ref = compact_id(service_id)
        external = service.source == "external"
        if command in {"u", "q"}:
            url = await subscriptions.connection_link(
                service,
                self.views.cipher,
                delivery,
                url,
                name,
                stats_mode=stats_mode,
                language=self.ctx.user.language,
            )
            if not url:
                if delivery == "config":
                    await self.send(
                        "config_unavailable", rows=[await self.action("back", f"s:{ref}:{page}")]
                    )
                    return
                raise CommerceError("The subscription link is unavailable.")
            if command == "u":
                rows = [await self.action("back", f"s:{ref}:{page}")]
                qr_target = subscriptions.connectable_url(url)
                copy_target = (
                    url
                    if len(url.encode("utf-16-le")) <= 512
                    else (qr_target if len(qr_target.encode("utf-16-le")) <= 512 else "")
                )
                if delivery == "config" and copy_target:
                    rows.insert(
                        0,
                        [
                            InlineKeyboardButton(
                                text=clip_text(await self.text("copy_config"), 64),
                                copy_text=CopyTextButton(text=copy_target),
                                style="primary",
                            )
                        ],
                    )
                await self.send(
                    "config_link" if delivery == "config" else "subscription_link",
                    {"url": url},
                    rows,
                )
                return
            qr_target = subscriptions.connectable_url(url)
            await self.message.answer_photo(
                await qr_photo(qr_target),
                caption=qr_target if len(qr_target.encode("utf-16-le")) <= 2048 else None,
                parse_mode=None,
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[await self.action("close_qr", "z")]
                ),
            )
            return
        if command == "x":
            if external or not service.client_ref_enc or service.deletion_requested:
                raise CommerceError("This service cannot be deleted now.")
            await self.send(
                "confirm_delete",
                {"id": service_id},
                [
                    await self.action("confirm", f"d:{ref}:{token_urlsafe(6)}", style="danger"),
                    await self.action("back", f"s:{ref}:{page}"),
                ],
            )
            return
        rows = []
        if url:
            connection = await self.action("show_qr", f"q:{ref}")
            if delivery == "config":
                (link,) = await self.action("show_config", f"u:{ref}:{page}", style="primary")
            elif len(url.encode("utf-16-le")) <= 512:
                link = InlineKeyboardButton(
                    text=clip_text(await self.text("copy_subscription"), 64),
                    copy_text=CopyTextButton(text=url),
                    style="primary",
                )
            else:
                (link,) = await self.action("show_subscription", f"u:{ref}:{page}", style="primary")
            rows.append([link, *connection])
        expiry = service.expires_at
        status = service.status
        if service.deletion_requested:
            status = "deleting"
        elif status == "active" and expiry is not None and expiry <= datetime.now(UTC):
            status = "expired"
        if not external and status in {"active", "expired"} and service.location_id and expiry:
            renew = await self.action("operation_renew", f"r:{ref}:{token_urlsafe(6)}")
            if service.traffic_total:
                renew.extend(
                    await self.action("operation_add_traffic", f"g:{ref}:{token_urlsafe(6)}")
                )
            rows.append(renew)
            rows.append(await self.action("operation_add_days", f"a:{ref}:{token_urlsafe(6)}"))
            if has_gift:
                rows.append(await self.action("referral_claim", f"f:{ref}:{token_urlsafe(6)}"))
        if not external and service.client_ref_enc and not service.deletion_requested:
            rows.append(await self.action("delete_service", f"x:{ref}:{page}"))
        rows.append(await self.action("back", f"v:{page}"))
        remaining = (
            None
            if service.traffic_total is None
            else max(0, service.traffic_total - service.traffic_used_cached)
        )
        expiry_label = (
            "service_link_first_use"
            if service.plan_snapshot.get("starts_on_first_use")
            else "unlimited"
        )
        values: dict[str, str | int] = {
            "id": service.id,
            "plan": await self.plan_name(service),
            "location": str(service.plan_snapshot.get("location") or "—"),
            "status": await self.text(f"service_status_{status}"),
            "expires": jalali_date(expiry) if expiry else await self.text(expiry_label),
            "used": await self.quota(service.traffic_used_cached),
            "total": await self.quota(service.traffic_total),
            "remaining": await self.quota(remaining),
            "progress": usage_bar(service.traffic_used_cached, service.traffic_total),
        }
        if name:
            await self.send(
                "named_service",
                {
                    "summary": await self.text("service_summary", values),
                    "name": name,
                },
                rows,
            )
        else:
            await self.send("service_summary", values, rows)

    async def close_qr(self) -> None:
        message = self.message
        if (
            not message.photo
            or not message.bot
            or not message.from_user
            or message.from_user.id != message.bot.id
        ):
            return
        try:
            await message.delete()
        except TelegramBadRequest as error:
            reason = error.message.casefold()
            if "message to delete not found" in reason:
                return
            if "message can't be deleted" not in reason:
                raise
            await message.edit_reply_markup(reply_markup=None)

    async def trial(self) -> None:
        async with self.views.sessions() as session:
            trial = await SettingsStore().get(session, defaults.TRIAL_PLAN_ID)
        if trial is None:
            await self.send("unavailable", rows=[await self.action("back", "h")])
            return
        await self.send(
            "confirm_trial",
            rows=[
                await self.action("confirm", f"t:{token_urlsafe(6)}"),
                await self.action("back", "h"),
            ],
        )

    async def mutate(
        self, value: str, *, requested_name: str | None = None, edit_message_id: int | None = None
    ) -> None:
        command, *args = value.split(":")
        key = f"bot:{self.telegram_id}:{value}"
        async with self.views.sessions.begin() as session:
            if command == "n" and len(args) == 3:
                order = await orders.quote_new(
                    session,
                    self.telegram_id,
                    _id(args[0]),
                    _id(args[1]),
                    key,
                    requested_name=requested_name,
                )
            elif command in _KINDS and len(args) == 2:
                order = await orders.quote_adjustment(
                    session, self.telegram_id, _id(args[0]), _KINDS[command], key
                )
            elif command == "t" and len(args) == 1:
                order = await orders.claim_trial(
                    session,
                    self.telegram_id,
                    key,
                    development=self.views.development,
                    requested_name=requested_name,
                )
            else:
                raise CommerceError("Invalid order action.")
            currency = await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
        await self.quote(order, currency, edit_message_id=edit_message_id)

    async def rename_order(
        self, order_id: int, requested_name: str, *, edit_message_id: int | None = None
    ) -> None:
        async with self.views.sessions.begin() as session:
            order = await orders.rename_order_config(
                session, self.telegram_id, order_id, requested_name
            )
            currency = await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
        await self.quote(order, currency, edit_message_id=edit_message_id)

    async def callback(self, value: str) -> None:
        command, *args = value.split(":")
        if command == "b" and len(args) in {1, 2}:
            page = int(args[0])
            if page < 0:
                raise CommerceError("Invalid plan page.")
            await self.plans(page, family_key=args[1] if len(args) == 2 else None)
        elif command == "p" and len(args) == 2:
            await self.plans(int(args[1]), plan_id=_id(args[0]))
        elif command == "v" and len(args) == 1:
            await self.services(int(args[0]))
        elif command in {"s", "q", "u", "x"} and 1 <= len(args) <= 2:
            await self.show_service(_id(args[0]), command, int(args[1]) if len(args) == 2 else 0)
        elif command == "z" and not args:
            await self.close_qr()
        elif command == "o" and len(args) == 1:
            await self.show_quote(_id(args[0]))
        elif command == "f" and len(args) == 2:
            async with self.views.sessions.begin() as db:
                await referrals.claim_days(
                    db, self.telegram_id, _id(args[0]), f"referral-days:{self.telegram_id}:{value}"
                )
            await self.send("referral_queued", rows=[await self.action("back", f"s:{args[0]}")])
        elif command == "d" and len(args) == 2:
            service_id = _id(args[0])
            async with self.views.sessions.begin() as session:
                await subscriptions.request_delete(
                    session, self.telegram_id, service_id, f"bot:{self.telegram_id}:{value}"
                )
            await self.send("delete_queued", {"id": service_id}, [await self.action("back", "v:0")])
        else:
            await self.mutate(value)
