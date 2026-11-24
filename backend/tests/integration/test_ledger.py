import asyncio

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import IdempotencyConflict, InsufficientFunds
from app.models import User, WalletEntry
from app.services import ledger

Sessions = async_sessionmaker[AsyncSession]
pytestmark = pytest.mark.asyncio


async def add_user(sessions: Sessions) -> int:
    async with sessions.begin() as session:
        user = User(telegram_id=100)
        session.add(user)
        await session.flush()
        return user.id


async def test_concurrent_duplicate_credit_applies_once(sessions: Sessions) -> None:
    user_id = await add_user(sessions)

    async def credit() -> int:
        async with sessions.begin() as session:
            entry = await ledger.credit(
                session, user_id, 100, reason="test", idempotency_key="same"
            )
            return entry.id

    a, b = await asyncio.gather(credit(), credit())
    assert a == b
    async with sessions() as session:
        assert await ledger.balance(session, user_id) == 100
        assert await session.scalar(select(func.count()).select_from(WalletEntry)) == 1
        user = await session.get_one(User, user_id)
        assert user.balance_cached == 100
    async with sessions.begin() as session:
        with pytest.raises(IdempotencyConflict):
            await ledger.credit(session, user_id, 110, reason="test", idempotency_key="same")


async def test_concurrent_debits_never_overdraw(sessions: Sessions) -> None:
    user_id = await add_user(sessions)
    async with sessions.begin() as session:
        await ledger.credit(session, user_id, 100, reason="test", idempotency_key="initial")

    async def debit(key: str) -> bool:
        try:
            async with sessions.begin() as session:
                await ledger.debit(session, user_id, 70, reason="test", idempotency_key=key)
        except InsufficientFunds:
            return False
        return True

    assert sorted(await asyncio.gather(debit("a"), debit("b"))) == [False, True]
    async with sessions() as session:
        assert await ledger.balance(session, user_id) == 30
        user = await session.get_one(User, user_id)
        assert user.balance_cached == 30


async def test_retry_after_rollback_and_append_only_constraint(sessions: Sessions) -> None:
    user_id = await add_user(sessions)
    with pytest.raises(RuntimeError, match="simulated crash"):
        async with sessions.begin() as session:
            await ledger.credit(session, user_id, 50, reason="test", idempotency_key="retry")
            raise RuntimeError("simulated crash before commit")
    async with sessions.begin() as session:
        assert await ledger.balance(session, user_id) == 0
        await ledger.credit(session, user_id, 50, reason="test", idempotency_key="retry")
    with pytest.raises(DBAPIError, match="append-only"):
        async with sessions.begin() as session:
            await session.execute(update(WalletEntry).values(delta=99))
    async with sessions() as session:
        assert await ledger.balance(session, user_id) == 50
