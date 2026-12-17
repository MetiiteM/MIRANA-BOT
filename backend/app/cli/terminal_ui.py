"""Numeric Textual terminal panel for the Mirana shell operator."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pyotp
from pydantic import SecretStr, ValidationError
from rich.cells import cell_len
from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, Static

from app.core.db import DATABASE_ERRORS
from app.core.errors import AppError, InvalidOperation
from app.core.units import BYTES_PER_GB
from app.panels.base import PanelError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.cli import control
    from app.services import checkout, defaults, orders

type Action = Callable[[], Awaitable[None]]
type Submit = Callable[[str], Awaitable[None]]
type Mutation = Callable[[AsyncSession], Awaitable[object]]
type Pick = Callable[[int], Awaitable[None]]
type Option = tuple[str, Action]

PAGE_SIZE = 7
CONSOLE_ERRORS = (ValidationError,) + DATABASE_ERRORS
WALLET_REASONS = ("Support adjustment", "Service compensation", "Manual correction")
ACCENT = "#6ed6eb"
MUTED = "#91a3b4"
WORDMARK = (
    "█   █   █████   ████     ███    █   █    ███",
    "██ ██     █     █   █   █   █   ██  █   █   █",
    "█ █ █     █     ████    █████   █ █ █   █████",
    "█   █     █     █  █    █   █   █  ██   █   █",
    "█   █   █████   █   █   █   █   █   █   █   █",
)


@dataclass(frozen=True, slots=True)
class Entry:
    label: str
    submit: Submit
    password: bool = False
    value: str = ""


@dataclass(frozen=True, slots=True)
class View:
    title: str
    lines: tuple[str, ...] = ()
    options: dict[str, Option] = field(default_factory=dict)
    entry: Entry | None = None
    enter: Action | None = None
    hints: dict[str, str] = field(default_factory=dict)


def _printable(text: str) -> str:
    return "".join(character for character in text if character.isprintable())


def _content(view: View, final_option: str, width: int) -> Text:
    rows = [Text(_printable(line)) for line in view.lines]
    labels = [(key, _printable(label)) for key, (label, _) in view.options.items()]
    if view.entry is None:
        labels.append(("0", final_option))
    hint_column = min(32, max((cell_len(label) for _, label in labels), default=0) + 6)
    for key, label in labels:
        line = Text.assemble((f" {key}) ", f"bold {ACCENT}"))
        line.append(label, style="bold" if key != "0" else "")
        if (
            (hint := view.hints.get(key))
            and line.cell_len < hint_column
            and width > hint_column + 8
        ):
            line.append(" " * (hint_column - line.cell_len) + hint, style=MUTED)
        rows.append(line)
    for row in rows:
        row.truncate(width, overflow="ellipsis")
    return Text("\n", no_wrap=True, overflow="crop").join(rows)


class TerminalPanel(App[int]):
    CSS = """
    Screen { background: transparent; height: auto; max-height: 100%; }
    #console { width: 78; max-width: 100%; height: auto; padding: 1 2; background: transparent; }
    #wordmark { height: 5; margin-bottom: 1; }
    #release, #rule, #path, #status { height: 1; }
    #path { margin-bottom: 1; }
    #scroll { height: auto; max-height: 12; margin: 0; }
    #body { height: auto; }
    #prompt { height: 1; margin-top: 1; background: transparent; }
    #prompt-label { width: auto; max-width: 65%; height: 1; }
    #entry { width: 1fr; height: 1; padding: 0; border: none; background: transparent; }
    #entry:focus { border: none; background: transparent; }
    #entry > .input--cursor { background: #6ed6eb; color: #10161f; }
    """
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, *, hosted: bool | None = None) -> None:
        super().__init__()
        self.hosted = bool(os.environ.get("MIRANA_HOST_PANEL")) if hosted is None else hosted
        release = Path(__file__).resolve().parents[3] / "VERSION"
        self.release = (
            release.read_text(encoding="ascii").strip()
            if release.is_file()
            else (version("mirana-bot"))
        )
        self.history: list[View] = []
        self.current = self.home()

    def compose(self) -> ComposeResult:
        with Vertical(id="console"):
            yield Static(Text("\n".join(WORDMARK), style=f"bold {ACCENT}"), id="wordmark")
            yield Static(id="release", markup=False)
            yield Static(id="rule", markup=False)
            yield Static(id="path", markup=False)
            with VerticalScroll(id="scroll"):
                yield Static(id="body", markup=False)
            with Horizontal(id="prompt"):
                yield Static(id="prompt-label", markup=False)
                yield Input(id="entry")
            yield Static(id="status", markup=False)

    def on_mount(self) -> None:
        self.redraw()

    def on_resize(self, event: events.Resize) -> None:
        self.render_view(event.size.width, event.size.height)

    def render_view(self, columns: int, rows: int) -> None:
        if not self.query("#console"):
            return
        width = max(1, min(columns, 78) - 4)
        view = self.current
        show_wordmark = not self.history and width >= 46 and rows >= 23
        self.query_one("#wordmark", Static).display = show_wordmark
        scope = "Server" if self.hosted else "Local"
        release = Text.assemble(("Mirana", "bold"), (f"  v{self.release}", ACCENT))
        release.append(f"   ·   {scope}", style=MUTED)
        self.query_one("#release", Static).update(release)
        self.query_one("#rule", Static).update(Text("─" * width, style="#435668"))
        path = Text()
        if self.history:
            path.append(" › ".join(item.title for item in self.history[-2:]) + " › ", MUTED)
        path.append(view.title, style="bold")
        path.truncate(width, overflow="ellipsis")
        self.query_one("#path", Static).update(path)
        self.query_one("#scroll", VerticalScroll).styles.max_height = max(
            2, min(12, rows - (12 if show_wordmark else 6))
        )
        final_option = "Back" if self.history else "Exit"
        self.query_one("#body", Static).update(_content(view, final_option, width))
        label = view.entry.label if view.entry else "Choose an option"
        if view.enter is not None:
            label += " [2]"
        self.query_one("#prompt-label", Static).update(Text(f"{label} › ", style=f"bold {ACCENT}"))

    def redraw(self, notice: str = "") -> None:
        self.render_view(self.size.width, self.size.height)
        status = self.query_one("#status", Static)
        prompt = self.query_one("#entry", Input)
        entry = self.current.entry
        status.display = bool(notice) or entry is not None
        status.update(
            Text(
                _printable(notice) if notice else "Esc Back",
                style="yellow" if notice else MUTED,
                overflow="ellipsis",
            )
        )
        prompt.value = ""
        prompt.restrict = None if entry else r"[0-9]?"
        prompt.max_length = 512 if entry else 1
        prompt.password = entry.password if entry else False
        prompt.value = entry.value if entry else ""
        prompt.focus()
        self.query_one("#scroll", VerticalScroll).scroll_home(animate=False)

    def navigate(self, view: View, *, replace: bool = False) -> None:
        if not replace:
            self.history.append(self.current)
        self.current = view
        self.redraw()

    async def back(self) -> None:
        if not self.history:
            self.exit(0)
            return
        self.current = self.history.pop()
        self.redraw()

    async def act(self, action: Action) -> None:
        try:
            await action()
        except (AppError, PanelError) as error:
            self.redraw(str(error))
        except CONSOLE_ERRORS as error:
            self.redraw(f"Operation failed ({type(error).__name__}).")

    async def on_key(self, event: events.Key) -> None:
        if event.key == "escape":
            event.stop()
            event.prevent_default()
            await self.back()

    @on(Input.Submitted)
    async def submitted(self, event: Input.Submitted) -> None:
        view = self.current
        if (entry := view.entry) is not None:
            await self.act(partial(entry.submit, event.value))
        elif event.value == "0":
            await self.back()
        elif (choice := view.options.get(event.value)) is not None:
            await self.act(choice[1])
        elif not event.value and view.enter is not None:
            await self.act(view.enter)
        elif event.value:
            self.redraw("Choose a number shown in the menu.")

    def home(self) -> View:
        return View(
            "Main menu",
            options={
                "1": ("Dashboard", self.dashboard),
                "2": ("Payments", partial(self.listing, "payments")),
                "3": ("Users", self.users),
                "4": ("Orders", partial(self.listing, "orders")),
                "5": ("Panels and servers", self.panel_menu),
                "6": ("Logs", self.logs),
                "7": ("Jobs and health", self.jobs),
                "8": ("Backups and updates", self.backups),
                "9": ("Settings and admins", self.settings),
            },
            hints={
                "1": "Sales, services and queue",
                "2": "Approve or reject receipts",
                "3": "Find users and adjust wallets",
                "4": "Track purchases and renewals",
                "5": "Register panels and see health",
                "6": "Service output and errors",
                "7": "Job queue and service status",
                "8": "Archive, restore and transfer",
                "9": "Domain, maintenance and admins",
            },
        )

    async def dashboard(self) -> None:
        from app.services import terminal

        lines = await transaction(terminal.dashboard)
        self.navigate(
            View(
                "Dashboard",
                lines,
                {"1": ("Service status and uptime", partial(self.host_action, 20))},
            )
        )

    async def users(self) -> None:
        self.navigate(
            View(
                "Users",
                options={
                    "1": ("Recent users", partial(self.listing, "users")),
                    "2": ("Find a user", self.search_users),
                },
            )
        )

    async def search_users(self) -> None:
        async def search(raw: str) -> None:
            await self.listing("users", search=raw.strip())

        self.navigate(View("Find a user", entry=Entry("Name, username or ID", search)))

    async def listing(
        self,
        kind: control.Listing,
        offset: int = 0,
        *,
        search: str | None = None,
        user_id: int | None = None,
        pick: Pick | None = None,
        replace: bool = False,
    ) -> None:
        from app.cli import control

        rows = await transaction(
            partial(control.records, kind=kind, offset=offset, search=search, user_id=user_id)
        )
        select_item = pick or partial(self.detail, kind)
        options: dict[str, Option] = {
            str(index): (row.label, partial(select_item, row.id))
            for index, row in enumerate(rows[:PAGE_SIZE], 1)
        }
        for key, change, label, show in (
            ("8", -PAGE_SIZE, "Previous page", offset > 0),
            ("9", PAGE_SIZE, "Next page", len(rows) > PAGE_SIZE),
        ):
            if show:
                options[key] = (
                    label,
                    partial(
                        self.listing,
                        kind,
                        offset + change,
                        search=search,
                        user_id=user_id,
                        pick=pick,
                        replace=True,
                    ),
                )
        self.navigate(
            View(
                kind.capitalize(),
                (f"Page {offset // PAGE_SIZE + 1}",) if rows else ("No records.",),
                options,
            ),
            replace=replace,
        )

    async def detail(self, kind: control.Listing, item_id: int) -> None:
        from app.cli import control
        from app.services import checkout, orders

        lines = await transaction(partial(control.describe, kind=kind, item_id=item_id))
        options: dict[str, Option] = {}
        match kind:
            case "payments":
                options = {
                    "1": ("Approve", partial(self.review, item_id, None)),
                    "2": ("Reject", partial(self.reject, item_id)),
                    "3": (
                        "Ask for a new receipt",
                        partial(self.review, item_id, checkout.Rejection.UNREADABLE),
                    ),
                    "4": (
                        "Open receipt review in the web panel",
                        partial(self.web_receipt, item_id),
                    ),
                }
            case "users":
                options = {
                    "1": ("Block", partial(self.user_status, item_id, "blocked")),
                    "2": ("Unblock", partial(self.user_status, item_id, "active")),
                    "3": ("Credit the wallet", partial(self.wallet, item_id)),
                    "4": ("Services", partial(self.listing, "services", user_id=item_id)),
                }
            case "jobs":
                options = {"1": ("Retry eligible job", partial(self.retry_job, item_id))}
            case "panels":
                options = {"1": ("Queue panel refresh", partial(self.refresh_panel, item_id))}
            case "services":
                options = {
                    "1": (
                        "Gift service days",
                        partial(self.adjustment, item_id, orders.OrderKind.ADD_DAYS),
                    ),
                    "2": (
                        "Gift traffic",
                        partial(self.adjustment, item_id, orders.OrderKind.ADD_TRAFFIC),
                    ),
                }
            case _:
                pass
        self.navigate(View("Record details", lines, options))

    async def mutate(
        self, message: str, change: Mutation, *, refresh: Action | None = None
    ) -> None:
        async def apply() -> None:
            await transaction(change)
            await self.back()
            if refresh is not None:
                await refresh()
            self.redraw("Saved.")

        self.navigate(
            View(
                "Confirm",
                (message,),
                {
                    "1": ("Yes", apply),
                    "2": ("No [default]", self.back),
                },
                enter=self.back,
            )
        )

    async def accept(self, message: str, action: Action) -> None:
        async def apply() -> None:
            await self.back()
            await action()

        self.navigate(
            View(
                "Confirm",
                (message,),
                {
                    "1": ("Yes", apply),
                    "2": ("No [default]", self.back),
                },
                enter=self.back,
            )
        )

    async def review(self, payment_id: int, reason: checkout.Rejection | None) -> None:
        from app.services import audit, checkout

        action = "Approve" if reason is None else f"Reject ({reason.value})"
        await self.mutate(
            f"{action} payment #{payment_id}?",
            partial(
                checkout.review_as,
                payment_id=payment_id,
                actor=audit.SYSTEM,
                rejection=reason,
            ),
        )

    async def reject(self, payment_id: int) -> None:
        from app.services import checkout

        self.navigate(
            View(
                "Rejection reason",
                options={
                    str(index): (
                        reason.value.capitalize(),
                        partial(self.review, payment_id, reason),
                    )
                    for index, reason in enumerate(checkout.Rejection, 1)
                },
            )
        )

    async def web_receipt(self, payment_id: int) -> None:
        from app.core.config import Settings

        config = Settings()
        origin = str(config.admin_origin or f"http://localhost:{config.api_port}").rstrip("/")
        self.navigate(
            View("Private receipt", (f"{origin}/payments", f"Select payment #{payment_id}."))
        )

    async def user_status(self, user_id: int, status: Literal["active", "blocked"]) -> None:
        from app.schemas.admin import UserUpdate
        from app.services import admin_data, audit

        await self.mutate(
            f"Set user #{user_id} to {status}?",
            partial(
                admin_data.update_user,
                user_id=user_id,
                change=UserUpdate(status=status),
                actor=audit.SYSTEM,
            ),
        )

    async def wallet(self, user_id: int) -> None:
        from app.cli import control

        async def custom(raw: str) -> None:
            await self.credit_reason(user_id, control.rial_value(raw))

        self.navigate(
            View(
                "Credit amount in Rial",
                options={
                    "1": ("100,000", partial(self.credit_reason, user_id, 100_000)),
                    "2": ("500,000", partial(self.credit_reason, user_id, 500_000)),
                    "3": ("1,000,000", partial(self.credit_reason, user_id, 1_000_000)),
                    "4": (
                        "Enter a different amount",
                        partial(
                            self.prompt,
                            "Credit amount",
                            Entry("Positive Rial amount", custom),
                        ),
                    ),
                },
            )
        )

    async def credit_reason(self, user_id: int, amount: int) -> None:
        from app.cli import control
        from app.services import terminal

        async def credit(reason: str) -> None:
            await self.mutate(
                f"Credit {amount:,} Rial to user #{user_id}?",
                partial(
                    terminal.credit,
                    user_id=user_id,
                    amount=amount,
                    reason=reason,
                    key=control.adjustment_key(),
                ),
            )

        self.navigate(
            View(
                "Adjustment reason",
                options={
                    str(index): (reason, partial(credit, reason))
                    for index, reason in enumerate(WALLET_REASONS, 1)
                },
            )
        )

    async def adjustment(
        self,
        service_id: int,
        kind: Literal[orders.OrderKind.ADD_DAYS, orders.OrderKind.ADD_TRAFFIC],
    ) -> None:
        from app.cli import control
        from app.services import orders, terminal

        days = kind == orders.OrderKind.ADD_DAYS
        amounts = (30, 60, 90) if days else (5, 10, 20)
        unit = "days" if days else "GB"

        async def choose(amount: int) -> None:
            await self.mutate(
                f"Gift {amount} {unit} to service #{service_id}?",
                partial(
                    terminal.extend,
                    service_id=service_id,
                    kind=kind,
                    amount=amount if days else amount * BYTES_PER_GB,
                    key=f"terminal-{control.adjustment_key()}",
                ),
            )

        self.navigate(
            View(
                "Service adjustment",
                options={
                    str(index): (f"{amount} {unit}", partial(choose, amount))
                    for index, amount in enumerate(amounts, 1)
                },
            )
        )

    async def retry_job(self, job_id: int) -> None:
        from app.services import admin_data, audit

        await self.mutate(
            f"Retry job #{job_id}?",
            partial(admin_data.retry_job, job_id=job_id, actor=audit.SYSTEM),
        )

    async def refresh_panel(self, panel_id: int) -> None:
        from app.services import admin_data, audit

        await self.mutate(
            f"Queue refresh for panel #{panel_id}?",
            partial(
                admin_data.sync_panel,
                panel_id=panel_id,
                actor=audit.SYSTEM,
            ),
        )

    async def prompt(self, title: str, entry: Entry) -> None:
        self.navigate(View(title, entry=entry))

    async def panel_menu(self) -> None:
        self.navigate(
            View(
                "Panels and servers",
                options={
                    "1": ("List panels and cached health", partial(self.listing, "panels")),
                    "2": ("Register a 3x-ui panel", self.new_panel),
                },
            )
        )

    async def new_panel(self) -> None:
        async def name(raw: str) -> None:
            if not raw.strip() or len(raw.strip()) > 128:
                raise InvalidOperation("Enter a panel name of 1–128 characters.")
            await self.panel_credentials(raw.strip())

        await self.prompt("Register a panel", Entry("Panel name", name))

    async def panel_credentials(self, name: str) -> None:
        from app.cli import control
        from app.core.config import Settings
        from app.core.security import SecretBox
        from app.panels.xui.config import XuiCredentials, base_url
        from app.services import audit, panels

        async def finish(values: Sequence[str]) -> None:
            url, username, password, totp = values
            credentials = XuiCredentials(
                username=SecretStr(username.strip()),
                password=SecretStr(password),
                totp_secret=SecretStr(totp.strip()) if totp.strip() else None,
                identity_key=SecretStr(control.adjustment_key()),
            )
            normalized = base_url(url.strip())
            cipher = SecretBox(Settings())
            await self.mutate(
                f"Save panel {name!r} and encrypt its credentials?",
                partial(
                    panels.register_xui,
                    name=name,
                    url=normalized,
                    credentials=credentials,
                    cipher=cipher,
                    actor=audit.SYSTEM,
                    is_staging=False,
                ),
            )

        fields = (
            ("Panel base URL", True),
            ("Panel username", True),
            ("Panel password", True),
            ("Panel TOTP key, or Enter to skip", True),
        )
        await self.fields("Register a panel", fields, finish)

    async def fields(
        self,
        title: str,
        fields: Sequence[tuple[str, bool]],
        submit: Callable[[Sequence[str]], Awaitable[None]],
        values: tuple[str, ...] = (),
    ) -> None:
        if not fields:
            await submit(values)
            return
        label, hidden = fields[0]

        async def next_field(value: str) -> None:
            await self.fields(title, fields[1:], submit, (*values, value))

        await self.prompt(title, Entry(label, next_field, password=hidden))

    async def logs(self) -> None:
        self.navigate(
            View(
                "Logs",
                options=self.host_options(
                    (
                        (21, "Live, all services"),
                        (22, "Web"),
                        (23, "Worker"),
                        (24, "Recent errors"),
                    )
                ),
            )
        )

    async def jobs(self) -> None:
        self.navigate(
            View(
                "Jobs and health",
                options={
                    "1": ("Queue and failed jobs", partial(self.listing, "jobs")),
                    "2": ("Panel health", partial(self.listing, "panels")),
                    "3": ("Service status and uptime", partial(self.host_action, 20)),
                    "4": ("Restart services", partial(self.host_action, 33)),
                },
            )
        )

    async def backups(self) -> None:
        self.navigate(
            View(
                "Backups and updates",
                options=self.host_options(
                    (
                        (25, "Create a backup"),
                        (26, "List and restore backups"),
                        (27, "Export"),
                        (28, "Import"),
                        (34, "Software updates"),
                        (30, "Rollback"),
                    )
                ),
            )
        )

    def host_options(self, options: Iterable[tuple[int, str]]) -> dict[str, Option]:
        return {
            str(index): (label, partial(self.host_action, code))
            for index, (code, label) in enumerate(options, 1)
        }

    async def host_action(self, code: int) -> None:
        if not self.hosted:
            self.redraw("This operation is available from miranabot on the Linux installation.")
            return
        self.exit(code)

    async def settings(self) -> None:
        self.navigate(
            View(
                "Settings and admins",
                options={
                    "1": ("Maintenance", self.maintenance),
                    "2": ("Administrator accounts", self.admins),
                    "3": ("Domain and TLS", partial(self.host_action, 31)),
                    "4": ("Telegram token and networking", partial(self.host_action, 32)),
                    "5": ("Bot content and plans", self.bot_content),
                },
            )
        )

    async def bot_content(self) -> None:
        self.navigate(
            View(
                "Bot content and plans",
                ("Changes take effect in the customer bot.",),
                {
                    "1": ("Plan availability", partial(self.content_listing, "plans")),
                    "2": ("Menu visibility", partial(self.content_listing, "menu")),
                    "3": ("Bot messages", self.content_texts),
                },
            )
        )

    async def content_listing(
        self,
        kind: Literal["plans", "menu"],
        offset: int = 0,
        *,
        replace: bool = False,
    ) -> None:
        from app.services import bot_management

        if kind == "plans":
            plans = await transaction(partial(bot_management.plans, offset=offset))
            rows = [(plan.id, plan.name, plan.enabled) for plan in plans]
        else:
            nodes = await transaction(partial(bot_management.menu, language="en", offset=offset))
            rows = [(node.id, label, node.enabled) for node, label in nodes]
        options: dict[str, Option] = {
            str(index): (
                f"{label}  [{('on' if enabled else 'off')}]",
                partial(self.content_availability, kind, item_id, label, enabled, offset),
            )
            for index, (item_id, label, enabled) in enumerate(rows[:PAGE_SIZE], 1)
        }
        if offset:
            options["8"] = (
                "Previous page",
                partial(
                    self.content_listing,
                    kind,
                    offset - PAGE_SIZE,
                    replace=True,
                ),
            )
        if len(rows) > PAGE_SIZE:
            options["9"] = (
                "Next page",
                partial(
                    self.content_listing,
                    kind,
                    offset + PAGE_SIZE,
                    replace=True,
                ),
            )
        title = "Plan availability" if kind == "plans" else "Menu visibility"
        self.navigate(
            View(
                title, (f"Page {offset // PAGE_SIZE + 1}",) if rows else ("No records.",), options
            ),
            replace=replace,
        )

    async def content_availability(
        self,
        kind: Literal["plans", "menu"],
        item_id: int,
        label: str,
        enabled: bool,
        offset: int,
    ) -> None:
        from app.services import audit, bot_management

        change = (
            partial(
                bot_management.set_plan, plan_id=item_id, enabled=not enabled, actor=audit.SYSTEM
            )
            if kind == "plans"
            else partial(
                bot_management.set_menu, node_id=item_id, enabled=not enabled, actor=audit.SYSTEM
            )
        )
        await self.mutate(
            f"{'Disable' if enabled else 'Enable'} {label}?",
            change,
            refresh=partial(self.content_listing, kind, offset, replace=True),
        )

    async def content_texts(self) -> None:
        from app.services import bot_management

        self.navigate(
            View(
                "Bot messages",
                options={
                    str(index): (
                        key.replace("_", " ").capitalize(),
                        partial(self.content_language, key),
                    )
                    for index, key in enumerate(bot_management.EDITABLE_TEXTS, 1)
                },
            )
        )

    async def content_language(self, key: str) -> None:
        self.navigate(
            View(
                key.replace("_", " ").capitalize(),
                options={
                    "1": ("Persian", partial(self.content_text, key, "fa")),
                    "2": ("English", partial(self.content_text, key, "en")),
                },
            )
        )

    async def content_text(
        self,
        key: str,
        language: defaults.Language,
        *,
        replace: bool = False,
    ) -> None:
        from app.services import audit, bot_management

        current = await transaction(partial(bot_management.text_value, key=key, lang=language))

        async def edit(value: str) -> None:
            clean = bot_management.validate_text(key, value)
            preview = clean[:160] + ("..." if len(clean) > 160 else "")
            await self.mutate(
                f"Replace {key} ({language}) with: {preview}",
                partial(
                    bot_management.set_text, key=key, lang=language, value=clean, actor=audit.SYSTEM
                ),
                refresh=partial(self.content_text, key, language, replace=True),
            )

        self.navigate(
            View(
                f"{key.replace('_', ' ').capitalize()} [{language}]",
                tuple(current[:1100].splitlines()),
                entry=Entry("New message", edit),
            ),
            replace=replace,
        )

    async def maintenance(self) -> None:
        from app.services import terminal

        async def enable(enabled: bool) -> None:
            await self.mutate(
                f"Turn manual maintenance {'on' if enabled else 'off'}?",
                partial(
                    terminal.maintenance,
                    enabled=enabled,
                ),
            )

        self.navigate(
            View(
                "Manual maintenance",
                options={
                    "1": ("Turn on", partial(enable, True)),
                    "2": ("Turn off", partial(enable, False)),
                },
            )
        )

    async def admins(self) -> None:
        self.navigate(
            View(
                "Administrator accounts",
                options={
                    "1": (
                        "Choose an administrator",
                        partial(self.listing, "admins", pick=self.admin_actions),
                    ),
                    "2": (
                        "Create an administrator",
                        partial(self.listing, "roles", pick=self.new_admin),
                    ),
                },
            )
        )

    async def admin_actions(self, admin_id: int) -> None:
        from app.core.config import Settings
        from app.core.security import SecretBox
        from app.services import terminal

        async def password(value: SecretStr) -> None:
            await self.mutate(
                f"Reset password for administrator #{admin_id} and revoke sessions?",
                partial(
                    terminal.recover_admin,
                    admin_id=admin_id,
                    password=value,
                ),
            )

        async def factor(seed: SecretStr, code: SecretStr) -> None:
            await self.mutate(
                f"Replace factors for administrator #{admin_id} and revoke sessions?",
                partial(
                    terminal.recover_admin,
                    admin_id=admin_id,
                    authenticator=(SecretBox(Settings()), seed, code),
                ),
            )

        async def revoke() -> None:
            await self.mutate(
                f"Revoke all sessions for administrator #{admin_id}?",
                partial(
                    terminal.recover_admin,
                    admin_id=admin_id,
                ),
            )

        self.navigate(
            View(
                f"Administrator #{admin_id}",
                options={
                    "1": ("Reset password", partial(self.choose_password, password)),
                    "2": ("Reset two-factor authentication", partial(self.choose_factor, factor)),
                    "3": ("Revoke sessions", revoke),
                },
            )
        )

    async def new_admin(self, role_id: int) -> None:
        from app.core.config import Settings
        from app.core.security import SecretBox
        from app.services import terminal

        async def username(name: str) -> None:
            async def password(value: SecretStr) -> None:
                async def factor(seed: SecretStr, code: SecretStr) -> None:
                    await self.mutate(
                        f"Create {name!r} with role #{role_id}?",
                        partial(
                            terminal.create_admin,
                            cipher=SecretBox(Settings()),
                            username=name.strip(),
                            role_id=role_id,
                            password=value,
                            seed=seed,
                            code=code,
                        ),
                    )

                await self.choose_factor(factor)

            await self.choose_password(password)

        await self.prompt("Create administrator", Entry("Administrator username", username))

    async def choose_password(
        self,
        callback: Callable[[SecretStr], Awaitable[None]],
    ) -> None:
        async def finish(values: Sequence[str]) -> None:
            password, repeated = values
            if len(password) < 12 or len(password) > 128 or password != repeated:
                raise InvalidOperation("Use matching passwords of 12–128 characters.")
            await callback(SecretStr(password))

        await self.fields("New password", (("Password", True), ("Repeat password", True)), finish)

    async def choose_factor(
        self,
        callback: Callable[[SecretStr, SecretStr], Awaitable[None]],
    ) -> None:
        seed = SecretStr(pyotp.random_base32())

        async def verify(value: str) -> None:
            if len(value) != 6 or not value.isascii() or not value.isdecimal():
                raise InvalidOperation("Enter a six-digit authenticator code.")
            await callback(seed, SecretStr(value))

        self.navigate(
            View(
                "New authenticator",
                ("Add a time-based account using this key.", seed.get_secret_value()),
                entry=Entry("Authenticator code", verify, password=True),
            )
        )


async def transaction[T](operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
    from app.cli.deployment import transaction as run

    return await run(operation)


if __name__ == "__main__":
    raise SystemExit(TerminalPanel().run(inline=True, mouse=False) or 0)
