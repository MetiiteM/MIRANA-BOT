from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import ColumnElement, or_, select

from app.api.admin.deps import DB, Client, require, signed_in
from app.api.admin.query import PathId, Slice, one, page
from app.core.errors import InvalidOperation, NotFound
from app.core.money import MAX_RIAL
from app.models import AuditLog, BankCard, Job, Order, Payment, Receipt, Service, User, WalletEntry
from app.schemas import admin as schema
from app.services import admin_auth, admin_data, checkout, order_timeline, subscriptions
from app.services.subscription_import import (
    InvalidSubscriptionCredential,
    SubscriptionLookupUnavailable,
    SubscriptionNotLinkable,
    admin_assign,
)

router = APIRouter(dependencies=[Depends(signed_in)])
DashboardRead = Annotated[admin_auth.Current, Depends(require("dashboard.read"))]
UsersRead = Annotated[admin_auth.Current, Depends(require("users.read"))]
UsersWrite = Annotated[admin_auth.Current, Depends(require("users.write"))]
ServicesRead = Annotated[admin_auth.Current, Depends(require("services.read"))]
ServicesWrite = Annotated[admin_auth.Current, Depends(require("services.write"))]
ServicesManage = Annotated[admin_auth.Current, Depends(require("services.write"))]
WalletAdjust = Annotated[admin_auth.Current, Depends(require("wallet.adjust"))]
OrdersRead = Annotated[admin_auth.Current, Depends(require("orders.read"))]
PaymentsRead = Annotated[admin_auth.Current, Depends(require("payments.read"))]
PaymentsReview = Annotated[admin_auth.Current, Depends(require("payments.review"))]
PaymentsRefund = Annotated[admin_auth.Current, Depends(require("payments.refund"))]
JobsRead = Annotated[admin_auth.Current, Depends(require("jobs.read"))]
JobsRetry = Annotated[admin_auth.Current, Depends(require("jobs.retry"))]
AuditRead = Annotated[admin_auth.Current, Depends(require("audit.read"))]
Status = Annotated[str | None, Query(max_length=24)]
UserFilter = Annotated[int | None, Query(ge=1, le=MAX_RIAL)]


@router.get("/dashboard", tags=["admin dashboard"])
async def dashboard(db: DB, _: DashboardRead) -> schema.Dashboard:
    return await admin_data.dashboard(db)


@router.get("/users", tags=["admin users"])
async def users(
    db: DB,
    options: Slice,
    _: UsersRead,
    status: Status = None,
    search: Annotated[str | None, Query(max_length=80)] = None,
) -> schema.Page[schema.UserOut]:
    query = select(User)
    if status is not None:
        query = query.where(User.status == status)
    if search:
        conditions: list[ColumnElement[bool]] = [
            User.name.ilike(f"%{search}%"),
            User.username.ilike(f"%{search}%"),
        ]
        if search.isascii() and search.isdecimal() and int(search) <= MAX_RIAL:
            conditions.append(User.telegram_id == int(search))
        query = query.where(or_(*conditions))
    return await page(db, query, User.id, schema.UserOut, options)


@router.get("/users/{user_id}", tags=["admin users"])
async def user(user_id: PathId, db: DB, _: UsersRead) -> schema.UserOut:
    return schema.UserOut.model_validate(await one(db, User, user_id))


@router.patch("/users/{user_id}", tags=["admin users"])
async def update_user(
    user_id: PathId, data: schema.UserUpdate, db: DB, ctx: UsersWrite
) -> schema.UserOut:
    return schema.UserOut.model_validate(await admin_data.update_user(db, user_id, data, ctx.actor))


@router.get("/users/{user_id}/wallet", tags=["admin users"])
async def wallet(
    user_id: PathId, db: DB, options: Slice, _: UsersRead
) -> schema.Page[schema.WalletOut]:
    await one(db, User, user_id)
    return await page(
        db,
        select(WalletEntry).where(WalletEntry.user_id == user_id),
        WalletEntry.id,
        schema.WalletOut,
        options,
    )


@router.post("/users/{user_id}/wallet", tags=["admin users"])
async def adjust(
    user_id: PathId, data: schema.WalletAdjustment, db: DB, ctx: WalletAdjust
) -> schema.WalletOut:
    result = await admin_data.adjust_wallet(db, user_id, data, ctx.actor)
    return schema.WalletOut.model_validate(result)


@router.get("/orders", tags=["admin orders"])
async def orders(
    db: DB,
    options: Slice,
    _: OrdersRead,
    user_id: UserFilter = None,
    status: Status = None,
    kind: Annotated[str | None, Query(max_length=24)] = None,
    search: Annotated[str | None, Query(max_length=80)] = None,
) -> schema.Page[schema.OrderOut]:
    query = select(Order)
    if user_id is not None:
        query = query.where(Order.user_id == user_id)
    if status is not None:
        query = query.where(Order.status == status)
    if kind is not None:
        query = query.where(Order.kind == kind)
    if search and (term := search.strip()):
        name = Order.intent["config_name"].astext.icontains(term, autoescape=True)
        identifier = term.removeprefix("#")
        query = query.where(
            or_(name, Order.id == int(identifier))
            if identifier.isascii() and identifier.isdecimal() and int(identifier) <= MAX_RIAL
            else name
        )
    return await page(db, query, Order.id, schema.OrderOut, options)


@router.get("/orders/{order_id}", tags=["admin orders"])
async def order(order_id: PathId, db: DB, _: OrdersRead) -> schema.OrderOut:
    return schema.OrderOut.model_validate(await one(db, Order, order_id))


@router.get("/orders/{order_id}/timeline", tags=["admin orders"])
async def order_history(order_id: PathId, db: DB, ctx: OrdersRead) -> schema.OrderTimeline:
    order = await one(db, Order, order_id)
    return await order_timeline.trace(
        db,
        order,
        can_read_payments="payments.read" in ctx.permissions,
        can_read_services="services.read" in ctx.permissions,
        can_read_jobs="jobs.read" in ctx.permissions,
    )


@router.get("/services", tags=["admin services"])
async def services(
    db: DB,
    options: Slice,
    _: ServicesRead,
    user_id: UserFilter = None,
    panel_id: UserFilter = None,
    status: Status = None,
    search: Annotated[str | None, Query(max_length=128)] = None,
) -> schema.Page[schema.ServiceOut]:
    query = select(Service)
    if user_id is not None:
        query = query.where(Service.user_id == user_id)
    if panel_id is not None:
        query = query.where(Service.panel_id == panel_id)
    if status is not None:
        query = query.where(Service.status == status)
    if search:
        term = search.strip()
        filters: list[ColumnElement[bool]] = [Service.config_name.ilike(f"%{term}%")]
        if term.isdecimal():
            numeric = int(term)
            filters.append(Service.id == numeric)
            filters.append(Service.user_id == numeric)
            tg_users = select(User.id).where(User.telegram_id == numeric)
            filters.append(Service.user_id.in_(tg_users))
        query = query.where(or_(*filters))
    return await page(db, query, Service.id, schema.ServiceOut, options)


@router.get("/services/{service_id}", tags=["admin services"])
async def service(service_id: PathId, db: DB, _: ServicesRead) -> schema.ServiceOut:
    return schema.ServiceOut.model_validate(await one(db, Service, service_id))


@router.delete("/services/{service_id}", status_code=204, tags=["admin services"])
async def service_delete(service_id: PathId, db: DB, ctx: ServicesManage) -> None:
    await admin_data.delete_service(db, service_id, ctx.actor)


@router.patch("/services/{service_id}/link-delivery", tags=["admin services"])
async def service_link_delivery(
    service_id: PathId, data: schema.ServiceLinkDelivery, db: DB, ctx: ServicesWrite
) -> schema.ServiceOut:
    service = await subscriptions.set_link_delivery(db, service_id, data.link_delivery, ctx.actor)
    return schema.ServiceOut.model_validate(service)


@router.patch("/services/{service_id}/adjust", tags=["admin services"])
async def service_adjust(
    service_id: PathId, data: schema.ServiceAdjustIn, db: DB, ctx: ServicesWrite, client: Client
) -> schema.ServiceOut:
    service = await admin_data.adjust_service(db, service_id, data, client.cipher, ctx.actor)
    return schema.ServiceOut.model_validate(service)


@router.post("/services/assign", tags=["admin services"])
async def service_assign(
    data: schema.ServiceAssignIn, db: DB, ctx: ServicesWrite, client: Client
) -> schema.ServiceAssignOut:
    try:
        result = await admin_assign(db, data.user_id, data.credential, client.cipher, ctx.actor)
    except (
        InvalidSubscriptionCredential,
        SubscriptionNotLinkable,
        SubscriptionLookupUnavailable,
    ) as error:
        raise InvalidOperation(str(error)) from None
    return schema.ServiceAssignOut(service_id=result.service_id, created=result.created)


@router.get("/payments", tags=["admin payments"])
async def payments(
    db: DB,
    options: Slice,
    _: PaymentsRead,
    status: Status = None,
    user_id: UserFilter = None,
    order_id: UserFilter = None,
) -> schema.Page[schema.PaymentOut]:
    query = select(Payment)
    if status is not None:
        query = query.where(Payment.status == status)
    if user_id is not None:
        query = query.where(Payment.user_id == user_id)
    if order_id is not None:
        query = query.where(Payment.order_id == order_id)
    return await page(db, query, Payment.id, schema.PaymentOut, options)


@router.get("/payments/{payment_id}", tags=["admin payments"])
async def payment(payment_id: PathId, db: DB, _: PaymentsRead) -> schema.PaymentOut:
    return schema.PaymentOut.model_validate(await one(db, Payment, payment_id))


@router.get("/payments/{payment_id}/receipts", tags=["admin payments"])
async def receipts(
    payment_id: PathId,
    db: DB,
    options: Slice,
    client: Client,
    _: PaymentsReview,
) -> schema.Page[schema.ReceiptOut]:
    payment = await one(db, Payment, payment_id)
    result = await page(
        db,
        select(Receipt).where(Receipt.payment_id == payment_id),
        Receipt.id,
        schema.ReceiptOut,
        options,
    )
    if result.items and payment.bank_card_id is not None:
        encrypted = await db.scalar(
            select(BankCard.number_enc).where(BankCard.id == payment.bank_card_id)
        )
        if encrypted is not None:
            last4 = client.cipher.decrypt(encrypted).get_secret_value()[-4:]
            for receipt in result.items:
                receipt.expected_destination_last4 = last4
    return result


@router.get(
    "/payments/{payment_id}/receipts/{receipt_id}/image",
    tags=["admin payments"],
    responses={
        200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
async def receipt_image(
    payment_id: PathId,
    receipt_id: PathId,
    db: DB,
    client: Client,
    _: PaymentsReview,
) -> StreamingResponse:
    encrypted = await db.scalar(
        select(Receipt.image_enc).where(
            Receipt.id == receipt_id,
            Receipt.payment_id == payment_id,
        )
    )
    if encrypted is None:
        raise NotFound("Receipt image not found.")
    raw = client.cipher.unseal(encrypted)
    return StreamingResponse(
        iter((raw,)), media_type="image/jpeg", headers={"Content-Length": str(len(raw))}
    )


@router.post("/payments/{payment_id}/review", tags=["admin payments"])
async def review(
    payment_id: PathId,
    data: schema.Review,
    db: DB,
    ctx: PaymentsReview,
) -> schema.PaymentOut:
    if (data.action == "reject") != (data.reason is not None):
        raise InvalidOperation("Select a rejection reason when rejecting a receipt.")
    result = await checkout.decide_as(db, ctx.admin.id, payment_id, rejection=data.reason)
    return schema.PaymentOut.model_validate(result)


@router.post("/payments/{payment_id}/refund", tags=["admin payments"])
async def refund(
    payment_id: PathId,
    data: schema.Reason,
    db: DB,
    ctx: PaymentsRefund,
) -> schema.WalletOut:
    value = await checkout.refund_failed_order(db, ctx.proof(db), payment_id, data.reason)
    return schema.WalletOut.model_validate(value)


@router.get("/jobs", tags=["admin jobs"])
async def jobs(
    db: DB,
    options: Slice,
    _: JobsRead,
    status: Status = None,
    kind: Annotated[str | None, Query(max_length=100)] = None,
) -> schema.Page[schema.JobOut]:
    query = select(Job)
    if status:
        query = query.where(Job.status == status)
    if kind:
        query = query.where(Job.type == kind)
    return await page(db, query, Job.id, schema.JobOut, options)


@router.post("/jobs/{job_id}/retry", tags=["admin jobs"])
async def retry(job_id: PathId, db: DB, ctx: JobsRetry) -> schema.JobOut:
    return schema.JobOut.model_validate(await admin_data.retry_job(db, job_id, ctx.actor))


@router.get("/audit", tags=["admin audit"])
async def audit_log(
    db: DB,
    options: Slice,
    _: AuditRead,
    entity: Annotated[str | None, Query(max_length=80)] = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
) -> schema.Page[schema.AuditOut]:
    query = select(AuditLog)
    if entity:
        query = query.where(AuditLog.entity == entity)
    if action:
        query = query.where(AuditLog.action == action)
    return await page(db, query, AuditLog.id, schema.AuditOut, options)
