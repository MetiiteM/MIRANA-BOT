import logging
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.deps import DB, Client, require, signed_in
from app.api.admin.query import PathId, Slice, one, page
from app.models import BankCard, Location, Panel, PanelInbound, Plan, PlanLocation
from app.panels.base import (
    PanelAuthenticationError,
    PanelConfigurationError,
    PanelConflict,
    PanelError,
    PanelUnavailable,
)
from app.schemas import admin as schema
from app.services import admin_auth, admin_catalog, bank_cards, catalog

router = APIRouter(dependencies=[Depends(signed_in)])
logger = logging.getLogger(__name__)
CatalogRead = Annotated[
    admin_auth.Current, Depends(require("catalog.read", "catalog.write", any_of=True))
]
CatalogWrite = Annotated[admin_auth.Current, Depends(require("catalog.write"))]
PanelRead = Annotated[
    admin_auth.Current, Depends(require("panels.read", "panels.write", any_of=True))
]
PanelWrite = Annotated[admin_auth.Current, Depends(require("panels.write"))]
PanelManage = Annotated[admin_auth.Current, Depends(require("panels.write", elevated=True))]
CardRead = Annotated[admin_auth.Current, Depends(require("cards.read"))]
CardManage = Annotated[admin_auth.Current, Depends(require("cards.write", elevated=True))]


def _panel_connection_error(error: PanelError) -> HTTPException:
    if isinstance(error, PanelConfigurationError):
        code = "panel_connection_config"
    elif isinstance(error, PanelAuthenticationError):
        code = "panel_connection_auth"
    elif isinstance(error, PanelUnavailable):
        code = "panel_connection_unreachable"
    else:
        code = "panel_connection_response"
    logger.info("Panel connection check failed (%s)", code)
    return HTTPException(400, code)


async def _destinations(db: AsyncSession, ids: set[int]) -> dict[int, schema.CatalogDestination]:
    if not ids:
        return {}
    results = await db.execute(
        select(Location.id, Location.name, Panel.name, PanelInbound, catalog.destination_status())
        .select_from(Location)
        .join(Panel, Panel.id == Location.panel_id)
        .outerjoin(PanelInbound, catalog.destination_inbound())
        .where(Location.id.in_(ids))
    )
    return {
        location_id: schema.CatalogDestination(
            location_id=location_id,
            location_name=name,
            panel_name=panel,
            inbound_ref=inbound.inbound_ref if inbound is not None else None,
            inbound_name=inbound.label if inbound is not None else None,
            port=inbound.port if inbound is not None else None,
            status=status,
        )
        for location_id, name, panel, inbound, status in results
    }


async def _plan_locations(db: AsyncSession, plans: Sequence[schema.PlanOut]) -> None:
    by_id = {plan.id: plan for plan in plans}
    if not by_id:
        return
    rows = await db.scalars(
        select(PlanLocation)
        .where(PlanLocation.plan_id.in_(by_id))
        .order_by(PlanLocation.location_id)
    )
    for row in rows:
        by_id[row.plan_id].location_ids.append(row.location_id)
    destinations = await _destinations(db, {item for plan in plans for item in plan.location_ids})
    for plan in plans:
        plan.destinations = [
            destinations[item] for item in plan.location_ids if item in destinations
        ]


async def _plan(db: AsyncSession, plan: Plan) -> schema.PlanOut:
    output = schema.PlanOut.model_validate(plan)
    await _plan_locations(db, [output])
    return output


async def _location(db: AsyncSession, row: Location) -> schema.LocationOut:
    output = schema.LocationOut.model_validate(row)
    output.destination = (await _destinations(db, {row.id})).get(row.id)
    return output


async def _save_plan(
    db: AsyncSession, data: schema.PlanValue, ctx: admin_auth.Current, *, plan_id: int | None = None
) -> schema.PlanOut:
    try:
        row = await admin_catalog.save_plan(db, data, ctx.actor, plan_id=plan_id)
    except admin_catalog.CatalogInputError as error:
        raise HTTPException(400, error.code) from None
    return await _plan(db, row)


@router.get("/plans", tags=["admin catalog"])
async def plans(
    db: DB, options: Slice, _: CatalogRead, enabled: bool | None = None
) -> schema.Page[schema.PlanOut]:
    query = select(Plan)
    if enabled is not None:
        query = query.where(Plan.enabled == enabled)
    result = await page(db, query, Plan.id, schema.PlanOut, options)
    await _plan_locations(db, result.items)
    return result


@router.get("/plans/{plan_id}", tags=["admin catalog"])
async def plan(plan_id: PathId, db: DB, _: CatalogRead) -> schema.PlanOut:
    return await _plan(db, await one(db, Plan, plan_id))


@router.post("/plans", status_code=201, tags=["admin catalog"])
async def plan_create(data: schema.PlanValue, db: DB, ctx: CatalogWrite) -> schema.PlanOut:
    return await _save_plan(db, data, ctx)


@router.put("/plans/{plan_id}", tags=["admin catalog"])
async def plan_update(
    plan_id: PathId, data: schema.PlanValue, db: DB, ctx: CatalogWrite
) -> schema.PlanOut:
    return await _save_plan(db, data, ctx, plan_id=plan_id)


@router.delete("/plans/{plan_id}", status_code=204, tags=["admin catalog"])
async def plan_disable(plan_id: PathId, db: DB, ctx: CatalogWrite) -> None:
    await admin_catalog.disable_catalog(db, await one(db, Plan, plan_id, lock=True), ctx.actor)


@router.get("/locations", tags=["admin catalog"])
async def locations(
    db: DB,
    options: Slice,
    _: CatalogRead,
    enabled: bool | None = None,
) -> schema.Page[schema.LocationOut]:
    query = select(Location)
    if enabled is not None:
        query = query.where(Location.enabled == enabled)
    result = await page(db, query, Location.id, schema.LocationOut, options)
    destinations = await _destinations(db, {row.id for row in result.items})
    for row in result.items:
        row.destination = destinations.get(row.id)
    return result


@router.get("/locations/{location_id}", tags=["admin catalog"])
async def location(location_id: PathId, db: DB, _: CatalogRead) -> schema.LocationOut:
    return await _location(db, await one(db, Location, location_id))


@router.post("/locations", status_code=201, tags=["admin catalog"])
async def location_create(
    data: schema.LocationValue, db: DB, ctx: CatalogWrite
) -> schema.LocationOut:
    return await _save_location(db, data, ctx)


@router.put("/locations/{location_id}", tags=["admin catalog"])
async def location_update(
    location_id: PathId,
    data: schema.LocationValue,
    db: DB,
    ctx: CatalogWrite,
) -> schema.LocationOut:
    return await _save_location(db, data, ctx, location_id=location_id)


async def _save_location(
    db: AsyncSession,
    data: schema.LocationValue,
    ctx: admin_auth.Current,
    *,
    location_id: int | None = None,
) -> schema.LocationOut:
    try:
        row = await admin_catalog.save_location(db, data, ctx.actor, location_id=location_id)
    except admin_catalog.CatalogInputError as error:
        raise HTTPException(400, error.code) from None
    return await _location(db, row)


@router.delete("/locations/{location_id}", status_code=204, tags=["admin catalog"])
async def location_disable(location_id: PathId, db: DB, ctx: CatalogWrite) -> None:
    await admin_catalog.disable_catalog(
        db, await one(db, Location, location_id, lock=True), ctx.actor
    )


@router.get("/panels", tags=["admin panels"])
async def panels(db: DB, options: Slice, _: PanelRead) -> schema.Page[schema.PanelOut]:
    return await page(db, select(Panel), Panel.id, schema.PanelOut, options)


@router.get("/panels/{panel_id}", tags=["admin panels"])
async def panel(panel_id: PathId, db: DB, _: PanelRead) -> schema.PanelOut:
    return schema.PanelOut.model_validate(await one(db, Panel, panel_id))


@router.post("/panels", status_code=201, tags=["admin panels"])
async def panel_add(
    data: schema.PanelValue, db: DB, client: Client, ctx: PanelManage
) -> schema.PanelOut:
    try:
        panel = await admin_catalog.add_panel(db, data, client.cipher, ctx.actor)
    except admin_catalog.PanelRegistrationError as error:
        logger.info("Panel registration validation failed (%s)", error.code)
        raise HTTPException(422, error.code) from None
    except PanelConflict:
        raise HTTPException(409, "panel_name_exists") from None
    return schema.PanelOut.model_validate(panel)


@router.get("/panels/{panel_id}/health", tags=["admin panels"])
async def panel_health(
    panel_id: PathId, db: DB, client: Client, _: PanelRead
) -> schema.PanelHealthOut:
    try:
        health = await admin_catalog.panel_health(await one(db, Panel, panel_id), client.cipher)
    except PanelError as error:
        raise _panel_connection_error(error) from None
    return schema.PanelHealthOut.model_validate(health)


@router.patch("/panels/{panel_id}/subscription", tags=["admin panels"])
async def panel_subscription(
    panel_id: PathId, data: schema.PanelSubscriptionValue, db: DB, client: Client, ctx: PanelManage
) -> schema.PanelOut:
    try:
        panel = await admin_catalog.set_subscription_base(
            db, panel_id, data.subscription_base_url, client.cipher, ctx.actor
        )
    except admin_catalog.PanelRegistrationError as error:
        raise HTTPException(422, error.code) from None
    return schema.PanelOut.model_validate(panel)


@router.get("/panels/{panel_id}/inbounds", tags=["admin panels"])
async def inbounds(
    panel_id: PathId,
    db: DB,
    options: Slice,
    _: PanelRead,
) -> schema.Page[schema.InboundOut]:
    await one(db, Panel, panel_id)
    return await page(
        db,
        select(PanelInbound).where(PanelInbound.panel_id == panel_id),
        PanelInbound.id,
        schema.InboundOut,
        options,
    )


@router.post("/panels/{panel_id}/resync", tags=["admin panels"])
async def panel_resync(
    panel_id: PathId, db: DB, client: Client, ctx: PanelWrite
) -> schema.PanelOut:
    try:
        row = await admin_catalog.resync_panel(db, panel_id, client.cipher, ctx.actor)
    except PanelError as error:
        raise _panel_connection_error(error) from None
    return schema.PanelOut.model_validate(row)


@router.delete("/panels/{panel_id}", status_code=204, tags=["admin panels"])
async def panel_delete(panel_id: PathId, db: DB, ctx: PanelManage) -> None:
    await admin_catalog.delete_panel(db, panel_id, ctx.actor)


@router.get("/cards", tags=["admin cards"])
async def cards(
    db: DB, options: Slice, client: Client, ctx: CardRead
) -> schema.Page[schema.CardOut]:
    result = await page(db, select(BankCard), BankCard.id, schema.CardOut, options)
    ids = {item.id: item for item in result.items}
    if ids:
        rows = await db.execute(
            select(BankCard.id, BankCard.number_enc).where(BankCard.id.in_(ids))
        )
        for card_id, encrypted in rows:
            number = client.cipher.decrypt(encrypted).get_secret_value()
            ids[card_id].last4 = number[-4:]
            if ctx.role_key == "owner":
                ids[card_id].number = number
    return result


@router.post("/cards", status_code=201, tags=["admin cards"])
async def card_add(
    data: schema.CardValue, db: DB, client: Client, ctx: CardManage
) -> schema.CardOut:
    try:
        card_id = await bank_cards.add(
            db,
            proof=ctx.proof(db),
            cipher=client.cipher,
            label=data.label,
            bank=data.bank,
            holder=data.holder,
            number=data.number,
            daily_limit=data.daily_limit,
            priority=data.priority,
        )
    except bank_cards.CardInputError as error:
        raise HTTPException(400, error.code) from None
    value = await one(db, BankCard, card_id)
    return schema.CardOut.model_validate(value).model_copy(
        update={"last4": client.cipher.decrypt(value.number_enc).get_secret_value()[-4:]}
    )


@router.patch("/cards/{card_id}", tags=["admin cards"])
async def card_update(
    card_id: PathId,
    data: schema.CardUpdate,
    db: DB,
    client: Client,
    ctx: CardManage,
) -> schema.CardOut:
    value = await bank_cards.configure_card(
        db,
        proof=ctx.proof(db),
        card_id=card_id,
        active=data.active,
        priority=data.priority,
        limit=data.daily_limit,
        change_limit="daily_limit" in data.model_fields_set,
    )
    return schema.CardOut.model_validate(value).model_copy(
        update={"last4": client.cipher.decrypt(value.number_enc).get_secret_value()[-4:]}
    )


@router.delete("/cards/{card_id}", status_code=204, tags=["admin cards"])
async def card_disable(card_id: PathId, db: DB, ctx: CardManage) -> None:
    await bank_cards.set_active(db, proof=ctx.proof(db), card_id=card_id, enabled=False)
