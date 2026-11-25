from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.admin.deps import DB, require, signed_in
from app.api.admin.query import PathId, Slice, page
from app.core.errors import AuthorizationError
from app.models import Admin, AuditLog, DiscountCode, OperatorScope, ReferralReward, Role, User
from app.schemas import admin
from app.schemas import marketing as schema
from app.services import admin_auth, admin_marketing

router = APIRouter(dependencies=[Depends(signed_in)], tags=["admin marketing"])
Read = Annotated[admin_auth.Current, Depends(require("marketing.read"))]
Write = Annotated[admin_auth.Current, Depends(require("marketing.write", elevated=True))]
CouponRead = Annotated[
    admin_auth.Current, Depends(require("marketing.read", "operator.scoped", any_of=True))
]
CouponWrite = Annotated[
    admin_auth.Current,
    Depends(require("marketing.write", "operator.scoped", elevated=True, any_of=True)),
]
Operator = Annotated[admin_auth.Current, Depends(require("operator.scoped"))]
AdminsRead = Annotated[admin_auth.Current, Depends(require("admins.read"))]
AdminsWrite = Annotated[admin_auth.Current, Depends(require("admins.write", elevated=True))]


def _scoped(ctx: admin_auth.Current) -> int:
    if ctx.role_key != "operator":
        raise AuthorizationError("An operator account is required.")
    return ctx.admin.id


@router.get("/discounts")
async def discounts(db: DB, options: Slice, ctx: CouponRead) -> admin.Page[schema.DiscountOut]:
    query = select(DiscountCode)
    if ctx.role_key == "operator":
        query = query.where(DiscountCode.operator_id == ctx.admin.id)
    elif "marketing.read" not in ctx.permissions:
        raise AuthorizationError("The marketing permission is required.")
    return await page(db, query, DiscountCode.id, schema.DiscountOut, options)


@router.post("/discounts", status_code=201)
async def create_discount(
    db: DB, data: schema.DiscountValue, ctx: CouponWrite
) -> schema.DiscountOut:
    if ctx.role_key != "operator" and "marketing.write" not in ctx.permissions:
        raise AuthorizationError("The marketing permission is required.")
    return schema.DiscountOut.model_validate(await admin_marketing.save_discount(db, data, ctx))


@router.put("/discounts/{coupon_id}")
async def update_discount(
    coupon_id: PathId, db: DB, data: schema.DiscountValue, ctx: CouponWrite
) -> schema.DiscountOut:
    if ctx.role_key != "operator" and "marketing.write" not in ctx.permissions:
        raise AuthorizationError("The marketing permission is required.")
    return schema.DiscountOut.model_validate(
        await admin_marketing.save_discount(db, data, ctx, coupon_id=coupon_id)
    )


@router.get("/referrals")
async def referrals(db: DB, options: Slice, _: Read) -> admin.Page[schema.ReferralOut]:
    return await page(
        db, select(ReferralReward), ReferralReward.referred_id, schema.ReferralOut, options
    )


@router.get("/marketing/policy")
async def policy(db: DB, _: Read) -> schema.Policy:
    return await admin_marketing.policy(db)


@router.put("/marketing/policy")
async def save_policy(db: DB, data: schema.Policy, ctx: Write) -> schema.Policy:
    return await admin_marketing.save_policy(db, data, ctx.actor)


@router.get("/operators")
async def operators(db: DB, _: AdminsRead) -> list[schema.OperatorOut]:
    rows = await db.execute(
        select(Admin, OperatorScope)
        .join(Role)
        .outerjoin(OperatorScope, OperatorScope.admin_id == Admin.id)
        .where(Role.key == "operator")
        .order_by(Admin.id)
    )
    return [
        schema.OperatorOut(
            id=account.id,
            username=account.username,
            status=account.status,
            max_discount_rial=scope.max_discount_rial if scope else None,
            min_price_rial=scope.min_price_rial if scope else None,
            budget_rial=scope.budget_rial if scope else None,
        )
        for account, scope in rows
    ]


@router.put("/operators/{admin_id}/limits", status_code=204)
async def limits(admin_id: PathId, db: DB, data: schema.OperatorLimits, ctx: AdminsWrite) -> None:
    await admin_marketing.set_limits(db, admin_id, data, ctx.actor)


@router.put("/operators/assignment/{user_id}", status_code=204)
async def assign(user_id: PathId, db: DB, data: schema.Assignment, ctx: AdminsWrite) -> None:
    await admin_marketing.assign(db, user_id, data.operator_id, ctx.actor)


@router.get("/operator/users")
async def operator_users(db: DB, options: Slice, ctx: Operator) -> admin.Page[schema.ScopedUser]:
    query = select(User).where(User.operator_id == _scoped(ctx))
    return await page(db, query, User.id, schema.ScopedUser, options)


@router.get("/operator/activity")
async def operator_activity(db: DB, options: Slice, ctx: Operator) -> admin.Page[admin.AuditOut]:
    query = select(AuditLog).where(
        AuditLog.actor_type == "admin",
        AuditLog.actor_id == _scoped(ctx),
        AuditLog.action == "discount.save",
    )
    return await page(db, query, AuditLog.id, admin.AuditOut, options)
