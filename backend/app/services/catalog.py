from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import CommerceError
from app.models import Location, Panel, PanelInbound, Plan, PlanLocation, User
from app.services.bot_content import Visibility


class Offer(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    plan_id: int
    name: str
    description: str | None
    days: int = Field(gt=0)
    traffic_bytes: int | None
    device_limit: int | None
    price: int = Field(ge=0)
    location_id: int
    location: str
    panel_id: int
    inbound: str
    is_trial: bool


async def user_for(session: AsyncSession, telegram_id: int) -> User:
    row = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if row is None or row.status != "active":
        raise CommerceError("The bot user is unavailable.")
    return row


async def offers(
    session: AsyncSession,
    user: User,
    *,
    flags: frozenset[str],
    plan_id: int | None = None,
    location_id: int | None = None,
    trial: bool = False,
) -> list[Offer]:
    query = (
        select(Plan, Location, PanelInbound)
        .join(PlanLocation, PlanLocation.plan_id == Plan.id)
        .join(Location, Location.id == PlanLocation.location_id)
        .join(PanelInbound, PanelInbound.id == Location.panel_inbound_id)
        .where(
            Plan.enabled,
            Plan.is_test == trial,
            Location.enabled,
            PanelInbound.enabled,
            PanelInbound.panel_id == Location.panel_id,
        )
        .order_by(Plan.sort, Plan.id, Location.priority.desc(), Location.id)
    )
    if plan_id is not None:
        query = query.where(Plan.id == plan_id)
    if location_id is not None:
        query = query.where(Location.id == location_id)
    result = []
    for plan, location, inbound in await session.execute(query):
        try:
            visibility = Visibility.model_validate(plan.visibility_json)
            if (
                user.trust_level < visibility.trust
                or visibility.roles
                and "user" not in visibility.roles
                or not flags.issuperset(visibility.flags)
                or trial
                and plan.price != 0
            ):
                continue
            result.append(
                Offer(
                    plan_id=plan.id,
                    name=plan.name,
                    description=plan.description,
                    days=plan.duration_days,
                    traffic_bytes=plan.traffic_bytes,
                    device_limit=plan.device_limit,
                    price=plan.price,
                    location_id=location.id,
                    location=location.name,
                    panel_id=location.panel_id,
                    inbound=inbound.inbound_ref,
                    is_trial=trial,
                )
            )
        except ValidationError:
            continue
    return result


async def add_demo_catalog(
    session: AsyncSession, panel: Panel, inbound_ref: str
) -> tuple[int, int]:
    if not panel.is_staging or not inbound_ref.isdecimal() or not 1 <= int(inbound_ref) < 2**63:
        raise CommerceError("Select a registered staging panel and a positive inbound ID.")
    await lock_key(session, "demo-catalog", str(panel.id))
    inbound = await session.scalar(
        select(PanelInbound).where(
            PanelInbound.panel_id == panel.id,
            PanelInbound.inbound_ref == inbound_ref,
        )
    )
    if inbound is None:
        inbound = PanelInbound(
            panel_id=panel.id, inbound_ref=inbound_ref, label="Development inbound"
        )
        session.add(inbound)
        await session.flush()
    label = f"محیط آزمایشی {panel.id}/{inbound.id}"
    existing = await session.scalar(
        select(Plan.id).join(PlanLocation).join(Location).where(Location.name == label)
    )
    if existing is not None:
        location_id = await session.scalar(select(Location.id).where(Location.name == label))
        if location_id is not None:
            return existing, location_id
    location = Location(name=label, panel_id=panel.id, panel_inbound_id=inbound.id)
    plan = Plan(
        name="اشتراک آزمایشی ۳۰ روزه",
        duration_days=30,
        traffic_bytes=10 * 1024**3,
        price=500_000,
        device_limit=1,
    )
    session.add_all([location, plan])
    await session.flush()
    session.add(PlanLocation(plan_id=plan.id, location_id=location.id))
    return plan.id, location.id
