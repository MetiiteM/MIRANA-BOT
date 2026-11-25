from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from app.schemas.admin import Id, Input, Money, PositiveMoney, Record
from app.services.defaults import JoinCampaign, ReferralProgram

Usage = Annotated[int, Field(ge=1, le=2**31 - 1)]


class DiscountValue(Input):
    code: Annotated[str, Field(min_length=1, max_length=40)]
    kind: Literal["percent", "fixed"]
    value: PositiveMoney
    enabled: bool = True
    plan_id: Id | None = None
    welcome_only: bool = False
    expires_at: AwareDatetime | None = None
    usage_limit: Usage | None = None
    per_user: Usage = 1


class DiscountOut(Record):
    id: int
    code: str
    kind: Literal["percent", "fixed"]
    value: int
    enabled: bool
    plan_id: int | None
    operator_id: int | None
    welcome_only: bool
    expires_at: AwareDatetime | None
    usage_limit: int | None
    per_user: int


class ReferralOut(Record):
    referred_id: int
    referrer_id: int
    purchase_id: int
    kind: str
    value: int
    created_at: AwareDatetime
    claim_order_id: int | None


class Policy(Input):
    referrals: ReferralProgram
    welcome_code: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{0,40}$")] = ""
    campaigns: Annotated[list[JoinCampaign], Field(max_length=10)] = Field(default_factory=list)


class OperatorLimits(Input):
    max_discount_rial: Money | None = None
    min_price_rial: Money | None = None
    budget_rial: Money | None = None


class OperatorOut(OperatorLimits):
    id: int
    username: str
    status: str


class Assignment(Input):
    operator_id: Id | None


class ScopedUser(Record):
    id: int
    name: str | None
    status: str
