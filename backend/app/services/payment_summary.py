from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import CommerceError
from app.core.money import format_money
from app.core.units import gibibytes
from app.models import Order, Payment, Service, User
from app.services import defaults, orders
from app.services.bot_content import clip_text, render_text
from app.services.settings import SettingsStore

_KNOWN_KINDS = frozenset({"new", "renew", "add_traffic", "add_days"})


@dataclass(frozen=True, slots=True)
class PaymentSummary:
    """Normalized customer, order, plan, and subscription summary for reviews and reports."""

    order_id: int | None
    order_kind: str | None
    is_topup: bool
    customer: str
    plan: str | None
    location: str | None
    days: int | None
    traffic_bytes: int | None
    service_id: int | None
    config_name: str | None


def _customer_label(user: User | None) -> str:
    if user is None:
        return "—"
    identity = str(user.telegram_id)
    name = " ".join((user.name or "").split())
    username = (user.username or "").strip().lstrip("@")
    parts: list[str] = []
    if name:
        parts.append(clip_text(name, 48))
    if username:
        handle = f"@{clip_text(username, 32)}"
        parts.append(f"({handle})" if parts else handle)
    if not parts:
        return identity
    return f"{' '.join(parts)} · {identity}"


async def describe(
    session: AsyncSession,
    *,
    payment: Payment | None = None,
    order: Order | None = None,
) -> PaymentSummary:
    """Resolve user, order, offer snapshot, and service config details for a payment or order."""
    if order is None and payment is not None:
        order_id = payment.order_id or payment.resume_order_id
        order = await session.get(Order, order_id) if order_id is not None else None
    user_id = (order.user_id if order is not None else None) or (
        payment.user_id if payment is not None else None
    )
    user = await session.get(User, user_id) if user_id is not None else None
    service = (
        await session.get(Service, order.service_id)
        if order is not None and order.service_id is not None
        else None
    )
    intent: orders.Intent | None = None
    if order is not None:
        try:
            intent = orders.intent_for(order)
        except CommerceError:
            intent = None
    snapshot = service.plan_snapshot if service is not None else {}
    snap_name = snapshot.get("name")
    snap_loc = snapshot.get("location")
    plan = intent.offer.name if intent else (str(snap_name).strip() if snap_name else None)
    location = intent.offer.location if intent else (str(snap_loc).strip() if snap_loc else None)
    service_config = service.config_name if service is not None else None
    intent_config = intent.config_name if intent is not None else None
    config_name = service_config or intent_config
    return PaymentSummary(
        order_id=order.id if order is not None else None,
        order_kind=order.kind if order is not None else None,
        is_topup=payment is not None and payment.kind == "wallet_topup",
        customer=_customer_label(user),
        plan=plan,
        location=location,
        days=intent.offer.days if intent else None,
        traffic_bytes=intent.offer.traffic_bytes if intent else None,
        service_id=service.id
        if service is not None
        else (order.service_id if order is not None else None),
        config_name=config_name,
    )


async def dual_amounts(
    session: AsyncSession,
    rials: int,
    language: defaults.Language,
    *,
    primary: defaults.Currency | None = None,
) -> tuple[str, str]:
    """Return ``(primary_formatted, secondary_formatted)`` for easy bank-receipt matching."""
    active: defaults.Currency = (
        primary
        if primary is not None
        else await SettingsStore().get(session, defaults.CURRENCY_DISPLAY)
    )
    secondary: defaults.Currency = "rial" if active == "toman" else "toman"
    primary_unit = await render_text(session, f"currency_{active}", language, html=False)
    secondary_unit = await render_text(session, f"currency_{secondary}", language, html=False)
    return (
        format_money(rials, active, label=primary_unit),
        format_money(rials, secondary, label=secondary_unit),
    )


async def format_fields(
    session: AsyncSession, summary: PaymentSummary, language: defaults.Language
) -> dict[str, str]:
    """Render concise localized display strings for receipt reviews and admin topic reports."""
    topup_label = await render_text(session, "order_kind_wallet_topup", language, html=False)
    if summary.order_kind in _KNOWN_KINDS:
        kind_label = await render_text(
            session, f"order_kind_{summary.order_kind}", language, html=False
        )
    else:
        kind_label = await render_text(session, "order_kind_order", language, html=False)

    if summary.is_topup:
        if summary.order_id is not None:
            subject = f"{topup_label} ({kind_label} #{summary.order_id})"
        else:
            subject = topup_label
    elif summary.order_id is not None:
        subject = f"{kind_label} · #{summary.order_id}"
    else:
        subject = kind_label

    plan_parts = [part for part in (summary.plan, summary.location) if part]
    plan_text = " · ".join(plan_parts) if plan_parts else "—"

    days_text = (
        await render_text(
            session, "stats_remaining_days", language, {"days": summary.days}, html=False
        )
        if summary.days is not None
        else ""
    )
    if summary.traffic_bytes is not None:
        quota_text = await render_text(
            session,
            "quantity_gib",
            language,
            {"amount": gibibytes(summary.traffic_bytes)},
            html=False,
        )
    elif summary.order_id is not None:
        quota_text = await render_text(session, "unlimited", language, html=False)
    else:
        quota_text = ""

    if summary.order_kind == "add_days":
        spec_parts = [days_text] if days_text else []
    elif summary.order_kind == "add_traffic":
        spec_parts = [quota_text] if quota_text else []
    else:
        spec_parts = [part for part in (days_text, quota_text) if part]
    specs_text = " · ".join(spec_parts) if spec_parts else "—"

    if summary.config_name:
        config_text = summary.config_name
    elif summary.service_id is not None:
        config_text = f"#{summary.service_id}"
    else:
        config_text = "—"

    return {
        "customer": clip_text(summary.customer, 96),
        "subject": clip_text(subject, 96),
        "plan": clip_text(plan_text, 120),
        "specs": clip_text(specs_text, 64),
        "config": clip_text(config_text, 64),
    }
