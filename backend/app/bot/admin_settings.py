"""The private Telegram settings screens and their signed routes."""

from json import dumps, loads

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.admin_ui import Copy, Screen, confirmation
from app.bot.service_media import compact_id, jalali_time
from app.core.errors import InvalidOperation, InvalidPaymentOffsets
from app.core.money import format_money
from app.models import Plan
from app.services import defaults, telegram_admin
from app.services import telegram_settings as cfg
from app.services.bot_content import clip_text
from app.services.settings import SettingsStore


class SettingsConsole:
    PAGE = 7

    def __init__(self, db: AsyncSession, copy: Copy, access: telegram_admin.Access) -> None:
        self.db = db
        self.t = copy
        self.access = access

    def back(self, screen: Screen, route: str) -> Screen:
        screen.add(self.t("ta_back"), route)
        return screen

    async def label(self, code: str, value: JsonValue) -> str:
        if isinstance(value, bool):
            return self.t("ta_enabled" if value else "ta_disabled")
        if value is None or value == [] or value == "":
            return self.t("ta_cfg_unset")
        if code == "trial" and isinstance(value, int):
            plan = await self.db.get(Plan, value)
            return (
                self.t("ta_cfg_plan_missing", id=value)
                if plan is None
                else clip_text(plan.name, 90)
            )
        if code == "topup" and isinstance(value, list):
            return " · ".join(
                format_money(amount, "toman", label=self.t("ta_setting_toman"))
                for amount in value
                if type(amount) is int
            )
        if cfg.FIELDS[code].kind == "money" and type(value) is int:
            return format_money(value, "toman", label=self.t("ta_setting_toman"))
        if code == "families" and isinstance(value, list):
            return "\n".join(
                f"• {entry['title']} ({entry['key']})" for entry in value if isinstance(entry, dict)
            )
        if code == "campaigns" and isinstance(value, list):
            campaigns = defaults.JOIN_CAMPAIGNS.validate(value)
            return "\n".join(
                self.t(
                    "ta_cfg_campaign_summary",
                    channel=entry.channel,
                    start=jalali_time(entry.starts_at),
                    end=jalali_time(entry.ends_at),
                )
                for entry in campaigns
            )
        if isinstance(value, list):
            return " · ".join(str(entry) for entry in value)
        if isinstance(value, str):
            if f"ta_setting_{code}_{value}" in defaults.TEXTS:
                return self.t(f"ta_setting_{code}_{value}")
            if f"ta_setting_{value}" in defaults.TEXTS:
                return self.t(f"ta_setting_{value}")
        return str(value)

    async def current(self, code: str) -> str:
        return await self.label(code, await cfg.read(self.db, code))

    def home(self) -> Screen:
        screen = Screen(self.t("ta_nav_settings"))
        options = [
            (self.t(f"ta_tab_{code}"), f"s:g:{code}") for code in cfg.GROUPS if code not in cfg.UP
        ]
        screen.rows.extend(options[index : index + 2] for index in range(0, len(options), 2))
        return self.back(screen, "h")

    def group_target(self, code: str) -> str:
        group = cfg.PARENTS[code]
        index = cfg.GROUPS[group][1].index(code)
        offset = index // self.PAGE * self.PAGE
        return f"s:g:{group}:{compact_id(offset)}" if offset else f"s:g:{group}"

    def group(self, group: str, offset: int = 0) -> Screen:
        title, codes = cfg.GROUPS[group]
        about = "ta_cfg_about_bot_ops" if group == "system" else f"ta_cfg_about_{group}"
        screen = Screen(self.t(title), [self.t(about)])
        if group == "reports":
            screen.add(self.t("ta_cfg_topics"), "s:topics")
        for code in codes[offset : offset + self.PAGE]:
            field = cfg.FIELDS[code]
            screen.add(self.t(field.title), f"s:f:{code}")
        for child in cfg.SUBGROUPS.get(group, ()):
            screen.add(self.t(f"ta_tab_{child}"), f"s:g:{child}")
        if offset:
            screen.add(self.t("ta_prev"), f"s:g:{group}:{compact_id(max(0, offset - self.PAGE))}")
        if offset + self.PAGE < len(codes):
            screen.add(self.t("ta_next"), f"s:g:{group}:{compact_id(offset + self.PAGE)}")
        return self.back(screen, f"s:g:{cfg.UP[group]}" if group in cfg.UP else "s")

    async def field(self, code: str, notice: str = "", *, offset: int = 0) -> Screen:
        field = cfg.FIELDS[code]
        stored = await cfg.read(self.db, code)
        current = await self.label(code, stored)
        hint = "ta_cfg_hint_weight" if code in cfg.WEIGHTS else f"ta_cfg_hint_{code}"
        screen = Screen(
            self.t(field.title),
            [
                self.t("ta_setting_current", value=current),
                self.t(hint),
            ],
        )
        if code == "maint" and await SettingsStore().get(self.db, defaults.AUTO_MAINTENANCE):
            screen.lines.append(self.t("ta_cfg_automatic_maintenance"))
        if notice:
            screen.lines.insert(0, notice)
        if self.access.allows("settings.write"):
            if field.kind == "plan":
                await self.trials(screen, stored, offset)
            else:
                choices = [
                    (await self.choice_label(code, value), f"s:o:{code}:{index}")
                    for index, value in enumerate(field.choices)
                    if value != stored
                ]
                if field.kind == "number":
                    screen.rows.extend(
                        choices[index : index + 2] for index in range(0, len(choices), 2)
                    )
                else:
                    screen.rows.extend([choice] for choice in choices)
                if field.kind != "choices":
                    screen.add(
                        self.t("ta_cfg_custom" if field.kind == "number" else "ta_cfg_edit"),
                        f"s:e:{code}",
                    )
                if field.kind in cfg.EMPTY and stored:
                    screen.add(self.t("ta_cfg_clear"), f"s:clear:{code}")
        return self.back(screen, self.group_target(code))

    async def choice_label(self, code: str, value: JsonValue) -> str:
        if isinstance(value, bool):
            return self.t("ta_enable" if value else "ta_disable")
        return await self.label(code, value)

    async def trials(self, screen: Screen, stored: JsonValue, offset: int) -> None:
        plans = await cfg.trials(self.db, offset)
        for plan in plans[: cfg.TRIAL_PAGE]:
            if plan.id != stored:
                screen.add(clip_text(plan.name, 64), f"s:plan:{compact_id(plan.id)}")
        if not plans:
            screen.lines.append(self.t("ta_cfg_no_trials"))
        previous = max(0, offset - cfg.TRIAL_PAGE)
        if offset:
            screen.add(self.t("ta_prev"), f"s:pg:{compact_id(previous)}")
        if len(plans) > cfg.TRIAL_PAGE:
            screen.add(self.t("ta_next"), f"s:pg:{compact_id(offset + cfg.TRIAL_PAGE)}")
        if stored is not None:
            screen.add(self.t("ta_cfg_clear"), "s:clear:trial")

    async def edit(self, code: str, *, invalid: bool = False) -> Screen:
        self.access.require("settings.write")
        field = cfg.FIELDS[code]
        self.access.stage(f"cfginput:{code}")
        prompt = self.t(f"ta_cfg_input_{field.kind}")
        if field.kind == "number" and field.bounds is not None:
            prompt = self.t("ta_cfg_range", low=field.bounds[0], high=field.bounds[1])
        stored = await cfg.read(self.db, code)
        lines = [self.t("ta_setting_current", value=await self.label(code, stored)), prompt]
        if code in {"families", "campaigns"} and stored:
            lines.append(self.t("ta_cfg_edit_existing", rows=cfg.editable_rows(code, stored)))
        if invalid:
            lines.insert(0, self.t("ta_cfg_invalid"))
        screen = Screen(self.t(field.title), lines)
        screen.add(self.t("ta_cancel"), f"s:f:{code}")
        return screen

    async def propose(self, code: str, value: JsonValue) -> Screen:
        self.access.require("settings.write")
        before = await self.current(code)
        after = await self.label(code, value)
        return confirmation(
            self.t,
            self.access,
            f"cfg:{code}",
            self.t(
                "ta_cfg_verify",
                title=self.t(cfg.FIELDS[code].title),
                before=before,
                after=after,
            ),
            f"s:f:{code}",
            value=dumps(value, ensure_ascii=False),
        )

    async def topics(self) -> Screen:
        routes = await SettingsStore().get(self.db, defaults.ADMIN_TOPICS)
        screen = Screen(self.t("ta_cfg_topics"), [self.t("ta_cfg_topic_help")])
        for code, topic in cfg.TOPICS.items():
            title = self.t(f"ta_cfg_topic_{topic}")
            value = self.t("ta_enabled" if getattr(routes, topic) else "ta_cfg_unset")
            screen.add(self.t("ta_cfg_row", title=title, value=value), f"s:t:{code}")
        return self.back(screen, "s:g:reports")

    def destination(self, value: defaults.TopicDestination | None) -> str:
        if value is None:
            return self.t("ta_cfg_unset")
        return self.t("ta_topic_coordinates", chat_id=value.chat_id, topic_id=value.thread_id)

    async def topic(self, code: str, notice: str = "", *, edit: bool = False) -> Screen:
        topic = cfg.TOPICS[code]
        routes = await SettingsStore().get(self.db, defaults.ADMIN_TOPICS)
        destination = getattr(routes, topic)
        screen = Screen(
            self.t(f"ta_cfg_topic_{topic}"),
            [
                self.destination(destination),
                self.t(f"ta_cfg_topic_hint_{topic}"),
            ],
        )
        if notice:
            screen.lines.insert(0, notice)
        if edit:
            self.access.require("settings.write")
            self.access.stage(f"cfgroute:{code}")
            screen.lines.append(self.t("ta_cfg_topic_input"))
            screen.add(self.t("ta_cancel"), f"s:t:{code}")
            return screen
        if self.access.allows("settings.write"):
            screen.add(self.t("ta_cfg_destination"), f"s:te:{code}")
            if destination:
                screen.add(self.t("ta_cfg_topic_test"), f"s:tt:{code}")
                screen.add(self.t("ta_cfg_clear"), f"s:tc:{code}")
        return self.back(screen, "s:topics")

    async def topic_proposal(self, code: str, value: defaults.TopicDestination | None) -> Screen:
        self.access.require("settings.write")
        topic = cfg.TOPICS[code]
        routes = await SettingsStore().get(self.db, defaults.ADMIN_TOPICS)
        return confirmation(
            self.t,
            self.access,
            f"cfgtopic:{code}",
            self.t(
                "ta_cfg_verify",
                title=self.t(f"ta_cfg_topic_{topic}"),
                before=self.destination(getattr(routes, topic)),
                after=self.destination(value),
            ),
            f"s:t:{code}",
            value=value.model_dump_json() if value else "",
        )

    async def draft(self, action: str, raw: str) -> Screen:
        self.access.require("settings.read", "settings.write")
        kind, code = action.split(":", 1)
        try:
            if kind == "cfgroute":
                return await self.topic_proposal(code, cfg.parse_topic(raw))
            return await self.propose(code, cfg.parse(cfg.FIELDS[code], raw))
        except InvalidOperation:
            if kind == "cfgroute":
                return await self.topic(code, self.t("ta_cfg_invalid"), edit=True)
            return await self.edit(code, invalid=True)

    async def apply(self, action: str, raw: str) -> Screen:
        self.access.require("settings.read", "settings.write")
        kind, code = action.split(":", 1)
        if kind == "cfgtopic":
            destination = defaults.TopicDestination.model_validate_json(raw) if raw else None
            await cfg.save_topic(self.db, cfg.TOPICS[code], destination, self.access.actor)
            return await self.topic(code, self.t("ta_saved"))
        try:
            await cfg.save(self.db, code, loads(raw), self.access.actor)
        except InvalidPaymentOffsets:
            return await self.field(code, self.t("ta_cfg_offsets_invalid"))
        except InvalidOperation:
            return await self.field(code, self.t("ta_cfg_unavailable"))
        return await self.field(code, self.t("ta_saved"))

    async def follow(self, parts: list[str]) -> Screen:
        self.access.require("settings.read")
        match parts:
            case ["s", "g", group] if group in cfg.GROUPS:
                return self.group(group)
            case ["s", "g", group, offset] if group in cfg.GROUPS:
                return self.group(group, int(offset, 36))
            case ["s", "m"]:
                return await self.field("maint")
            case ["s", "f", code] if code in cfg.FIELDS:
                return await self.field(code)
            case ["s", "e", code] if code in cfg.FIELDS and cfg.FIELDS[code].kind not in (
                "choices",
                "plan",
            ):
                return await self.edit(code)
            case ["s", "o", code, index] if (
                code in cfg.FIELDS
                and index.isdecimal()
                and int(index) < len(cfg.FIELDS[code].choices)
            ):
                return await self.propose(code, cfg.FIELDS[code].choices[int(index)])
            case ["s", "clear", code] if code in cfg.FIELDS and cfg.FIELDS[code].kind in cfg.EMPTY:
                return await self.propose(code, cfg.EMPTY[cfg.FIELDS[code].kind])
            case ["s", "pg", offset]:
                return await self.field("trial", offset=int(offset, 36))
            case ["s", "plan", value]:
                self.access.require("settings.write")
                try:
                    plan = await cfg.require_trial(self.db, int(value, 36))
                except InvalidOperation:
                    return await self.field("trial", self.t("ta_cfg_unavailable"))
                return await self.propose("trial", plan.id)
            case ["s", "topics"]:
                return await self.topics()
            case ["s", "t", code] if code in cfg.TOPICS:
                return await self.topic(code)
            case ["s", "te", code] if code in cfg.TOPICS:
                return await self.topic(code, edit=True)
            case ["s", "tc", code] if code in cfg.TOPICS:
                return await self.topic_proposal(code, None)
            case ["s", "tt", code] if code in cfg.TOPICS:
                self.access.require("settings.write")
                accepted = await cfg.test_topic(self.db, cfg.TOPICS[code], self.access.actor)
                return await self.topic(
                    code, self.t("ta_cfg_topic_queued" if accepted else "ta_cfg_unset")
                )
            case _:
                return self.home()
