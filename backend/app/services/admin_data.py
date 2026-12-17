import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict, InvalidOperation, NotFound
from app.core.security import SecretBox
from app.core.storefront import StorefrontScope
from app.core.units import BYTES_PER_GB
from app.jobs import queue
from app.models import (
    AuditLog,
    Job,
    Order,
    Panel,
    Payment,
    Service,
    Storefront,
    Ticket,
    User,
    WalletEntry,
)
from app.panels.base import UNCHANGED, ClientPatch, PanelError
from app.payments.card_to_card import REVIEW_STATES
from app.schemas.admin import (
    Dashboard,
    DashboardAlert,
    OverviewStatus,
    ServiceAdjustIn,
    UserUpdate,
    WalletAdjustment,
)
from app.services import admin_auth, audit, defaults, ledger, panels, provisioning, subscriptions
from app.services.settings import SettingsStore

_AUDIT_DIGEST = str.maketrans("0123456789abcdef", "abcdefghijklmnop")
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_TEHRAN = ZoneInfo("Asia/Tehran")


def _fa(value: int) -> str:
    return str(value).translate(_FA_DIGITS)


StatusState = Literal["healthy", "degraded", "down", "unconfigured"]
ProbeState = Literal["healthy", "degraded", "down"]


def _interpret_status(payload: object, *, kind: str) -> tuple[StatusState, str, str | None]:
    if not isinstance(payload, dict) or not isinstance(payload.get("status"), str):
        return "degraded", "نامشخص", "Missing status"
    raw = payload["status"].strip().lower()
    detail = f"status={raw}"
    if raw in {"up", "ok", "healthy", "synced"}:
        return "healthy", "پایدار" if kind == "tunnel" else "هماهنگ", detail
    if raw in {"degraded", "stale", "delayed", "unknown"}:
        label = "نامشخص" if raw == "unknown" else "تأخیر"
        return "degraded", label, detail
    if raw in {"down", "error", "failed"}:
        return "down", "قطع", detail
    return "degraded", "نامشخص", "Unrecognized status"


async def _fetch_status_json(
    url: str, *, kind: str
) -> tuple[dict[str, object] | None, tuple[StatusState, str, str | None]]:
    try:
        async with (
            asyncio.timeout(2),
            httpx.AsyncClient(timeout=1.5, follow_redirects=False) as client,
            client.stream("GET", url) as response,
        ):
            if not response.is_success:
                state: StatusState = "down" if response.status_code >= 500 else "degraded"
                return None, (
                    state,
                    "قطع" if state == "down" else "خطا",
                    f"HTTP {response.status_code}",
                )
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > 65536:
                    return None, ("degraded", "نامشخص", "Oversized status response")
                body.extend(chunk)
    except (httpx.HTTPError, OSError, TimeoutError) as error:
        return None, ("down", "قطع", f"{kind}: {type(error).__name__}")
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return None, ("degraded", "نامشخص", "Invalid status response")
    parsed = payload if isinstance(payload, dict) else None
    return parsed, _interpret_status(payload, kind=kind)


async def _probe_status(url: str, *, kind: str) -> tuple[StatusState, str, str | None]:
    _, result = await _fetch_status_json(url, kind=kind)
    return result


_DEFAULT_PROBE_STATUS = _probe_status


async def _probe_tunnel_bundle(
    url: str,
) -> tuple[tuple[StatusState, str, str | None], list[OverviewStatus]]:
    if _probe_status is not _DEFAULT_PROBE_STATUS:
        return await _probe_status(url, kind="tunnel"), []
    payload, summary_result = await _fetch_status_json(url, kind="tunnel")
    raw_tunnels = payload.get("tunnels") if payload is not None else None
    if not isinstance(raw_tunnels, list):
        return summary_result, []
    items: list[OverviewStatus] = []
    for raw_item in raw_tunnels:
        if not isinstance(raw_item, dict):
            continue
        item_key = str(raw_item.get("key") or "").strip()
        item_name = str(raw_item.get("name") or item_key).strip()
        if not item_key or not item_name:
            continue
        raw_state = str(raw_item.get("state") or raw_item.get("status") or "unknown").strip()
        item_state, fallback_summary, fallback_detail = _interpret_status(
            {"status": raw_state}, kind="tunnel"
        )
        item_summary = str(raw_item.get("summary") or fallback_summary).strip()
        item_detail = str(raw_item["detail"]).strip() if raw_item.get("detail") else fallback_detail
        items.append(
            OverviewStatus(
                key=f"tunnel:{item_key}",
                label=item_name,
                state=item_state,
                summary=item_summary,
                detail=item_detail,
            )
        )
    return summary_result, items


async def dashboard(db: AsyncSession) -> Dashboard:
    now_utc = datetime.now(UTC)
    tehran_day_start = (
        now_utc.astimezone(_TEHRAN)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(UTC)
    )
    now_db = func.now()
    due_filter = (Job.status == "pending") & (Job.run_at <= now_db)
    row = (
        await db.execute(
            select(
                select(func.count()).select_from(User).scalar_subquery(),
                select(func.count())
                .select_from(Service)
                .where(Service.status == "active")
                .scalar_subquery(),
                select(func.count()).select_from(Order).scalar_subquery(),
                select(func.count())
                .select_from(Payment)
                .where(Payment.status.in_(REVIEW_STATES))
                .scalar_subquery(),
                select(
                    func.coalesce(func.sum(func.coalesce(Payment.unique_amount, Payment.amount)), 0)
                )
                .where(Payment.kind == "order", Payment.status.in_(("approved", "auto_approved")))
                .scalar_subquery(),
                select(func.count())
                .select_from(Job)
                .where(Job.status == "dead_letter")
                .scalar_subquery(),
                select(func.count())
                .select_from(Order)
                .where(
                    Order.status.in_(("paid", "provisioning", "completed")),
                    Order.created_at >= tehran_day_start,
                )
                .scalar_subquery(),
                select(func.count())
                .select_from(Order)
                .where(Order.status.in_(("paid", "provisioning")))
                .scalar_subquery(),
                select(func.count()).select_from(Job).where(due_filter).scalar_subquery(),
                select(func.extract("epoch", now_db - func.min(Job.run_at).filter(due_filter)))
                .select_from(Job)
                .scalar_subquery(),
                select(func.count())
                .select_from(Ticket)
                .where(Ticket.status == "open")
                .scalar_subquery(),
            )
        )
    ).one()

    users_count = int(row[0])
    active_services = int(row[1])
    orders_count = int(row[2])
    pending_reviews = int(row[3])
    paid_order_rial = int(row[4])
    dead_letter_jobs = int(row[5])
    paid_today = int(row[6])
    pending_provisioning = int(row[7])
    queue_pending = int(row[8])
    oldest_due_seconds = int(row[9]) if row[9] is not None else None
    open_tickets = int(row[10])

    panel_rows = (
        await db.execute(
            select(Panel.name, Panel.status, Panel.health_state, Panel.health_latency_ms)
        )
    ).all()
    panels_by_status: dict[str, int] = {}
    panel_health: dict[str, int] = {}
    down_panels: list[str] = []
    degraded_panels: list[str] = []
    for name, p_status, h_state, _ in panel_rows:
        panels_by_status[p_status] = panels_by_status.get(p_status, 0) + 1
        panel_health[h_state] = panel_health.get(h_state, 0) + 1
        if h_state == "down":
            down_panels.append(name)
        elif h_state == "degraded":
            degraded_panels.append(name)

    store = SettingsStore()
    manual_maintenance = await store.get(db, defaults.MAINTENANCE_MODE)
    automatic_maintenance = await store.get(db, defaults.AUTO_MAINTENANCE)
    tunnel_url = await store.get(db, defaults.TUNNEL_STATUS_URL)
    sub_url = await store.get(db, defaults.SUBSCRIPTION_STATUS_URL)

    scope: StorefrontScope | None = db.info.get("storefront")
    storefront_enabled = True
    if scope is not None:
        sf = await db.get(Storefront, scope.bot_id)
        if sf is not None:
            storefront_enabled = sf.enabled

    sub_task = asyncio.create_task(_probe_status(sub_url, kind="subscription")) if sub_url else None
    tunnel_task = asyncio.create_task(_probe_tunnel_bundle(tunnel_url)) if tunnel_url else None
    sub_overview = (
        await sub_task
        if sub_task is not None
        else ("unconfigured", "پایش تنظیم‌نشده", "آدرس پایش وضعیت اشتراک در تنظیمات ثبت نشده است.")
    )
    tunnel_overview, tunnel_items = (
        await tunnel_task
        if tunnel_task is not None
        else (("unconfigured", "تنظیم‌نشده", "آدرس پایش تونل در تنظیمات ثبت نشده است."), [])
    )

    alerts: list[DashboardAlert] = []

    if not storefront_enabled:
        bot_state: tuple[StatusState, str, str | None] = (
            "down",
            "متوقف",
            "فروشگاه در وضعیت غیرفعال است.",
        )
        alerts.append(
            DashboardAlert(
                code="bot_disabled",
                severity="critical",
                title="ربات فروش غیرفعال است",
                cause=(
                    "این ربات از بخش مدیریت ربات‌های فروش غیرفعال شده و پیام یا صف جدیدی "
                    "پردازش نمی‌کند."
                ),
                action="در صورت آماده‌بودن تنظیمات، ربات را از بخش «ربات‌های فروش» فعال کنید.",
                route="/storefronts",
            )
        )
    elif dead_letter_jobs > 0 or (oldest_due_seconds is not None and oldest_due_seconds > 60):
        bot_state = (
            "degraded",
            "نیازمند بررسی",
            f"صف معوق: {queue_pending} · ناموفق: {dead_letter_jobs}",
        )
    else:
        bot_state = ("healthy", "آنلاین", f"در صف: {queue_pending}")

    if not panel_rows:
        panel_overview: tuple[StatusState, str, str | None] = (
            "unconfigured",
            "تنظیم‌نشده",
            "هیچ پنلی ثبت نشده است.",
        )
    elif down_panels:
        panel_overview = ("down", "قطع", f"پنل‌های قطع: {'، '.join(down_panels)}")
        alerts.append(
            DashboardAlert(
                code="panel_down",
                severity="critical",
                title="قطع ارتباط با پنل اتصال",
                cause="درخواست سلامت به پنل 3x-ui با خطا مواجه شده یا سرویس پنل در دسترس نیست.",
                action="وضعیت شبکه، آدرس و اطلاعات ورود پنل را در بخش «پنل‌های اتصال» بررسی کنید.",
                route="/panels",
                detail=f"پنل‌های قطع: {', '.join(down_panels)}",
            )
        )
    elif degraded_panels:
        panel_overview = ("degraded", "اختلال", f"پنل‌های با اختلال: {'، '.join(degraded_panels)}")
        alerts.append(
            DashboardAlert(
                code="panel_degraded",
                severity="warning",
                title="اختلال در پاسخ‌گویی پنل اتصال",
                cause="تأخیر بالا یا خطاهای پیاپی هنگام ارتباط با پنل ثبت شده است.",
                action="تأخیر و سلامت پنل را در بخش «پنل‌های اتصال» یا «وضعیت عملیات» بررسی کنید.",
                route="/panels",
                detail=f"پنل‌های دارای اختلال: {', '.join(degraded_panels)}",
            )
        )
    elif panel_health.get("healthy", 0) > 0:
        panel_overview = ("healthy", "متصل", f"پنل‌های سالم: {_fa(panel_health['healthy'])}")
    else:
        panel_overview = ("unconfigured", "در انتظار پایش", "پایش اولیهٔ پنل هنوز کامل نشده است.")

    if automatic_maintenance:
        alerts.append(
            DashboardAlert(
                code="maintenance_auto",
                severity="critical",
                title="تعمیرات خودکار فعال شده است",
                cause="همهٔ پنل‌های متصل به موقعیت‌های فعال از دسترس خارج شده‌اند.",
                action=(
                    "پس از رفع مشکل پنل در بخش «پنل‌های اتصال»، حالت تعمیرات به‌صورت خودکار "
                    "برطرف می‌شود."
                ),
                route="/operations",
            )
        )
    if manual_maintenance:
        alerts.append(
            DashboardAlert(
                code="maintenance_manual",
                severity="warning",
                title="حالت تعمیرات دستی فعال است",
                cause="خرید و برخی عملیات مشتریان به صورت دستی موقتاً متوقف شده است.",
                action="پس از پایان بررسی‌ها، حالت تعمیرات را در «تنظیمات ربات» غیرفعال کنید.",
                route="/settings",
            )
        )
    if dead_letter_jobs > 0:
        alerts.append(
            DashboardAlert(
                code="dead_letter_jobs",
                severity="critical",
                title=f"{_fa(dead_letter_jobs)} کار ناموفق در صف",
                cause=(
                    "تلاش‌های خودکار برای ساخت سرویس یا ارسال پیام پس از چند بار با خطا "
                    "متوقف شده است."
                ),
                action=(
                    "خطای ثبت‌شده را در «صف کارها» بررسی کرده و پس از رفع مشکل، گزینهٔ "
                    "تلاش دوباره را بزنید."
                ),
                route="/jobs",
                detail=f"dead_letter={dead_letter_jobs}",
            )
        )
    if oldest_due_seconds is not None and oldest_due_seconds > 60:
        alerts.append(
            DashboardAlert(
                code="queue_delayed",
                severity="warning",
                title="تأخیر در پردازش صف کارها",
                cause="ممکن است پردازشگر پس‌زمینه (worker) متوقف شده یا زیر بار بالا باشد.",
                action="سلامت سرویس worker و صف را در «وضعیت عملیات» بررسی کنید.",
                route="/operations",
                detail=f"oldest_due_seconds={oldest_due_seconds}, pending={queue_pending}",
            )
        )
    if pending_reviews > 0:
        alerts.append(
            DashboardAlert(
                code="pending_reviews",
                severity="warning",
                title=f"{_fa(pending_reviews)} رسید در انتظار بررسی",
                cause="کاربران تصویر رسید کارت‌به‌کارت ارسال کرده‌اند و منتظر تأیید یا رد هستند.",
                action="رسیدها را در بخش «پرداخت‌ها و رسیدها» بررسی کنید.",
                route="/payments",
            )
        )
    if pending_provisioning > 0:
        alerts.append(
            DashboardAlert(
                code="pending_provisioning",
                severity="warning",
                title=f"{_fa(pending_provisioning)} سفارش در انتظار تحویل",
                cause="سفارش پرداخت شده اما ساخت اشتراک روی پنل هنوز تکمیل نشده است.",
                action="وضعیت تحویل را در «سفارش‌ها» و «صف کارها» پیگیری کنید.",
                route="/orders",
            )
        )

    if sub_overview[0] in {"down", "degraded"}:
        alerts.append(
            DashboardAlert(
                code=f"subscription_{sub_overview[0]}",
                severity="critical" if sub_overview[0] == "down" else "warning",
                title="اختلال در سرویس اشتراک",
                cause="سرویس تحویل ساب پاسخ نمی‌دهد یا همگام‌سازی آن با تأخیر مواجه شده است.",
                action="وضعیت سرویس `femify-sub`، تایمر همگام‌سازی و آدرس پایش را بررسی کنید.",
                route="/settings",
                detail=sub_overview[2],
            )
        )

    affected_tunnels = [
        item.label or item.key for item in tunnel_items if item.state in {"down", "degraded"}
    ]
    if tunnel_overview[0] in {"down", "degraded"} or affected_tunnels:
        severity_state = (
            "down"
            if tunnel_overview[0] == "down" or any(item.state == "down" for item in tunnel_items)
            else "degraded"
        )
        alerts.append(
            DashboardAlert(
                code=f"tunnel_{severity_state}",
                severity="critical" if severity_state == "down" else "warning",
                title="اختلال در ارتباط تونل",
                cause=(
                    f"وضعیت ناپایدار یا قطعی در: {'، '.join(affected_tunnels)}"
                    if affected_tunnels
                    else "مسیر بین سرور ایران و خارج قطع شده یا پاسخ وضعیت تونل نامشخص است."
                ),
                action="سرویس‌های تونل و مسیرهای فعال را بررسی کنید.",
                route="/settings",
                detail=tunnel_overview[2],
            )
        )

    services_status = [
        OverviewStatus(key="bot", state=bot_state[0], summary=bot_state[1], detail=bot_state[2]),
        OverviewStatus(
            key="panel",
            state=panel_overview[0],
            summary=panel_overview[1],
            detail=panel_overview[2],
        ),
        OverviewStatus(
            key="subscription",
            state=sub_overview[0],
            summary=sub_overview[1],
            detail=sub_overview[2],
        ),
        *(
            tunnel_items
            if tunnel_items
            else [
                OverviewStatus(
                    key="tunnel",
                    state=tunnel_overview[0],
                    summary=tunnel_overview[1],
                    detail=tunnel_overview[2],
                )
            ]
        ),
    ]

    return Dashboard(
        users=users_count,
        active_services=active_services,
        orders=orders_count,
        pending_reviews=pending_reviews,
        paid_order_rial=paid_order_rial,
        dead_letter_jobs=dead_letter_jobs,
        panels=panels_by_status,
        paid_today=paid_today,
        pending_provisioning=pending_provisioning,
        queue_pending=queue_pending,
        oldest_due_seconds=oldest_due_seconds,
        open_tickets=open_tickets,
        attention_needed=len(alerts),
        manual_maintenance=manual_maintenance,
        automatic_maintenance=automatic_maintenance,
        panel_health=panel_health,
        services_status=services_status,
        alerts=alerts,
        checked_at=now_utc,
    )


async def update_user(
    db: AsyncSession, user_id: int, change: UserUpdate, actor: audit.Actor
) -> User:
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise NotFound("User not found.")
    before: dict[str, JsonValue] = {
        "status": user.status,
        "trust_level": user.trust_level,
        "admin_note": user.admin_note,
    }
    if change.status is not None:
        user.status = change.status
    if change.trust_level is not None:
        user.trust_level = change.trust_level
    if "admin_note" in change.model_fields_set:
        user.admin_note = change.admin_note
    after: dict[str, JsonValue] = {
        "status": user.status,
        "trust_level": user.trust_level,
        "admin_note": user.admin_note,
    }
    if before != after:
        await audit.log(
            db,
            actor=actor,
            action="user.update",
            entity="user",
            entity_id=user.id,
            before=before,
            after=after,
        )
    return user


async def adjust_wallet(
    db: AsyncSession,
    user_id: int,
    change: WalletAdjustment,
    actor: audit.Actor,
) -> WalletEntry:
    if not change.amount or not change.reason.strip():
        raise InvalidOperation("A nonzero adjustment and reason are required.")
    key = f"admin-wallet:{user_id}:{change.key}"
    await lock_key(db, "wallet", key)
    prior = await db.scalar(select(WalletEntry).where(WalletEntry.idempotency_key == key))
    fingerprint = admin_auth.digest(change.reason.strip()).translate(_AUDIT_DIGEST)
    reference = admin_auth.digest(key).translate(_AUDIT_DIGEST)
    if prior is not None:
        saved = await db.scalar(
            select(AuditLog.after["reason_fingerprint"].as_string())
            .where(
                AuditLog.action == "wallet.adjust",
                AuditLog.after["request_ref"].as_string() == reference,
            )
            .limit(1)
        )
        if saved != fingerprint:
            raise IdempotencyConflict("This adjustment key was used with a different reason.")
    movement = ledger.credit if change.amount > 0 else ledger.debit
    result = await movement(
        db,
        user_id,
        abs(change.amount),
        reason="admin_adjustment",
        idempotency_key=key,
    )
    if prior is None:
        await audit.log(
            db,
            actor=actor,
            action="wallet.adjust",
            entity="user",
            entity_id=user_id,
            after={
                "entry_id": result.id,
                "amount": change.amount,
                "reason": change.reason.strip(),
                "reason_fingerprint": fingerprint,
                "request_ref": reference,
            },
        )
    return result


async def delete_service(db: AsyncSession, service_id: int, actor: audit.Actor) -> None:
    service = await db.get(Service, service_id)
    if service is None:
        raise NotFound("Service not found.")
    # An already queued deletion can be rechecked after a terminal failure.
    now = await queue.database_now(db)
    key = f"admin-service-delete:{service_id}:{int(now.timestamp())}"
    if await subscriptions.request_delete_for_user(db, service.user_id, service.id, key):
        await audit.log(
            db,
            actor=actor,
            action="service.deletion_requested",
            entity="service",
            entity_id=service_id,
        )


async def adjust_service(
    db: AsyncSession,
    service_id: int,
    change: ServiceAdjustIn,
    cipher: SecretBox,
    actor: audit.Actor,
) -> Service:
    service = await db.get(Service, service_id, with_for_update=True)
    if service is None:
        raise NotFound("Service not found.")
    if service.status == "deleted":
        raise InvalidOperation("Deleted services cannot be modified.")
    now = await queue.database_now(db)
    new_expiry = service.expires_at
    if change.add_days is not None and change.add_days != 0:
        base = max(now, service.expires_at) if service.expires_at is not None else now
        new_expiry = base + timedelta(days=change.add_days)
    new_traffic = service.traffic_total
    if change.add_traffic_gb is not None and change.add_traffic_gb != 0:
        delta_bytes = round(change.add_traffic_gb * BYTES_PER_GB)
        if service.traffic_total is None:
            raise InvalidOperation("Unlimited traffic cannot be adjusted by a relative amount.")
        new_traffic = service.traffic_total + delta_bytes
        if delta_bytes == 0 or new_traffic <= 0:
            raise InvalidOperation(
                "The adjustment must change the quota and leave a positive limit."
            )
    new_name = service.config_name
    if "config_name" in change.model_fields_set and change.config_name is not None:
        cleaned = change.config_name.strip()
        new_name = cleaned or None

    if service.client_ref_enc and (
        change.reset_traffic
        or change.add_days is not None
        or change.add_traffic_gb is not None
        or change.enabled is not None
    ):
        panel = await db.get(Panel, service.panel_id)
        if panel is None:
            raise NotFound("Panel not found.")
        ref = subscriptions.client_ref(service, cipher)
        try:
            async with panels.driver_for(panel, cipher) as driver:
                if change.reset_traffic:
                    await driver.reset_traffic(ref)
                patch = ClientPatch(
                    expires_at=new_expiry if change.add_days is not None else UNCHANGED,
                    traffic_bytes=new_traffic if change.add_traffic_gb is not None else UNCHANGED,
                    enabled=change.enabled if change.enabled is not None else UNCHANGED,
                )
                if (
                    patch.expires_at is not UNCHANGED
                    or patch.traffic_bytes is not UNCHANGED
                    or patch.enabled is not UNCHANGED
                ):
                    await driver.update_client(ref, patch)
        except PanelError as error:
            raise InvalidOperation(str(error)) from None

    if change.reset_traffic:
        service.traffic_used_cached = 0
    service.expires_at = new_expiry
    service.traffic_total = new_traffic
    service.config_name = new_name
    if change.enabled is False:
        service.status = "disabled"
    elif change.enabled is True or (
        service.status in {"expired", "disabled"} and (new_expiry is None or new_expiry > now)
    ):
        service.status = "expired" if new_expiry is not None and new_expiry <= now else "active"
    elif new_expiry is not None and new_expiry <= now:
        service.status = "expired"

    await audit.log(
        db,
        actor=actor,
        action="service.admin_adjust",
        entity="service",
        entity_id=service.id,
        after={
            "add_days": change.add_days,
            "add_traffic_gb": change.add_traffic_gb,
            "enabled": change.enabled,
            "reset_traffic": change.reset_traffic,
            "config_name": new_name,
        },
    )
    user = await db.get(User, service.user_id)
    if user is not None:
        await queue.enqueue(
            db,
            subscriptions.NOTIFY,
            {"chat_id": user.telegram_id, "service_id": service.id, "kind": "adjusted"},
            dedupe_key=f"admin-adjust:{service.id}:{int(now.timestamp())}",
        )
    return service


async def sync_panel(db: AsyncSession, panel_id: int, actor: audit.Actor) -> int:
    if await db.get(Panel, panel_id) is None:
        raise NotFound("Panel not found.")
    now = await queue.database_now(db)
    key = f"admin-sync:{panel_id}:{int(now.timestamp()) // 60}"
    job = await queue.enqueue(
        db, provisioning.SYNC, {"panel_id": panel_id}, dedupe_key=key, max_attempts=2
    )
    await audit.log(
        db,
        actor=actor,
        action="panel.sync_requested",
        entity="panel",
        entity_id=panel_id,
        after={"job_id": job.id},
    )
    return job.id


async def retry_job(db: AsyncSession, job_id: int, actor: audit.Actor) -> Job:
    job = await db.get(Job, job_id, with_for_update=True, populate_existing=True)
    if job is None:
        raise NotFound("Job not found.")
    if job.status == "pending":
        return job
    safe = {"commerce.sync", "commerce.notify", "payments.notice", "payments.review"}
    if job.status != "dead_letter" or job.type not in safe:
        raise InvalidOperation("This job requires workflow-specific recovery.")
    job.status, job.attempts, job.last_error = "pending", 0, None
    job.run_at = await queue.database_now(db)
    await audit.log(db, actor=actor, action="job.retry", entity="job", entity_id=job.id)
    return job
