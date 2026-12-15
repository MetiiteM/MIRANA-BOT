"""Private, server-authorized Telegram administration screens."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.admin_access import AccessConsole
from app.bot.admin_settings import SettingsConsole
from app.bot.admin_ui import Copy, Link, Screen, confirmation
from app.bot.service_media import compact_id, gibibytes, jalali_time
from app.core.errors import AuthorizationError, InvalidOperation, NotFound
from app.core.money import format_money, parse_toman
from app.core.security import SecretBox
from app.models import (
    Admin,
    Job,
    MenuNode,
    Order,
    Panel,
    PanelInbound,
    Payment,
    Plan,
    Role,
    Service,
    Storefront,
    User,
)
from app.panels.base import Capability
from app.payments.card_to_card import KEY as CARD_PROVIDER
from app.payments.card_to_card import REVIEW_STATES
from app.schemas.admin import AdminUpdate, UserUpdate
from app.services import (
    admin_catalog,
    admin_data,
    admin_identities,
    audit,
    bot_management,
    checkout,
    defaults,
    release_updates,
    subscription_import,
    telegram_admin,
)
from app.services.bot_content import clip_text

type Rows = Plan | MenuNode | User | Order | Payment | Job | Admin | Panel | Service
PAGE = bot_management.PAGE_SIZE
_TEXT_KEYS = {"maintenance": "ta_text_maintenance"}


@dataclass(frozen=True, slots=True)
class Section:
    title: str
    permission: str
    model: type[Rows]
    write: str = ""

    def readable(self, access: telegram_admin.Access) -> bool:
        return access.allows(self.permission) or (
            self.model in {Plan, Panel} and access.allows(self.write)
        )

    def require_read(self, access: telegram_admin.Access) -> None:
        if not self.readable(access):
            access.require(self.permission)


SECTIONS = {
    "p": Section("ta_plans", "catalog.read", Plan, "catalog.write"),
    "n": Section("ta_panels", "panels.read", Panel, "panels.write"),
    "m": Section("ta_menu", "menus.read", MenuNode, "menus.write"),
    "u": Section("ta_users", "users.read", User, "users.write"),
    "c": Section("ta_services", "services.read", Service),
    "o": Section("ta_orders", "orders.read", Order),
    "r": Section("ta_payments", "payments.read", Payment),
    "j": Section("ta_jobs", "jobs.read", Job, "jobs.retry"),
    "a": Section("ta_admin_settings", "admins.read", Admin, "admins.write"),
}
GROUPS = {
    "c": ("ta_nav_sales", ("o", "r", "u", "c")),
    "p": ("ta_nav_catalog", ("p", "n")),
    "b": ("ta_nav_content", ("m", "t")),
    "s": ("ta_nav_system", ("z", "j", "w")),
}


def web_destination(origin: str, path: str = "", *, bot_id: int | None = None) -> str | None:
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or parsed.hostname in {None, "localhost", "127.0.0.1", "::1"}:
        return None
    search = f"?bot={bot_id}" if bot_id else ""
    return f"{origin}/{search}#/{path}"


class Console:
    def __init__(
        self,
        db: AsyncSession,
        copy: Copy,
        access: telegram_admin.Access,
        cipher: SecretBox,
        origin: str,
    ) -> None:
        self.db = db
        self.t = copy
        self.access = access
        self.cipher = cipher
        self.origin = origin
        self.settings = SettingsConsole(db, copy, access)
        self.access_menu = AccessConsole(db, copy, access)
        self.storefront = db.info.get("storefront")

    def back(self, screen: Screen, route: str = "h") -> Screen:
        screen.add(self.t("ta_back"), route)
        return screen

    async def home(self, notice: str = "") -> Screen:
        deadline = self.access.active_until
        screen = Screen(self.t("ta_nav_title"))
        if self.storefront is not None:
            label = await self.db.scalar(
                select(Storefront.label).where(Storefront.bot_id == self.storefront.bot_id)
            )
            if label:
                screen.lines.append(clip_text(label, 80))
        if deadline is not None:
            screen.lines.append(self.t("ta_expiry", time=jalali_time(deadline)))
        if notice:
            screen.lines.insert(0, notice)
        if self.access.allows("dashboard.read", "payments.read"):
            counts = await admin_data.dashboard(self.db)
            if counts.pending_reviews:
                screen.lines.append(self.t("ta_nav_receipt_count", count=counts.pending_reviews))
        groups = [
            (self.t(title), f"g:{key}")
            for key, (title, _) in GROUPS.items()
            if self.group_links(key)
        ]
        if self.access.allows("settings.read"):
            groups.insert(min(3, len(groups)), (self.t("ta_nav_settings"), "s"))
        groups.append((self.t("ta_nav_access"), "access"))
        screen.rows.extend(groups[index : index + 2] for index in range(0, len(groups), 2))
        screen.add(self.t("ta_nav_language"), "lang")
        if self.access.active_until is not None:
            screen.add(self.t("ta_logout"), "x")
        self.owner_web_link(screen, label="ta_nav_web")
        return screen

    def group_links(self, group: str) -> list[Link]:
        links: list[Link] = []
        for key in GROUPS[group][1]:
            if self.storefront is not None and key in {"a", "z"}:
                continue
            if (section := SECTIONS.get(key)) is not None:
                if section.readable(self.access):
                    links.append((self.t(section.title), f"l:{key}:0"))
            elif key == "t" and self.access.allows("menus.read"):
                links.append((self.t("ta_texts"), "t"))
            elif key == "z" and self.access.role_key == "owner":
                links.append((self.t("ta_updates"), key))
            elif (
                key == "w"
                and self.access.role_key == "owner"
                and web_destination(self.origin) is None
            ):
                links.append((self.t("ta_web_panel"), key))
        return links

    def group(self, group: str) -> Screen:
        screen = Screen(self.t(GROUPS[group][0]))
        links = self.group_links(group)
        screen.rows.extend(links[index : index + 2] for index in range(0, len(links), 2))
        return self.back(screen)

    def owner_web_link(
        self, screen: Screen, path: str = "", *, label: str = "ta_open_web_panel"
    ) -> None:
        bot_id = self.storefront.bot_id if self.storefront is not None else None
        if self.access.web_owner and (url := web_destination(self.origin, path, bot_id=bot_id)):
            screen.url = (self.t(label), url)

    def status(self, enabled: bool) -> str:
        return self.t("ta_enabled" if enabled else "ta_disabled")

    def amount(self, value: int) -> str:
        return self.t("ta_amount", amount=f"{value:,}")

    def plan_price(self, value: int) -> str:
        return format_money(value, "toman", label=self.t("currency_toman"))

    def name(self, row: Rows, menu_label: str = "") -> str:
        match row:
            case Plan():
                return f"{clip_text(row.name, 40)} · {self.status(row.enabled)}"
            case MenuNode():
                return f"{clip_text(menu_label or row.key, 40)} · {self.status(row.enabled)}"
            case User():
                return (
                    f"#{row.id} · {clip_text(row.name or row.username or str(row.telegram_id), 40)}"
                )
            case Admin():
                return f"{clip_text(row.username, 40)} · {self.status(row.status == 'active')}"
            case Order():
                return f"#{row.id} · {self.amount(row.final_amount)}"
            case Payment():
                return f"#{row.id} · {self.amount(row.unique_amount or row.amount)}"
            case Job():
                return f"#{row.id} · {clip_text(row.type, 36)}"
            case Panel():
                return clip_text(row.name, 40)
            case Service():
                return self.t("ta_service_name", id=row.id)

    async def listing(self, key: str, offset: int) -> Screen:
        section = SECTIONS[key]
        section.require_read(self.access)
        screen = Screen(self.t(section.title), [self.t("ta_page", page=offset // PAGE + 1)])
        entries: Sequence[tuple[Rows, str]]
        if key == "m":
            entries = await bot_management.menu(self.db, self.t.language, offset)
        elif key == "p":
            entries = [(row, "") for row in await bot_management.plans(self.db, offset)]
        else:
            query = (
                select(section.model)
                .order_by(section.model.id.desc())
                .offset(offset)
                .limit(PAGE + 1)
            )
            if key == "r":
                query = query.where(
                    Payment.provider == CARD_PROVIDER, Payment.status.in_(REVIEW_STATES)
                )
            if key == "a":
                self.access_menu.installation("admins.read")
                query = query.where(Admin.telegram_only.is_(False))
            entries = [(cast(Rows, row), "") for row in await self.db.scalars(query)]
        if not entries:
            screen.lines.append(self.t("ta_empty"))
        for row, label in entries[:PAGE]:
            screen.add(self.name(row, label), f"d:{key}:{compact_id(row.id)}:{compact_id(offset)}")
        paging = []
        if offset:
            paging.append((self.t("ta_prev"), f"l:{key}:{compact_id(offset - PAGE)}"))
        if len(entries) > PAGE:
            paging.append((self.t("ta_next"), f"l:{key}:{compact_id(offset + PAGE)}"))
        if paging:
            screen.rows.append(paging)
        if key == "a":
            return self.back(screen, "access")
        group = next(group for group, (_, keys) in GROUPS.items() if key in keys)
        return self.back(screen, f"g:{group}")

    async def record(self, key: str, item_id: int) -> Rows:
        section = SECTIONS[key]
        section.require_read(self.access)
        if key == "a":
            self.access_menu.installation("admins.read")
        row = cast(Rows | None, await self.db.get(section.model, item_id))
        if (
            row is None
            or (isinstance(row, MenuNode) and row.key == "main")
            or (isinstance(row, Admin) and row.telegram_only)
        ):
            raise NotFound("Record not found.")
        return row

    async def detail(self, key: str, item_id: int, offset: int) -> Screen:
        row = await self.record(key, item_id)
        ref = compact_id(item_id)
        section = SECTIONS[key]
        screen = Screen(self.t(section.title), [self.name(row)])
        can_change = bool(section.write and self.access.allows(section.write))
        match row:
            case Plan():
                screen.lines.extend((self.plan_price(row.price), jalali_time(row.created_at)))
                if can_change:
                    screen.add(self.t("ta_plan_edit_price"), f"pp:{ref}")
                    screen.add(
                        self.t("ta_disable" if row.enabled else "ta_enable"),
                        f"q:p:{ref}:{int(not row.enabled)}",
                    )
                self.owner_web_link(screen, "plans")
            case Service():
                state = f"service_status_{row.status}"
                screen.lines.append(
                    self.t(state) if state in defaults.TEXTS else self.t("ta_unknown")
                )
                if row.config_name:
                    screen.lines.append(row.config_name)
                if row.expires_at:
                    screen.lines.append(
                        self.t("ta_service_expires", date=jalali_time(row.expires_at))
                    )
                if row.traffic_total is not None:
                    screen.lines.append(
                        self.t("ta_service_quota", quota=gibibytes(row.traffic_total))
                    )
                if (
                    self.access.allows("services.write")
                    and row.status != "deleted"
                    and not row.deletion_requested
                ):
                    screen.add(self.t("ta_service_delete"), f"sd:{ref}")
                self.owner_web_link(screen, "services")
            case Panel():
                await self.panel_detail(screen, row, ref, can_change)
            case MenuNode():
                if can_change:
                    screen.add(
                        self.t("ta_disable" if row.enabled else "ta_enable"),
                        f"q:m:{ref}:{int(not row.enabled)}",
                    )
            case User():
                screen.lines.append(
                    self.t("ta_enabled" if row.status == "active" else "ta_blocked")
                )
                if can_change:
                    screen.add(
                        self.t("ta_block" if row.status == "active" else "ta_unblock"),
                        f"q:u:{ref}:{int(row.status != 'active')}",
                    )
                if self.access.allows("services.write"):
                    screen.add(self.t("ta_user_assign_service"), f"ua:{ref}")
            case Order():
                screen.lines.extend((self.order_status(row.status), jalali_time(row.created_at)))
            case Payment():
                screen.lines.append(jalali_time(row.created_at))
                if row.status in REVIEW_STATES and self.access.allows("payments.review"):
                    screen.add(self.t("ta_open_payment"), f"i:{ref}")
            case Job():
                status = self.t("ta_job_" + row.status)
                screen.lines.append(f"{status} · {row.attempts}/{row.max_attempts}")
                if row.status == "dead_letter" and can_change:
                    screen.add(self.t("ta_retry"), f"q:j:{ref}:1")
            case Admin():
                role = await self.db.get(Role, row.role_id)
                if role is None:
                    raise NotFound("Administrator role not found.")
                screen.lines.append(self.t("ta_admin_role", role=self.access_menu.role_label(role)))
                screen.lines.append(
                    self.t(
                        "ta_admin_linked" if row.telegram_id is not None else "ta_admin_unlinked"
                    )
                )
                if self.access.role_key == "owner" and role.key != "owner":
                    if self.access.allows("admins.write"):
                        screen.add(self.t("ta_access_change_role"), f"access:pick:{ref}:0")
                        screen.add(
                            self.t("ta_disable" if row.status == "active" else "ta_enable"),
                            f"q:a:{ref}:{int(row.status != 'active')}",
                        )
        return self.back(screen, f"l:{key}:{compact_id(offset)}")

    async def panel_detail(self, screen: Screen, row: Panel, ref: str, can_sync: bool) -> None:
        if row.scanned_at:
            screen.lines.append(self.t("ta_panel_scanned", date=jalali_time(row.scanned_at)))
        if row.type == "xui" and Capability.SUB_URL.value not in row.capabilities_json:
            screen.lines.append(self.t("ta_panel_subscription_missing"))
        inbounds = await self.db.scalars(
            select(PanelInbound)
            .where(PanelInbound.panel_id == row.id)
            .order_by(PanelInbound.id)
            .limit(PAGE)
        )
        for inbound in inbounds:
            label = clip_text(inbound.label, 40)
            identity = f"#{inbound.inbound_ref} · {label}"
            if inbound.port is not None:
                identity = f"{identity} · {inbound.port}"
            screen.lines.append(f"{identity} · {self.status(inbound.enabled)}")
        if can_sync:
            screen.add(self.t("ta_panel_sync"), f"ns:{ref}")
        self.owner_web_link(screen, "panels")

    def order_status(self, status: str) -> str:
        key = "order_status_" + status
        return self.t(key) if key in defaults.TEXTS else status

    def confirm(self, action: str, summary: str, cancel: str, *, value: str = "") -> Screen:
        return confirmation(
            self.t, self.access, action, summary, cancel, value=value, title="ta_title"
        )

    def require_owner(self) -> None:
        if self.access.role_key != "owner":
            raise AuthorizationError("Owner access required.")

    def web_panel(self) -> Screen:
        self.require_owner()
        screen = Screen(self.t("ta_web_panel"))
        self.owner_web_link(screen)
        if screen.url is None:
            screen.lines.append(self.t("ta_web_tunnel"))
        return self.back(screen, "g:s")

    async def updates(self, *, propose: bool = False) -> Screen:
        if self.storefront is not None:
            raise AuthorizationError("Installation updates use the main bot.")
        self.require_owner()
        status = await release_updates.status()
        screen = Screen(self.t("ta_updates"))
        if status is None:
            screen.lines.append(self.t("ta_updates_setup"))
            return self.back(screen, "g:s")
        screen.lines.append(self.t("ta_updates_current", version=status.current))
        if status.phase != "ready":
            screen.lines.append(self.t(f"ta_updates_{status.phase}"))
        elif status.available:
            screen.lines.append(self.t("ta_updates_available", version=status.tag))
            if status.telegram:
                if propose:
                    return self.confirm(
                        "z:0:1",
                        self.t("ta_updates_confirm", version=status.tag),
                        "z",
                        value=f"{status.tag} {status.revision}",
                    )
                screen.add(self.t("ta_updates_install"), "z:p")
        else:
            screen.lines.append(self.t("ta_updates_current_latest"))
        if not status.telegram:
            screen.lines.append(self.t("ta_updates_setup"))
        screen.add(self.t("ta_refresh"), "z")
        return self.back(screen, "g:s")

    async def require_admin_change(self, row: Admin) -> None:
        if self.storefront is not None:
            raise AuthorizationError("Installation administrators use the main bot.")
        self.require_owner()
        self.access.require("admins.read", "admins.write")
        role = await self.db.get(Role, row.role_id)
        if role is None or role.key == "owner" or row.id == self.access.admin_id:
            raise AuthorizationError("This administrator must be managed from the web panel.")

    async def proposal(self, key: str, item_id: int, enabled: bool) -> Screen:
        action = self.t("ta_enable" if enabled else "ta_disable")
        section = SECTIONS[key]
        section.require_read(self.access)
        self.access.require(section.write)
        row = await self.record(key, item_id)
        if isinstance(row, Admin):
            await self.require_admin_change(row)
        name, cancel = self.name(row), f"d:{key}:{compact_id(item_id)}:0"
        if key == "u":
            action = self.t("ta_unblock" if enabled else "ta_block")
        if key == "j":
            action = self.t("ta_retry")
        summary = self.t("ta_propose", action=action, name=name)
        return self.confirm(f"{key}:{item_id}:{int(enabled)}", summary, cancel)

    def texts(self) -> Screen:
        self.access.require("menus.read")
        screen = Screen(self.t("ta_texts"))
        for index, key in enumerate(bot_management.EDITABLE_TEXTS):
            label = self.t(_TEXT_KEYS.get(key, f"ta_{key}"))
            screen.lines.append(label)
            screen.rows.append(
                [
                    (f"{label} · {self.t('ta_' + lang)}", f"v:{index}:{lang}")
                    for lang in ("fa", "en")
                ]
            )
        return self.back(screen, "g:b")

    async def text_detail(self, index: int, lang: defaults.Language, edit: bool = False) -> Screen:
        self.access.require("menus.read")
        key = bot_management.EDITABLE_TEXTS[index]
        title = f"{self.t(_TEXT_KEYS.get(key, f'ta_{key}'))} · {self.t('ta_' + lang)}"
        if edit:
            self.access.require("menus.write")
            self.access.stage(f"draft:{index}:{lang}")
            screen = Screen(title, [self.t("ta_enter_text")])
        else:
            value = await bot_management.text_value(self.db, key, lang)
            screen = Screen(title, [self.preview(value)])
            if self.access.allows("menus.write"):
                screen.add(self.t("ta_edit"), f"e:{index}:{lang}")
        return self.back(screen, "t")

    def preview(self, value: str) -> str:
        return (
            value
            if len(value) <= 2600
            else f"{clip_text(value, 2600)}\n{self.t('ta_preview_truncated')}"
        )

    async def draft(self, value: str) -> Screen:
        current = self.access.pending()
        if current is None:
            return await self.home(self.t("ta_stale"))
        if current[0].startswith(telegram_admin.SETTINGS_INPUT):
            return await self.settings.draft(current[0], value)
        if current[0].startswith("price:"):
            return await self.price_draft(int(current[0].split(":")[1]), value)
        if current[0].startswith("assign:"):
            return await self.assign_draft(int(current[0].split(":")[1]), value)
        self.access.require("menus.read", "menus.write")
        if not current[0].startswith("draft:"):
            return await self.home(self.t("ta_stale"))
        _, index, lang = current[0].split(":")
        key = bot_management.EDITABLE_TEXTS[int(index)]
        try:
            value = bot_management.validate_text(key, value)
        except InvalidOperation:
            return self.back(
                Screen(self.t("ta_texts"), [self.t("ta_text_invalid")]), f"v:{index}:{lang}"
            )
        title = self.t(_TEXT_KEYS.get(key, f"ta_{key}"))
        return self.confirm(
            f"t:{index}:{lang}",
            f"{title} · {self.t('ta_' + lang)}\n\n{self.preview(value)}",
            f"v:{index}:{lang}",
            value=value,
        )

    async def edit_price(self, plan_id: int) -> Screen:
        self.access.require("catalog.write")
        row = await self.record("p", plan_id)
        assert isinstance(row, Plan)
        self.access.stage(f"price:{plan_id}")
        screen = Screen(
            self.t("ta_plan_edit_price"),
            [row.name, self.plan_price(row.price), self.t("ta_plan_price_prompt")],
        )
        return self.back(screen, f"d:p:{compact_id(plan_id)}:0")

    async def price_draft(self, plan_id: int, value: str) -> Screen:
        self.access.require("catalog.write")
        row = await self.record("p", plan_id)
        assert isinstance(row, Plan)
        try:
            price = parse_toman(value)
        except InvalidOperation:
            screen = await self.edit_price(plan_id)
            screen.lines.insert(0, self.t("ta_plan_price_invalid"))
            return screen
        if row.is_test and price:
            screen = await self.edit_price(plan_id)
            screen.lines.insert(0, self.t("ta_plan_trial_price"))
            return screen
        return self.confirm(
            f"pp:{plan_id}:1",
            self.t("ta_plan_price_confirm", name=row.name, price=self.plan_price(price)),
            f"d:p:{compact_id(plan_id)}:0",
            value=str(price),
        )

    async def assign_service(self, user_id: int) -> Screen:
        self.access.require("services.write")
        row = await self.record("u", user_id)
        assert isinstance(row, User)
        self.access.stage(f"assign:{user_id}")
        screen = Screen(
            self.t("ta_user_assign_service"),
            [self.t("ta_assign_prompt", user=self.name(row))],
        )
        return self.back(screen, f"d:u:{compact_id(user_id)}:0")

    async def assign_draft(self, user_id: int, value: str) -> Screen:
        self.access.require("services.write")
        row = await self.record("u", user_id)
        assert isinstance(row, User)
        try:
            result = await subscription_import.admin_assign(
                self.db, row.id, value, self.cipher, self.access.actor
            )
        except (
            subscription_import.InvalidSubscriptionCredential,
            subscription_import.SubscriptionNotLinkable,
            subscription_import.SubscriptionLookupUnavailable,
            InvalidOperation,
            NotFound,
        ):
            screen = await self.assign_service(user_id)
            screen.lines.insert(0, self.t("ta_assign_failed"))
            return screen
        self.access.discard()
        screen = Screen(
            self.t("ta_user_assign_service"),
            [self.t("ta_assign_done", id=result.service_id)],
        )
        return self.back(screen, f"d:u:{compact_id(user_id)}:0")

    async def apply(self, nonce: str) -> Screen:
        intent = self.access.consume(nonce)
        if intent is None:
            return await self.home(self.t("ta_stale"))
        action, value = intent
        if action.startswith(("cfg:", "cfgtopic:")):
            return await self.settings.apply(action, value)
        if action.startswith("roleperm:"):
            return await self.access_menu.apply_permission(action)
        if action.startswith(("g:", "s:")):
            return await self.settings.follow(["s"])
        key, item, desired = action.split(":")
        actor = self.access.actor
        item_id = int(item)
        enabled = desired == "1"
        if key == "t":
            self.access.require("menus.read", "menus.write")
            await bot_management.set_text(
                self.db,
                bot_management.EDITABLE_TEXTS[item_id],
                cast(defaults.Language, desired),
                value,
                actor,
            )
        elif key == "pp":
            self.access.require("catalog.write")
            await admin_catalog.set_plan_price(self.db, item_id, int(value), actor)
            return await self.detail("p", item_id, 0)
        elif key == "n":
            self.access.require("panels.write")
            await admin_catalog.resync_panel(self.db, item_id, self.cipher, actor)
            return await self.detail("n", item_id, 0)
        elif key == "sd":
            self.access.require("services.write")
            await admin_data.delete_service(self.db, item_id, actor)
            return await self.detail("s", item_id, 0)
        elif key == "x":
            await telegram_admin.revoke(self.db, self.access.admin_id)
            return Screen(self.t("ta_title"), [self.t("ta_logged_out")])
        elif key == "z":
            if self.storefront is not None:
                raise AuthorizationError("Installation updates use the main bot.")
            self.require_owner()
            tag, _, revision = value.partition(" ")
            status = await release_updates.status()
            if (
                status is None
                or not status.telegram
                or not status.available
                or (tag, revision) != (status.tag, status.revision)
            ):
                return await self.updates()
            await audit.log(
                self.db,
                actor=actor,
                action="deploy.update_confirmed",
                entity="deployment",
                after={"tag": tag, "entry_point": "telegram"},
            )
            screen = Screen(
                self.t("ta_updates"),
                [self.t("ta_updates_queued")],
                update_request=(tag, revision),
            )
            screen.add(self.t("ta_refresh"), "z")
            return self.back(screen, "g:s")
        elif key == "a":
            row = await self.record(key, item_id)
            if not isinstance(row, Admin):
                raise NotFound("Administrator not found.")
            await self.require_admin_change(row)
            await admin_identities.update_admin(
                self.db,
                item_id,
                AdminUpdate(status="active" if enabled else "disabled"),
                self.access,
            )
            return await self.detail(key, item_id, 0)
        elif key == "ar":
            row = await self.record("a", item_id)
            assert isinstance(row, Admin)
            await self.require_admin_change(row)
            role = await self.access_menu.role(int(desired))
            if role.key == "owner":
                raise AuthorizationError("The owner role is protected.")
            await admin_identities.update_admin(
                self.db, row.id, AdminUpdate(role_id=role.id), self.access
            )
            return await self.detail("a", item_id, 0)
        elif key == "r":
            self.access.require("payments.read", "payments.review")
            rejection = checkout.Rejection(desired) if desired != "approve" else None
            payment = await checkout.decide_as(
                self.db,
                self.access.admin_id,
                item_id,
                rejection=rejection,
            )
            screen = Screen(
                self.t("ta_payments"),
                [
                    self.t(
                        "ta_review_result",
                        id=payment.id,
                        state=self.t(f"payment_state_{payment.status}"),
                    )
                ],
            )
            return self.back(screen, "l:r:0")
        else:
            section = SECTIONS[key]
            section.require_read(self.access)
            self.access.require(section.write)
            match key:
                case "p":
                    await bot_management.set_plan(self.db, item_id, enabled, actor)
                case "m":
                    await bot_management.set_menu(self.db, item_id, enabled, actor)
                case "u":
                    await admin_data.update_user(
                        self.db,
                        item_id,
                        UserUpdate(status="active" if enabled else "blocked"),
                        actor,
                    )
                case "j":
                    await admin_data.retry_job(self.db, item_id, actor)
        return await self.home(self.t("ta_saved"))

    async def review(self, payment_id: int, decision: str = "") -> Screen:
        self.access.require("payments.read", "payments.review")
        row = await self.record("r", payment_id)
        if (
            not isinstance(row, Payment)
            or row.provider != CARD_PROVIDER
            or row.status not in REVIEW_STATES
        ):
            raise InvalidOperation("This receipt is no longer in review.")
        ref = compact_id(payment_id)
        cancel = f"d:r:{ref}:0"
        if decision == "reject":
            screen = Screen(self.t("ta_reject"), [self.name(row)])
            for reason in checkout.Rejection:
                screen.add(self.t(f"payment_reason_{reason}"), f"r:{ref}:{reason}")
            return self.back(screen, cancel)
        if decision:
            review = "ta_approve" if decision == "approve" else "ta_reject"
            lines = [self.t(review), self.name(row)]
            if decision != "approve":
                lines.append(self.t(f"payment_reason_{decision}"))
            return self.confirm(f"r:{payment_id}:{decision}", "\n".join(lines), cancel)
        screen = Screen(self.t("ta_payments"), [self.t("ta_failed")], receipt_id=payment_id)
        screen.rows.append(
            [
                (self.t("ta_approve"), f"r:{ref}:approve"),
                (self.t("ta_reject"), f"r:{ref}:reject"),
            ]
        )
        return self.back(screen, cancel)

    async def follow(self, route: str) -> Screen:
        parts = route.split(":")
        if parts[0] != "y":
            self.access.discard()
        match parts:
            case ["h"]:
                return await self.home()
            case ["lang"]:
                screen = Screen(self.t("ta_nav_language"), [self.t("ta_admin_language_hint")])
                screen.rows.append(
                    [
                        (self.t("ta_language_self_fa"), "lang:fa"),
                        (self.t("ta_language_self_en"), "lang:en"),
                    ]
                )
                return self.back(screen)
            case ["lang", ("fa" | "en") as language]:
                await telegram_admin.set_language(self.db, self.access, language)
                copy = await Copy.load(self.db, language)
                return await Console(self.db, copy, self.access, self.cipher, self.origin).home(
                    copy("ta_saved")
                )
            case ["access"]:
                return self.access_menu.home()
            case ["access", "mine"]:
                return self.access_menu.mine()
            case ["access", "roles", offset]:
                return await self.access_menu.roles(int(offset, 36))
            case ["access", "role", role, offset]:
                return await self.access_menu.role_page(int(role, 36), int(offset, 36))
            case ["access", "perm", role, permission, offset]:
                return await self.access_menu.permission_proposal(
                    int(role, 36), int(permission, 36), int(offset, 36)
                )
            case ["access", "pick", ref, offset]:
                row = await self.record("a", int(ref, 36))
                assert isinstance(row, Admin)
                await self.require_admin_change(row)
                return await self.access_menu.roles(int(offset, 36), admin_id=row.id)
            case ["access", "assign", ref, selected]:
                row = await self.record("a", int(ref, 36))
                assert isinstance(row, Admin)
                await self.require_admin_change(row)
                target_role = await self.access_menu.role(int(selected, 36))
                if target_role.key == "owner":
                    raise AuthorizationError("The owner role is protected.")
                return self.confirm(
                    f"ar:{row.id}:{target_role.id}",
                    self.t(
                        "ta_access_role_change",
                        user=row.username,
                        role=self.access_menu.role_label(target_role),
                    ),
                    f"access:pick:{ref}:0",
                )
            case ["g", group] if group in GROUPS:
                return self.group(group)
            case ["l", key, offset] if key in SECTIONS:
                return await self.listing(key, int(offset, 36))
            case ["d", key, item, offset] if key in SECTIONS:
                return await self.detail(key, int(item, 36), int(offset, 36))
            case ["pp", item]:
                return await self.edit_price(int(item, 36))
            case ["ua", item]:
                return await self.assign_service(int(item, 36))
            case ["sd", item]:
                self.access.require("services.write")
                service_id = int(item, 36)
                await self.record("s", service_id)
                return self.confirm(
                    f"sd:{service_id}:1",
                    self.t("ta_service_delete_confirm", id=service_id),
                    f"d:s:{item}:0",
                )
            case ["ns", item]:
                self.access.require("panels.write")
                panel = await self.record("n", int(item, 36))
                return self.confirm(
                    f"n:{panel.id}:1",
                    self.t("ta_panel_sync_confirm", name=self.name(panel)),
                    f"d:n:{item}:0",
                )
            case ["q", key, item, desired] if key in {"p", "m", "u", "j", "a"}:
                return await self.proposal(key, int(item, 36), desired == "1")
            case ["w"]:
                return self.web_panel()
            case ["z"]:
                return await self.updates()
            case ["z", "p"]:
                return await self.updates(propose=True)
            case ["s", *_]:
                screen = await self.settings.follow(parts)
                if parts == ["s", "g", "system"]:
                    self.owner_web_link(screen, "settings", label="ta_cfg_advanced_web")
                return screen
            case ["i", payment]:
                return await self.review(int(payment, 36))
            case ["r", payment, decision] if decision in (
                "approve",
                "reject",
                *checkout.Rejection,
            ):
                return await self.review(int(payment, 36), decision)
            case ["t"]:
                return self.texts()
            case [("v" | "e") as op, index, ("fa" | "en") as lang]:
                return await self.text_detail(int(index), lang, edit=op == "e")
            case ["y", nonce]:
                return await self.apply(nonce)
            case ["x"] if self.access.active_until is not None:
                return self.confirm("x:0:1", self.t("ta_logout"), "h")
            case _:
                return await self.home(self.t("ta_stale"))
