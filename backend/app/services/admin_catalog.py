from secrets import token_urlsafe

from pydantic import SecretStr, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import InvalidOperation, NotFound
from app.core.money import require_amount
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Location, Panel, PanelInbound, Plan, PlanLocation, Service
from app.panels.base import Capability, PanelConfigurationError, PanelHealth
from app.panels.xui.config import XuiCredentials, base_url, parse_credentials
from app.schemas.admin import LocationValue, PanelValue, PlanValue
from app.services import audit, catalog, panels, provisioning


class PanelRegistrationError(InvalidOperation):
    """A safe field identifier for a rejected panel registration."""

    def __init__(self, field: str) -> None:
        self.code = f"panel_invalid_{field}"
        super().__init__(self.code)


class CatalogInputError(InvalidOperation):
    """A safe reason code for a rejected catalog edit."""

    def __init__(self, reason: str, message: str) -> None:
        self.code = f"catalog_{reason}"
        super().__init__(message)


async def require_sale_destination(db: AsyncSession, location_ids: list[int]) -> None:
    if not await catalog.has_sale_destination(db, location_ids):
        raise CatalogInputError(
            "destination_required", "Select at least one destination ready for sales."
        )


def _validate_plan_price(price: int, is_trial: bool) -> None:
    if is_trial and price != 0:
        raise CatalogInputError("trial_price", "A trial plan must have zero price.")


def require_family_price(price: int, is_trial: bool, tags: list[str]) -> None:
    if not is_trial and price == 0 and catalog.has_family_tag(tags):
        raise CatalogInputError("family_price_required", "Set a price before publishing this plan.")


async def set_plan_price(db: AsyncSession, plan_id: int, price: int, actor: audit.Actor) -> None:
    require_amount(price)
    plan = await db.get(Plan, plan_id, with_for_update=True, populate_existing=True)
    if plan is None:
        raise NotFound("Plan not found.")
    _validate_plan_price(price, plan.is_test)
    if plan.enabled:
        require_family_price(price, plan.is_test, plan.tags)
    if plan.price == price:
        return
    await audit.log(
        db,
        actor=actor,
        action="plan.update",
        entity="plan",
        entity_id=plan.id,
        before={"price": plan.price},
        after={"price": price},
    )
    plan.price = price


async def save_plan(
    db: AsyncSession,
    data: PlanValue,
    actor: audit.Actor,
    *,
    plan_id: int | None = None,
) -> Plan:
    ids = sorted(set(data.location_ids))
    found = list(await db.scalars(select(Location.id).where(Location.id.in_(ids))))
    if len(found) != len(ids):
        raise CatalogInputError("location_unavailable", "A selected location is unavailable.")
    _validate_plan_price(data.price, data.is_test)
    if data.enabled:
        require_family_price(data.price, data.is_test, data.tags)
        await require_sale_destination(db, ids)
    fields = data.model_dump(exclude={"visibility", "location_ids"})
    if plan_id and "link_delivery" not in data.model_fields_set:
        fields.pop("link_delivery", None)
    fields["visibility_json"] = data.visibility.model_dump(mode="json")
    plan = await db.get(Plan, plan_id, with_for_update=True) if plan_id else Plan(**fields)
    if plan is None:
        raise NotFound("Plan not found.")
    if plan_id:
        for key, value in fields.items():
            setattr(plan, key, value)
        await db.execute(delete(PlanLocation).where(PlanLocation.plan_id == plan.id))
    else:
        db.add(plan)
        await db.flush()
    db.add_all(PlanLocation(plan_id=plan.id, location_id=location_id) for location_id in ids)
    await audit.log(
        db,
        actor=actor,
        action="plan.update" if plan_id else "plan.create",
        entity="plan",
        entity_id=plan.id,
        after={
            "enabled": plan.enabled,
            "location_ids": list(ids),
            "link_delivery": plan.link_delivery,
        },
    )
    return plan


async def save_location(
    db: AsyncSession,
    data: LocationValue,
    actor: audit.Actor,
    *,
    location_id: int | None = None,
) -> Location:
    inbound = await db.get(PanelInbound, data.panel_inbound_id)
    if inbound is None or inbound.panel_id != data.panel_id:
        raise CatalogInputError(
            "inbound_mismatch", "The inbound does not belong to the chosen panel."
        )
    fields = data.model_dump()
    location = (
        await db.get(Location, location_id, with_for_update=True)
        if location_id
        else Location(**fields)
    )
    if location is None:
        raise NotFound("Location not found.")
    if location_id:
        for key, value in fields.items():
            setattr(location, key, value)
    else:
        db.add(location)
        await db.flush()
    await audit.log(
        db,
        actor=actor,
        action="location.update" if location_id else "location.create",
        entity="location",
        entity_id=location.id,
        after={"panel_id": location.panel_id},
    )
    return location


async def disable_catalog(db: AsyncSession, item: Plan | Location, actor: audit.Actor) -> None:
    if item.enabled:
        item.enabled = False
        entity = "plan" if isinstance(item, Plan) else "location"
        await audit.log(
            db, actor=actor, action=f"{entity}.disable", entity=entity, entity_id=item.id
        )


async def add_panel(
    db: AsyncSession, data: PanelValue, cipher: SecretBox, actor: audit.Actor
) -> Panel:
    if not data.name.strip():
        raise PanelRegistrationError("name")
    try:
        url = base_url(data.base_url.get_secret_value())
    except PanelConfigurationError:
        raise PanelRegistrationError("base_url") from None
    try:
        credentials = XuiCredentials(
            username=data.username,
            password=data.password,
            session_cookie=data.session_cookie,
            totp_secret=data.totp_secret,
            proxy_url=data.proxy_url,
            subscription_base_url=data.subscription_base_url.get_secret_value()
            if data.subscription_base_url
            else None,
            identity_key=SecretStr(token_urlsafe(32)),
        )
    except PanelConfigurationError:
        raise PanelRegistrationError("subscription_url") from None
    except ValidationError as error:
        loc = error.errors(include_input=False, include_context=False, include_url=False)[0]["loc"]
        key = loc[0] if loc else None
        field = (
            key
            if isinstance(key, str) and key in ("session_cookie", "totp_secret", "proxy_url")
            else "auth"
        )
        raise PanelRegistrationError(field) from None
    panel_id = await panels.register_xui(
        db,
        name=data.name,
        url=url,
        credentials=credentials,
        cipher=cipher,
        actor=actor,
        is_staging=data.is_staging,
    )
    return await db.get_one(Panel, panel_id)


async def panel_health(panel: Panel, cipher: SecretBox) -> PanelHealth:
    async with panels.driver_for(panel, cipher) as driver:
        return await driver.health()


async def set_subscription_base(
    db: AsyncSession, panel_id: int, value: SecretStr, cipher: SecretBox, actor: audit.Actor
) -> Panel:
    try:
        url = base_url(value.get_secret_value(), secure_only=False)
    except PanelConfigurationError:
        raise PanelRegistrationError("subscription_url") from None
    await lock_key(db, "panel-config", str(panel_id))
    panel = await db.get(Panel, panel_id, with_for_update=True)
    if panel is None:
        raise NotFound("Panel not found.")
    if panel.type != "xui":
        raise InvalidOperation("This operation requires a 3x-ui panel.")
    credentials = parse_credentials(cipher.decrypt(panel.credentials_enc))
    if credentials.subscription_base_url != url:
        updated = credentials.model_copy(update={"subscription_base_url": url})
        panel.credentials_enc = cipher.encrypt(updated.plaintext_for_encryption())
        panel.capabilities_json = sorted({*panel.capabilities_json, Capability.SUB_URL.value})
        await audit.log(
            db,
            actor=actor,
            action="panel.subscription_base_update",
            entity="panel",
            entity_id=panel.id,
            before={"configured": credentials.subscription_base_url is not None},
            after={"configured": True},
        )
    return panel


async def resync_panel(
    db: AsyncSession, panel_id: int, cipher: SecretBox, actor: audit.Actor
) -> Panel:
    await lock_key(db, "panel-config", str(panel_id))
    panel = await db.get(Panel, panel_id, with_for_update=True)
    if panel is None:
        raise NotFound("Panel not found.")
    async with panels.driver_for(panel, cipher) as driver:
        health = await driver.health()
        inbounds = await driver.list_inbounds()
        panel.capabilities_json = sorted(item.value for item in driver.capabilities)
    now = await queue.database_now(db)
    for inbound in inbounds:
        statement = insert(PanelInbound).values(
            panel_id=panel.id,
            inbound_ref=inbound.id,
            label=inbound.name or inbound.id,
            protocol_notes=inbound.protocol,
            port=inbound.port,
            enabled=inbound.enabled,
        )
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=["panel_id", "inbound_ref"],
                set_={
                    "label": inbound.name or inbound.id,
                    "protocol_notes": inbound.protocol,
                    "port": inbound.port,
                    "enabled": inbound.enabled,
                },
            )
        )
    previous = await db.scalars(select(PanelInbound).where(PanelInbound.panel_id == panel.id))
    seen = {inbound.id for inbound in inbounds}
    for entry in previous:
        if entry.inbound_ref not in seen:
            entry.enabled = False
    panel.status, panel.version, panel.scanned_at = health.state, health.core_version, now
    await queue.enqueue(
        db,
        provisioning.SYNC,
        {"panel_id": panel.id},
        dedupe_key=f"admin-panel-resync:{panel.id}:{int(now.timestamp()) // 60}",
        max_attempts=2,
    )
    await audit.log(
        db,
        actor=actor,
        action="panel.resync",
        entity="panel",
        entity_id=panel.id,
        after={"inbound_count": len(inbounds), "status": panel.status},
    )
    return panel


async def delete_panel(db: AsyncSession, panel_id: int, actor: audit.Actor) -> None:
    await lock_key(db, "panel-config", str(panel_id))
    panel = await db.get(Panel, panel_id, with_for_update=True)
    if panel is None:
        raise NotFound("Panel not found.")
    if (
        await db.scalar(select(Location.id).where(Location.panel_id == panel.id).limit(1))
        is not None
    ):
        raise InvalidOperation("Remove the panel's location references first.")
    if await db.scalar(select(Service.id).where(Service.panel_id == panel.id).limit(1)) is not None:
        raise InvalidOperation("A panel with service records cannot be removed.")
    await db.execute(delete(PanelInbound).where(PanelInbound.panel_id == panel.id))
    await db.delete(panel)
    await audit.log(db, actor=actor, action="panel.delete", entity="panel", entity_id=panel_id)
