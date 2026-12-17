import json
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Exists, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.config import Settings
from app.core.config_name import full_name, random_tag
from app.core.db import lock_key
from app.core.errors import (
    CommerceError,
    ConfigNameTaken,
    IdempotencyConflict,
    InvalidOperation,
    TrialCooldown,
)
from app.core.money import require_amount
from app.jobs import queue
from app.models import Order, Panel, Payment, Service
from app.payments.card_to_card import REVIEW_STATES
from app.services import audit, catalog, defaults, discounts
from app.services.catalog import Offer
from app.services.settings import SettingsStore

PROVISION = "commerce.order"
ACTIVE_ADJUSTMENT = ("paid", "provisioning")
_TRANSITIONS = {
    "created": {"awaiting_payment", "cancelled", "expired"},
    "awaiting_payment": {"paid", "cancelled", "expired"},
    "paid": {"provisioning", "failed"},
    "provisioning": {"completed", "failed"},
}


class OrderKind(StrEnum):
    NEW = "new"
    RENEW = "renew"
    ADD_TRAFFIC = "add_traffic"
    ADD_DAYS = "add_days"


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    offer: Offer
    target_expiry: datetime | None = None
    target_traffic: int | None = None
    staging_only: bool = False
    config_name: str | None = None


def intent_for(order: Order) -> Intent:
    try:
        return Intent.model_validate_json(json.dumps(order.intent))
    except (ValidationError, TypeError, ValueError):
        raise CommerceError("The order has no valid provisioning snapshot.") from None


async def transition(session: AsyncSession, order: Order, target: str, actor: audit.Actor) -> None:
    current = order.status
    if current == target:
        return
    if target not in _TRANSITIONS.get(current, set()):
        raise CommerceError("The order cannot move to this state.")
    order.status = target
    await audit.log(
        session,
        actor=actor,
        action="order.transition",
        entity="order",
        entity_id=order.id,
        before={"status": current},
        after={"status": target},
    )


async def pending_adjustment(
    session: AsyncSession, service_id: int, *, except_order: int = 0
) -> bool:
    return (
        await session.scalar(
            select(Order.id)
            .where(
                Order.service_id == service_id,
                Order.id != except_order,
                or_(
                    Order.status.in_(ACTIVE_ADJUSTMENT),
                    and_(
                        Order.status == "awaiting_payment",
                        select(Payment.id)
                        .where(
                            Payment.order_id == Order.id,
                            or_(
                                Payment.status.in_(REVIEW_STATES),
                                and_(
                                    Payment.status == "pending",
                                    Payment.expires_at > func.clock_timestamp(),
                                ),
                            ),
                        )
                        .exists(),
                    ),
                ),
            )
            .limit(1)
        )
        is not None
    )


async def owned_service(
    session: AsyncSession,
    user_id: int,
    service_id: int,
    *,
    lock: bool = False,
    include_deleted: bool = False,
) -> Service:
    query = select(Service).where(Service.id == service_id, Service.user_id == user_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    service = await session.scalar(query)
    if service is None or (service.status == "deleted" and not include_deleted):
        raise CommerceError("No matching service belongs to this user.")
    return service


async def checkout_service(session: AsyncSession, order: Order, offer: Offer) -> Service | None:
    if order.kind == OrderKind.NEW:
        return None
    if order.service_id is None:
        raise CommerceError("The order has no service to adjust.")
    service = await owned_service(session, order.user_id, order.service_id, lock=True)
    if (
        service.deletion_requested
        or service.source == "external"
        or service.status not in {"active", "expired"}
        or await pending_adjustment(session, service.id, except_order=order.id)
    ):
        raise CommerceError("Another operation prevents this service adjustment.")
    if service.panel_id != offer.panel_id or service.location_id != offer.location_id:
        raise CommerceError("The order does not match the service location.")
    return service


def review_pending(order_id: int | InstrumentedAttribute[int]) -> Exists:
    return (
        select(Payment.id)
        .where(
            Payment.order_id == order_id,
            Payment.status.in_(REVIEW_STATES),
        )
        .exists()
    )


async def adjustment_offer(
    session: AsyncSession,
    telegram_id: int,
    service_id: int,
    kind: OrderKind,
) -> tuple[Service, Offer]:
    user = await catalog.user_for(session, telegram_id)
    service = await owned_service(session, user.id, service_id)
    if (
        service.status not in {"active", "expired"}
        or service.source == "external"
        or service.deletion_requested
        or not service.location_id
    ):
        raise CommerceError("This service cannot be adjusted now.")
    try:
        previous = Offer.model_validate(service.plan_snapshot)
    except ValidationError:
        raise CommerceError("This service has no compatible plan snapshot.") from None
    flags = await SettingsStore().get(session, defaults.BOT_FEATURE_FLAGS)
    visible = await catalog.offers(
        session,
        user,
        flags=frozenset(flags),
        plan_id=previous.plan_id,
        location_id=service.location_id,
        renewal=True,
    )
    if (
        not visible
        or visible[0].panel_id != service.panel_id
        or visible[0].inbound != previous.inbound
    ):
        raise CommerceError("The original plan is unavailable at the service location.")
    offer = visible[0]
    if kind == OrderKind.ADD_TRAFFIC and (not service.traffic_total or not offer.traffic_bytes):
        raise CommerceError("This service has no finite traffic extension.")
    if kind in {OrderKind.ADD_DAYS, OrderKind.RENEW} and service.expires_at is None:
        raise CommerceError("This service has no expiry to extend.")
    return service, offer


async def _existing_order(session: AsyncSession, key: str, user_id: int) -> Order | None:
    await lock_key(session, "order-key", key)
    order = await session.scalar(select(Order).where(Order.idempotency_key == key))
    if order is not None and order.user_id != user_id:
        raise IdempotencyConflict("This order key belongs to a different user.")
    return order


def _resolve_affix(mode: str, custom_value: str, random_length: int, invoice_id: int) -> str:
    if mode == "off":
        return ""
    if mode == "random_digits":
        return random_tag("digits", random_length)
    if mode == "random_alpha":
        return random_tag("alpha", random_length)
    if mode == "invoice":
        return str(invoice_id)
    return custom_value


async def _build_config_name(session: AsyncSession, requested_name: str, *, invoice_id: int) -> str:
    store = SettingsStore()
    prefix_mode = await store.get(session, defaults.CONFIG_PREFIX_MODE)
    suffix_mode = await store.get(session, defaults.CONFIG_SUFFIX_MODE)
    random_mode = await store.get(session, defaults.CONFIG_RANDOM_MODE)
    random_position = await store.get(session, defaults.CONFIG_RANDOM_POSITION)
    random_length = await store.get(session, defaults.CONFIG_RANDOM_LENGTH)
    prefix = _resolve_affix(
        prefix_mode, await store.get(session, defaults.CONFIG_PREFIX), random_length, invoice_id
    )
    suffix = _resolve_affix(
        suffix_mode, await store.get(session, defaults.CONFIG_SUFFIX), random_length, invoice_id
    )
    return full_name(
        prefix,
        requested_name,
        suffix,
        random_value=random_tag(random_mode, random_length),
        random_position=random_position,
    )


async def _reserve_config_name(
    session: AsyncSession, panel_id: int, order_id: int, name: str
) -> None:
    await lock_key(session, "config-name", f"{panel_id}:{name.casefold()}")
    matching_service = select(Service.id).where(
        Service.panel_id == panel_id,
        Service.status != "deleted",
        func.lower(Service.config_name) == name.lower(),
    )
    matching_order = select(Order.id).where(
        Order.id != order_id,
        Order.kind == OrderKind.NEW,
        Order.status == "awaiting_payment",
        or_(Order.expires_at.is_(None), Order.expires_at > func.now()),
        Order.intent["offer"]["panel_id"].as_string() == str(panel_id),
        func.lower(Order.intent["config_name"].as_string()) == name.lower(),
    )
    if await session.scalar(select(or_(matching_service.exists(), matching_order.exists()))):
        raise ConfigNameTaken("Choose another configuration name.")


async def _quote(
    session: AsyncSession,
    user_id: int,
    offer: Offer,
    key: str,
    kind: OrderKind,
    service_id: int | None = None,
    *,
    requested_name: str | None = None,
) -> Order:
    now = await queue.database_now(session)
    minutes = await SettingsStore().get(session, defaults.PAYMENT_WINDOW)
    order = Order(
        user_id=user_id,
        plan_id=offer.plan_id,
        kind=kind,
        service_id=service_id,
        amount=offer.price,
        final_amount=offer.price,
        is_trial=offer.is_trial,
        expires_at=now + timedelta(minutes=minutes),
        idempotency_key=key,
        intent=Intent(offer=offer, config_name=None).model_dump(mode="json"),
    )
    # The bot catches name conflicts to prompt again. Do not retain a draft on retry.
    async with session.begin_nested():
        session.add(order)
        await session.flush()
        if requested_name is not None:
            config_name = await _build_config_name(session, requested_name, invoice_id=order.id)
            await _reserve_config_name(session, offer.panel_id, order.id, config_name)
            order.intent = Intent(offer=offer, config_name=config_name).model_dump(mode="json")
            await session.flush()
    await transition(session, order, "awaiting_payment", audit.Actor("user", user_id))
    return order


async def quote_new(
    session: AsyncSession,
    telegram_id: int,
    plan_id: int,
    location_id: int,
    key: str,
    *,
    requested_name: str | None = None,
) -> Order:
    user = await catalog.user_for(session, telegram_id)
    existing = await _existing_order(session, key, user.id)
    if existing is not None:
        chosen = intent_for(existing).offer
        if (
            existing.kind == OrderKind.NEW
            and not existing.is_trial
            and (chosen.plan_id, chosen.location_id) == (plan_id, location_id)
        ):
            return existing
        raise IdempotencyConflict("The order key belongs to a different selection.")
    flags = await SettingsStore().get(session, defaults.BOT_FEATURE_FLAGS)
    available = await catalog.offers(
        session, user, flags=frozenset(flags), plan_id=plan_id, location_id=location_id
    )
    if not available:
        raise CommerceError("The selected offer is no longer available.")
    order = await _quote(
        session, user.id, available[0], key, OrderKind.NEW, requested_name=requested_name
    )
    welcome = await SettingsStore().get(session, defaults.WELCOME_DISCOUNT)
    if welcome:
        try:
            await discounts.apply(session, user, order.id, welcome, welcome_required=True)
        except InvalidOperation:
            pass
    return order


async def quote_adjustment(
    session: AsyncSession, telegram_id: int, service_id: int, kind: OrderKind, key: str
) -> Order:
    if kind == OrderKind.NEW:
        raise CommerceError("Select a supported service operation.")
    user = await catalog.user_for(session, telegram_id)
    existing = await _existing_order(session, key, user.id)
    if existing is not None:
        if (existing.kind, existing.service_id) == (kind, service_id):
            return existing
        raise IdempotencyConflict("The order key belongs to a different service operation.")
    service, offer = await adjustment_offer(session, telegram_id, service_id, kind)
    return await _quote(session, service.user_id, offer, key, kind, service.id)


async def rename_order_config(
    session: AsyncSession, telegram_id: int, order_id: int, requested_name: str
) -> Order:
    user = await catalog.user_for(session, telegram_id)
    order = await session.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update()
    )
    if (
        order is None
        or order.status != "awaiting_payment"
        or order.kind != OrderKind.NEW
        or order.is_trial
    ):
        raise CommerceError("This order cannot be renamed now.")
    current = intent_for(order)
    updated_name = await _build_config_name(session, requested_name, invoice_id=order.id)
    await _reserve_config_name(session, current.offer.panel_id, order.id, updated_name)
    order.intent = Intent(offer=current.offer, config_name=updated_name).model_dump(mode="json")
    await session.flush()
    return order


def dev_payments_allowed(settings: Settings) -> None:
    if settings.app_environment != "development" or not settings.enable_dev_payments:
        raise CommerceError("Simulated payments require explicit development configuration.")


async def mark_dev_paid(session: AsyncSession, order_id: int, settings: Settings) -> str:
    dev_payments_allowed(settings)
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise CommerceError("The development order was not found.")
    if order.status in {*ACTIVE_ADJUSTMENT, "completed"}:
        return order.status
    if order.status != "awaiting_payment":
        raise CommerceError("Only an awaiting order can be marked paid.")
    now = await queue.database_now(session)
    open_payment = await session.scalar(
        select(Payment.id)
        .where(
            Payment.order_id == order.id,
            or_(
                Payment.status.in_(REVIEW_STATES),
                and_(Payment.status == "pending", Payment.expires_at > now),
            ),
        )
        .limit(1)
    )
    if open_payment is not None:
        raise CommerceError("The order has a regular checkout in progress.")
    offer = intent_for(order).offer
    panel = await session.get(Panel, offer.panel_id)
    if panel is None or not panel.is_staging:
        raise CommerceError("Simulated payment can only provision an isolated staging panel.")
    await _confirm(session, order, now, audit.SYSTEM, staging_only=True)
    return order.status


def _extend_expiry(start: datetime, days: int) -> datetime:
    try:
        return start.astimezone(UTC).replace(microsecond=0) + timedelta(days=days)
    except OverflowError:
        raise CommerceError("The duration exceeds the supported calendar range.") from None


async def confirm_funded(
    session: AsyncSession,
    order: Order,
    actor: audit.Actor,
    *,
    received_at: datetime,
) -> None:
    if order.status != "awaiting_payment":
        raise CommerceError("Only an awaiting order can be paid.")
    await _confirm(
        session,
        order,
        await queue.database_now(session),
        actor,
        staging_only=False,
        received_at=received_at,
    )
    if order.status != "paid":
        raise CommerceError("The order payment window has expired.")


async def _confirm(
    session: AsyncSession,
    order: Order,
    now: datetime,
    actor: audit.Actor,
    *,
    staging_only: bool,
    received_at: datetime | None = None,
) -> None:
    if order.expires_at is not None and order.expires_at <= (received_at or now):
        await transition(session, order, "expired", actor)
        return
    snapshot = intent_for(order)
    offer = snapshot.offer
    service = await checkout_service(session, order, offer)
    expiry: datetime | None
    if service is None:
        expiry = _extend_expiry(now, offer.days)
        traffic = offer.traffic_bytes
        service = Service(
            user_id=order.user_id,
            panel_id=offer.panel_id,
            location_id=offer.location_id,
            remote_ref=f"pending:{order.id}",
            plan_snapshot=offer.model_dump(mode="json"),
            config_name=snapshot.config_name,
            expires_at=expiry,
            traffic_total=traffic,
        )
        session.add(service)
        await session.flush()
        order.service_id = service.id
    else:
        expiry = service.expires_at
        traffic = service.traffic_total
        if order.kind in {OrderKind.RENEW, OrderKind.ADD_DAYS}:
            if expiry is None:
                raise CommerceError("This service has no expiry to extend.")
            expiry = _extend_expiry(max(expiry, now), offer.days)
        if order.kind in {OrderKind.RENEW, OrderKind.ADD_TRAFFIC}:
            if traffic is not None and offer.traffic_bytes is not None:
                traffic += offer.traffic_bytes
                require_amount(traffic)
            elif order.kind == OrderKind.ADD_TRAFFIC:
                raise CommerceError("This service has no finite traffic limit to extend.")
            else:
                traffic = None
    order.intent = snapshot.model_copy(
        update={
            "target_expiry": expiry,
            "target_traffic": traffic,
            "staging_only": staging_only,
        }
    ).model_dump(mode="json")
    await transition(session, order, "paid", actor)
    await queue.enqueue(
        session, PROVISION, {"order_id": order.id}, dedupe_key=f"order:{order.id}", max_attempts=5
    )


async def gift_days(
    session: AsyncSession, telegram_id: int, service_id: int, days: int, key: str
) -> Order:
    return await gift_adjustment(session, telegram_id, service_id, OrderKind.ADD_DAYS, days, key)


async def gift_adjustment(
    session: AsyncSession,
    telegram_id: int,
    service_id: int,
    kind: Literal[OrderKind.ADD_DAYS, OrderKind.ADD_TRAFFIC],
    quantity: int,
    key: str,
) -> Order:
    require_amount(quantity)
    if not quantity:
        raise CommerceError("Enter a positive adjustment.")
    service, offer = await adjustment_offer(session, telegram_id, service_id, kind)
    field = "days" if kind == OrderKind.ADD_DAYS else "traffic_bytes"
    gift = offer.model_copy(update={field: quantity, "price": 0})
    order = await _quote(session, service.user_id, gift, key, kind, service.id)
    if order.status in {*ACTIVE_ADJUSTMENT, "completed"}:
        return order
    await confirm_funded(
        session, order, audit.SYSTEM, received_at=await queue.database_now(session)
    )
    return order


async def claim_trial(
    session: AsyncSession,
    telegram_id: int,
    key: str,
    *,
    development: bool,
    requested_name: str | None = None,
) -> Order:
    user = await catalog.user_for(session, telegram_id)
    existing = await _existing_order(session, key, user.id)
    if existing is not None:
        if existing.is_trial:
            return existing
        raise IdempotencyConflict("The key belongs to a paid offer.")
    await lock_key(session, "trial-user", str(user.id))
    store = SettingsStore()
    plan_id = await store.get(session, defaults.TRIAL_PLAN_ID)
    if plan_id is None:
        raise CommerceError("Trial orders are currently unavailable.")
    now = await queue.database_now(session)
    cooldown = await store.get(session, defaults.TRIAL_COOLDOWN_HOURS)
    earliest = datetime.min.replace(tzinfo=UTC)
    cooldown_delta = min(now - earliest, timedelta(hours=cooldown))
    recent = await session.scalar(
        select(Order.id)
        .where(
            Order.user_id == user.id,
            Order.is_trial,
            or_(
                Order.created_at > now - cooldown_delta,
                Order.status.in_(ACTIVE_ADJUSTMENT),
            ),
        )
        .limit(1)
    )
    if recent is not None:
        raise TrialCooldown("A trial has already been used within the cooldown period.")
    flags = await store.get(session, defaults.BOT_FEATURE_FLAGS)
    choices = await catalog.offers(
        session, user, flags=frozenset(flags), plan_id=plan_id, trial=True
    )
    if not choices:
        raise CommerceError("The configured trial offer is unavailable.")
    offer = choices[0]
    panel = await session.get(Panel, offer.panel_id)
    if panel is None or development and not panel.is_staging:
        raise CommerceError("Development trials require a staging panel.")
    order = await _quote(session, user.id, offer, key, OrderKind.NEW, requested_name=requested_name)
    await _confirm(session, order, now, audit.Actor("user", user.id), staging_only=development)
    return order
