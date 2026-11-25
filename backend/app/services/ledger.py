from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.core.errors import IdempotencyConflict, InsufficientFunds, InvalidOperation, NotFound
from app.core.money import require_amount
from app.jobs import queue
from app.models import Job, User, WalletEntry
from app.payments.base import NOTICE_JOB
from app.services import audit, defaults, topic_reports
from app.services.settings import SettingsStore


@dataclass(frozen=True, slots=True)
class LedgerReference:
    type: str
    id: int


async def balance(session: AsyncSession, user_id: int) -> int:
    value = await session.scalar(
        select(func.coalesce(func.sum(WalletEntry.delta), 0)).where(WalletEntry.user_id == user_id)
    )
    return int(value) if value is not None else 0


async def reconcile(session: AsyncSession, job: Job) -> None:
    mismatches = (
        select(User.id)
        .outerjoin(WalletEntry, WalletEntry.user_id == User.id)
        .group_by(User.id)
        .having(User.balance_cached != func.coalesce(func.sum(WalletEntry.delta), 0))
    ).subquery()
    count = await session.scalar(select(func.count()).select_from(mismatches))
    await audit.log(
        session,
        actor=audit.SYSTEM,
        action="wallet.reconcile",
        entity="wallet_ledger",
        entity_id=job.id,
        after={"mismatch_count": count or 0},
    )
    if not count:
        return
    if await topic_reports.enqueue(
        session, "errors", "wallet_mismatch_notice", f"wallet:{job.id}", count=count
    ):
        return
    chat_ids = await SettingsStore().get(session, defaults.ALERT_CHAT_IDS)
    for chat_id in set(chat_ids):
        await queue.enqueue(
            session,
            NOTICE_JOB,
            {"status": "wallet_mismatch", "chat_id": chat_id, "count": count},
            dedupe_key=f"wallet-reconcile:{job.id}:{chat_id}",
        )


async def credit(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    reason: str,
    idempotency_key: str,
    ref: LedgerReference | None = None,
) -> WalletEntry:
    require_amount(amount)
    return await _post(session, user_id, amount, reason, idempotency_key, ref)


async def debit(
    session: AsyncSession,
    user_id: int,
    amount: int,
    *,
    reason: str,
    idempotency_key: str,
    ref: LedgerReference | None = None,
) -> WalletEntry:
    require_amount(amount)
    return await _post(session, user_id, -amount, reason, idempotency_key, ref)


async def _post(
    session: AsyncSession,
    user_id: int,
    delta: int,
    reason: str,
    key: str,
    ref: LedgerReference | None,
) -> WalletEntry:
    if delta == 0 or not reason.strip() or len(reason) > 100 or not key.strip() or len(key) > 190:
        raise InvalidOperation("A nonzero delta, reason and idempotency key are required.")
    ref_type, ref_id = (ref.type, ref.id) if ref else (None, None)
    await lock_key(session, "wallet", key)
    previous = await session.scalar(select(WalletEntry).where(WalletEntry.idempotency_key == key))
    if previous is not None:
        if (
            previous.user_id,
            previous.delta,
            previous.reason,
            previous.ref_type,
            previous.ref_id,
        ) != (
            user_id,
            delta,
            reason,
            ref_type,
            ref_id,
        ):
            raise IdempotencyConflict("The wallet key belongs to a different operation.")
        return previous

    user = await session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise NotFound("Wallet user not found.")
    new_balance = await balance(session, user_id) + delta
    if new_balance < 0:
        raise InsufficientFunds("Insufficient wallet funds.")
    require_amount(new_balance)

    entry = WalletEntry(
        user_id=user_id,
        delta=delta,
        balance_after=new_balance,
        reason=reason,
        ref_type=ref_type,
        ref_id=ref_id,
        idempotency_key=key,
    )
    session.add(entry)
    user.balance_cached = new_balance
    await session.flush()
    return entry
