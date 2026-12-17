"""Scriptable server console commands shared with the numerical panel."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

import pyotp
import typer
from pydantic import SecretStr, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.deployment import transaction
from app.core.config import Settings
from app.core.db import DATABASE_ERRORS
from app.core.errors import AppError, InvalidOperation, NotFound
from app.core.logging import redact_text
from app.core.security import SecretBox
from app.core.units import gigabytes
from app.models import Admin, Job, Order, Panel, Payment, Receipt, Role, Service, User
from app.schemas.admin import UserUpdate
from app.services import admin_data, audit, checkout, terminal

type Listing = Literal[
    "payments", "users", "orders", "panels", "jobs", "admins", "roles", "services"
]
type Record = Admin | Job | Order | Panel | Payment | Role | Service | User

CONSOLE_ERRORS = (ValidationError,) + DATABASE_ERRORS


@dataclass(frozen=True, slots=True)
class Row:
    id: int
    label: str


def _summary(record: Record) -> str:
    match record:
        case Admin():
            return f"{record.username} · {record.status}"
        case Job():
            return f"{record.type} · {record.status} · {record.attempts}/{record.max_attempts}"
        case Order():
            return f"{record.kind} · {record.status} · {record.final_amount:,} Rial"
        case Panel():
            return f"{record.name} · {record.health_state} · {record.type}"
        case Payment():
            return f"{record.status} · {record.unique_amount or record.amount:,} Rial"
        case Role():
            return record.label
        case Service():
            return f"{record.status} · {gigabytes(record.traffic_used_cached)} GB used"
        case User():
            return f"{record.name or record.username or record.telegram_id} · {record.status}"


async def records(
    db: AsyncSession,
    kind: Listing,
    *,
    offset: int = 0,
    limit: int = 8,
    search: str | None = None,
    user_id: int | None = None,
) -> list[Row]:
    rows: Sequence[Record]
    match kind:
        case "payments":
            rows = (
                await db.scalars(
                    select(Payment)
                    .where(Payment.status.in_(("receipt_submitted", "needs_review")))
                    .order_by(Payment.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).all()
        case "users":
            query = select(User).order_by(User.id.desc()).offset(offset).limit(limit)
            if search:
                term = search.strip()[:120]
                if term.isascii() and term.isdecimal() and len(term) <= 19 and int(term) < 2**63:
                    query = query.where(or_(User.id == int(term), User.telegram_id == int(term)))
                else:
                    query = query.where(
                        or_(
                            User.name.icontains(term, autoescape=True),
                            User.username.icontains(term.lstrip("@"), autoescape=True),
                        )
                    )
            rows = (await db.scalars(query)).all()
        case "orders":
            rows = (
                await db.scalars(
                    select(Order).order_by(Order.id.desc()).offset(offset).limit(limit)
                )
            ).all()
        case "panels":
            rows = (
                await db.scalars(select(Panel).order_by(Panel.id).offset(offset).limit(limit))
            ).all()
        case "jobs":
            rows = (
                await db.scalars(select(Job).order_by(Job.id.desc()).offset(offset).limit(limit))
            ).all()
        case "admins":
            rows = (
                await db.scalars(select(Admin).order_by(Admin.id).offset(offset).limit(limit))
            ).all()
        case "roles":
            rows = (
                await db.scalars(select(Role).order_by(Role.id).offset(offset).limit(limit))
            ).all()
        case "services":
            rows = (
                await db.scalars(
                    select(Service)
                    .where(Service.user_id == user_id)
                    .order_by(Service.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).all()
    return [Row(row.id, f"#{row.id}  {redact_text(_summary(row))}") for row in rows]


async def describe(db: AsyncSession, kind: Listing, item_id: int) -> tuple[str, ...]:
    match kind:
        case "payments":
            payment = await db.get(Payment, item_id)
            if payment is not None:
                receipt = await db.scalar(
                    select(Receipt)
                    .where(Receipt.payment_id == item_id)
                    .order_by(Receipt.id.desc())
                    .limit(1)
                )
                observed = (
                    f"{receipt.observed_amount:,} Rial"
                    if receipt and receipt.observed_amount is not None
                    else "Unavailable"
                )
                risk = (
                    ", ".join(receipt.risk_flags)
                    if receipt and receipt.risk_flags
                    else "None recorded"
                )
                return (
                    f"Payment #{payment.id} · {payment.status} · User #{payment.user_id}",
                    f"Expected: {payment.unique_amount or payment.amount:,} Rial",
                    f"OCR amount: {observed}",
                    f"Risk flags: {redact_text(risk)}",
                )
        case "users":
            user = await db.get(User, item_id)
            if user is not None:
                return (
                    f"User #{user.id} · {redact_text(_summary(user))}",
                    f"Wallet balance: {user.balance_cached:,} Rial",
                )
        case "orders":
            order = await db.get(Order, item_id)
            if order is not None:
                return (
                    f"Order #{order.id} · {_summary(order)}",
                    f"User #{order.user_id} · Plan #{order.plan_id}"
                    f" · Service #{order.service_id or '–'}",
                    f"Subtotal: {order.amount:,} Rial · Discount: {order.discount:,} Rial",
                )
        case "jobs":
            job = await db.get(Job, item_id)
            if job is not None:
                return (
                    f"Job #{job.id} · {_summary(job)}",
                    f"Last error: {redact_text(job.last_error or '–')}",
                )
        case "panels":
            panel = await db.get(Panel, item_id)
            if panel is not None:
                return (
                    f"Panel #{panel.id} · {redact_text(_summary(panel))}",
                    f"Version: {redact_text(panel.version or '–')}"
                    f" · Latency: {panel.health_latency_ms or '–'} ms",
                )
        case "services":
            service = await db.get(Service, item_id)
            if service is not None:
                return (
                    f"Service #{service.id} · {_summary(service)}",
                    f"User #{service.user_id} · Panel #{service.panel_id}",
                )
        case _:
            pass
    raise NotFound("Record not found.")


def run[T](operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
    try:
        return asyncio.run(transaction(operation))
    except AppError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    except CONSOLE_ERRORS as error:
        typer.echo(f"Console operation failed ({type(error).__name__}).", err=True)
        raise typer.Exit(1) from None


def _confirm(message: str, yes: bool = False) -> bool:
    return yes or typer.prompt(f"{message} 1 yes / 2 no", default="2") == "1"


def _password() -> SecretStr:
    return SecretStr(
        typer.prompt("New password (12–128 characters)", hide_input=True, confirmation_prompt=True)
    )


def _authenticator() -> tuple[SecretBox, SecretStr, SecretStr]:
    cipher = SecretBox(Settings())
    seed = SecretStr(pyotp.random_base32())
    typer.echo("Set up a new time-based account in your authenticator using this key.")
    typer.echo(seed.get_secret_value())
    return cipher, seed, SecretStr(typer.prompt("New authenticator code", hide_input=True).strip())


def list_rows(kind: Listing, search: str | None = None, page: int = 1) -> None:
    for row in run(lambda db: records(db, kind, search=search, offset=(page - 1) * 7, limit=7)):
        typer.echo(row.label)


def register(
    app: typer.Typer,
    panel: typer.Typer,
    payments: typer.Typer,
) -> None:
    admin = typer.Typer(no_args_is_help=True, help="Manage administrators and recovery.")
    users = typer.Typer(no_args_is_help=True, help="Find and manage bot users.")
    jobs = typer.Typer(no_args_is_help=True, help="Inspect and retry operational jobs.")
    maintenance = typer.Typer(no_args_is_help=True, help="Manage manual maintenance mode.")
    for name, commands in (
        ("admin", admin),
        ("users", users),
        ("jobs", jobs),
        ("maintenance", maintenance),
    ):
        app.add_typer(commands, name=name)

    @app.command("status")
    def status() -> None:
        for line in run(terminal.dashboard):
            typer.echo(line)

    @admin.command("list")
    def admins(page: int = typer.Option(1, min=1)) -> None:
        list_rows("admins", page=page)

    @admin.command("roles")
    def roles(page: int = typer.Option(1, min=1)) -> None:
        list_rows("roles", page=page)

    @admin.command("create")
    def create(username: str, role_id: int, yes: bool = False) -> None:
        if _confirm(f"Create {username!r} with role #{role_id}?", yes):
            password = _password()
            cipher, seed, code = _authenticator()
            identifier = run(
                lambda db: terminal.create_admin(
                    db, cipher, username, role_id, password, seed, code
                )
            )
            typer.echo(f"Created administrator #{identifier}.")

    @admin.command("reset-password")
    def password_reset(admin_id: int, yes: bool = False) -> None:
        if _confirm(f"Reset the password and revoke sessions for administrator #{admin_id}?", yes):
            password = _password()
            run(lambda db: terminal.recover_admin(db, admin_id, password=password))

    @admin.command("reset-2fa")
    def factor_reset(admin_id: int, yes: bool = False) -> None:
        if _confirm(
            f"Replace second factors and revoke sessions for administrator #{admin_id}?", yes
        ):
            authenticator = _authenticator()
            run(lambda db: terminal.recover_admin(db, admin_id, authenticator=authenticator))

    @admin.command("revoke-sessions")
    def revoke(admin_id: int, yes: bool = False) -> None:
        if _confirm(f"Revoke all sessions for administrator #{admin_id}?", yes):
            run(lambda db: terminal.recover_admin(db, admin_id))

    @maintenance.command("on")
    def maintenance_on(yes: bool = False) -> None:
        if _confirm("Enable manual maintenance?", yes):
            run(lambda db: terminal.maintenance(db, True))

    @maintenance.command("off")
    def maintenance_off(yes: bool = False) -> None:
        if _confirm("Disable manual maintenance?", yes):
            run(lambda db: terminal.maintenance(db, False))

    @panel.command("list")
    def panels(page: int = typer.Option(1, min=1)) -> None:
        list_rows("panels", page=page)

    @payments.command("pending")
    def pending(page: int = typer.Option(1, min=1)) -> None:
        list_rows("payments", page=page)

    @payments.command("approve")
    def approve(payment_id: int, yes: bool = False) -> None:
        if _confirm(f"Approve payment #{payment_id}?", yes):
            payment = run(lambda db: checkout.review_as(db, payment_id, audit.SYSTEM, None))
            typer.echo(payment.status)

    @payments.command("reject")
    def reject(payment_id: int, reason: checkout.Rejection, yes: bool = False) -> None:
        if _confirm(f"Reject payment #{payment_id} ({reason.value})?", yes):
            payment = run(lambda db: checkout.review_as(db, payment_id, audit.SYSTEM, reason))
            typer.echo(payment.status)

    @users.command("find")
    def find(search: str = "", page: int = typer.Option(1, min=1)) -> None:
        list_rows("users", search=search, page=page)

    @users.command("block")
    def block(user_id: int, yes: bool = False) -> None:
        if _confirm(f"Block user #{user_id}?", yes):
            run(
                lambda db: admin_data.update_user(
                    db, user_id, UserUpdate(status="blocked"), audit.SYSTEM
                )
            )

    @users.command("unblock")
    def unblock(user_id: int, yes: bool = False) -> None:
        if _confirm(f"Unblock user #{user_id}?", yes):
            run(
                lambda db: admin_data.update_user(
                    db, user_id, UserUpdate(status="active"), audit.SYSTEM
                )
            )

    @users.command("credit")
    def credit(user_id: int, amount: int, reason: str, key: str, yes: bool = False) -> None:
        if amount <= 0:
            raise typer.BadParameter("Enter a positive Rial amount.")
        if _confirm(f"Credit {amount:,} Rial to user #{user_id}?", yes):
            balance = run(lambda db: terminal.credit(db, user_id, amount, reason, key))
            typer.echo(f"Balance: {balance:,} Rial.")

    @jobs.command("list")
    def list_jobs(page: int = typer.Option(1, min=1)) -> None:
        list_rows("jobs", page=page)

    @jobs.command("retry")
    def retry(job_id: int, yes: bool = False) -> None:
        if _confirm(f"Retry job #{job_id}?", yes):
            run(lambda db: admin_data.retry_job(db, job_id, audit.SYSTEM))


def rial_value(raw: str) -> int:
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 18 or int(raw) <= 0:
        raise InvalidOperation("Enter the positive Rial amount using digits.")
    return int(raw)


def adjustment_key() -> str:
    return uuid4().hex
