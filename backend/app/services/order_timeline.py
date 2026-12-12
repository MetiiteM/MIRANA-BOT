from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Job, Order, Payment, Service, ServiceEvent
from app.schemas.admin import OrderTimeline, OrderTimelineEvent
from app.services import orders


async def trace(
    db: AsyncSession,
    order: Order,
    *,
    can_read_payments: bool,
    can_read_services: bool,
    can_read_jobs: bool,
) -> OrderTimeline:
    timeline = [
        OrderTimelineEvent(kind="order", ref=order.id, status="created", at=order.created_at)
    ]
    service = (
        await db.get(Service, order.service_id) if can_read_services and order.service_id else None
    )
    job = (
        await db.scalar(
            select(Job).where(Job.type == orders.PROVISION, Job.dedupe_key == f"order:{order.id}")
        )
        if can_read_jobs
        else None
    )
    payments = []
    if can_read_payments:
        payments = list(
            await db.scalars(
                select(Payment)
                .where(or_(Payment.order_id == order.id, Payment.resume_order_id == order.id))
                .order_by(Payment.id.desc())
                .limit(50)
            )
        )
    by_id = {str(payment.id): payment for payment in payments}
    audit = await db.scalars(
        select(AuditLog)
        .where(
            or_(
                (AuditLog.action == "order.transition")
                & (AuditLog.entity == "order")
                & (AuditLog.entity_id == str(order.id)),
                (AuditLog.action == "payment.transition")
                & (AuditLog.entity == "payment")
                & AuditLog.entity_id.in_(by_id),
            )
        )
        .order_by(AuditLog.id.desc())
        .limit(150)
    )
    for item in audit:
        status = item.after.get("status") if isinstance(item.after, dict) else None
        if not isinstance(status, str) or not item.entity_id:
            continue
        payment = by_id.get(item.entity_id) if item.entity == "payment" else None
        timeline.append(
            OrderTimelineEvent(
                kind="topup"
                if payment and payment.resume_order_id
                else "payment"
                if payment
                else "order",
                ref=int(item.entity_id),
                status=status,
                at=item.at,
            )
        )
    for payment in payments:
        timeline.append(
            OrderTimelineEvent(
                kind="topup" if payment.resume_order_id else "payment",
                ref=payment.id,
                status=payment.status if payment.provider == "wallet" else "created",
                at=payment.captured_at or payment.created_at
                if payment.provider == "wallet"
                else payment.created_at,
            )
        )
    if service:
        records = await db.scalars(
            select(ServiceEvent)
            .where(
                ServiceEvent.order_id == order.id,
                ServiceEvent.service_id == service.id,
            )
            .order_by(ServiceEvent.id.desc())
            .limit(50)
        )
        timeline.extend(
            OrderTimelineEvent(
                kind="service",
                ref=service.id,
                status=event.kind,
                at=event.created_at,
            )
            for event in records
        )
    if job:
        timeline.append(
            OrderTimelineEvent(kind="job", ref=job.id, status="queued", at=job.created_at)
        )
    name = order.intent.get("config_name")
    return OrderTimeline(
        config_name=name if isinstance(name, str) else None,
        service_id=service.id if service else None,
        service_status=service.status if service else None,
        job_id=job.id if job else None,
        job_status=job.status if job else None,
        job_attempts=job.attempts if job else None,
        events=sorted(timeline, key=lambda item: item.at, reverse=True),
    )
