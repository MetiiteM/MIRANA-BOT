from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, inspect, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import InvalidOperation
from app.models import Admin, AuditLog, BotText, MenuLabel, MenuNode, Role, RolePermission
from app.services import audit, defaults
from app.services.seed import seed
from app.services.settings import SettingsStore

Sessions = async_sessionmaker[AsyncSession]
ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.asyncio


async def test_migration_up_down_up(sessions: Sessions) -> None:
    def round_trip(connection: Connection) -> None:
        config = Config(str(ROOT / "alembic.ini"), attributes={"connection": connection})
        assert inspect(connection).has_table("wallet_ledger")
        assert inspect(connection).has_table("telegram_admin_access")
        command.downgrade(config, "0001_baseline")
        assert not inspect(connection).has_table("wallet_ledger")
        assert not inspect(connection).has_table("telegram_admin_access")
        command.upgrade(config, "head")
        assert inspect(connection).has_table("wallet_ledger")

    async with sessions.begin() as session:
        connection = await session.connection()
        await connection.run_sync(round_trip)


async def test_seed_idempotent_preserves_operator_edits(sessions: Sessions) -> None:
    async with sessions.begin() as session:
        assert await seed(session)
        assert await session.scalar(select(func.count()).select_from(Role)) == 6
        assert await session.scalar(select(func.count()).select_from(RolePermission)) > 5
        assert await session.scalar(select(func.count()).select_from(MenuNode)) > 1
        assert await session.scalar(select(func.count()).select_from(Admin)) == 0
        await session.execute(
            update(BotText)
            .where(BotText.key == "welcome", BotText.lang == "en")
            .values(value="Edited")
        )
    async with sessions.begin() as session:
        assert not await seed(session)
        edited = await session.get_one(BotText, ("welcome", "en"))
        assert edited.value == "Edited"
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 1


async def test_retail_copy_upgrade_preserves_edited_labels(sessions: Sessions) -> None:
    def migrate(connection: Connection, revision: str, *, upgrade: bool) -> None:
        config = Config(str(ROOT / "alembic.ini"), attributes={"connection": connection})
        (command.upgrade if upgrade else command.downgrade)(config, revision)

    async with sessions.begin() as session:
        assert await seed(session)
        await session.execute(
            update(BotText)
            .where(BotText.key == "quantity_gib", BotText.lang == "en")
            .values(value="{{ amount }} custom unit")
        )
        connection = await session.connection()
        await connection.run_sync(migrate, "0015_inbound_ports", upgrade=False)
        fa = await session.get_one(BotText, ("quantity_gib", "fa"), populate_existing=True)
        assert fa.value == "{{ amount }} گیبی‌بایت"
        await connection.run_sync(migrate, "head", upgrade=True)
        await session.refresh(fa)
        assert fa.value == "{{ amount }} گیگابایت"
        assert (
            await session.get_one(BotText, ("quantity_gib", "en"), populate_existing=True)
        ).value == "{{ amount }} custom unit"


async def test_menu_upgrade_refreshes_stock_layout_and_preserves_edited_copy(
    sessions: Sessions,
) -> None:
    def migrate(connection: Connection, *, upgrade: bool) -> None:
        config = Config(str(ROOT / "alembic.ini"), attributes={"connection": connection})
        if upgrade:
            command.upgrade(config, "head")
        else:
            command.downgrade(config, "0008_operations")

    async with sessions.begin() as session:
        assert await seed(session)
        await session.execute(delete(MenuNode).where(MenuNode.key == "referral"))
        text = await session.get_one(BotText, ("welcome", "en"))
        text.value = "Operator welcome"
        guide = await session.scalar(select(MenuNode).where(MenuNode.key == "guide"))
        assert guide is not None
        guide.icon = None
        label = await session.get_one(MenuLabel, (guide.id, "fa"))
        label.label = "راهنمای مخصوص"
        support = await session.scalar(select(MenuNode).where(MenuNode.key == "support"))
        assert support is not None
        support.icon = "☎️"
    async with sessions.begin() as session:
        connection = await session.connection()
        await connection.run_sync(migrate, upgrade=False)
        assert (await session.get_one(BotText, ("welcome", "fa"))).value == "خوش آمدید."
        await connection.run_sync(migrate, upgrade=True)
    async with sessions() as session:
        children = await session.scalars(
            select(MenuNode).where(MenuNode.parent_id.is_not(None)).order_by(MenuNode.sort)
        )
        assert [(child.key, child.same_row) for child in children][:5] == [
            ("buy", False),
            ("my_services", False),
            ("wallet", False),
            ("trial", True),
            ("support", False),
        ]
        assert (await session.get_one(BotText, ("welcome", "fa"))).value == defaults.TEXTS[
            "welcome"
        ]["fa"]
        assert (await session.get_one(BotText, ("welcome", "en"))).value == "Operator welcome"
        nodes = {node.key: node for node in await session.scalars(select(MenuNode))}
        assert nodes["wallet"].icon == "💰"
        assert nodes["support"].icon == "☎️"
        assert nodes["guide"].icon is None
        assert (
            await session.get_one(MenuLabel, (nodes["guide"].id, "fa"))
        ).label == "راهنمای مخصوص"


async def test_typed_settings_cache_observes_commits_and_rollbacks(sessions: Sessions) -> None:
    store, other = SettingsStore(), SettingsStore()
    definition = defaults.PAYMENT_WINDOW
    async with sessions.begin() as session:
        assert await store.get(session, definition) == definition.default
        with pytest.raises(InvalidOperation):
            await store.set(session, definition, "40", actor=audit.SYSTEM)
        await store.set(session, definition, 40, actor=audit.SYSTEM)
    async with sessions.begin() as session:
        assert await other.get(session, definition) == 40
    async with sessions.begin() as session:
        await store.set(session, definition, 60, actor=audit.SYSTEM)
    async with sessions.begin() as session:
        assert await other.get(session, definition) == 60

    with pytest.raises(RuntimeError, match="rollback"):
        async with sessions.begin() as session:
            await store.set(session, definition, 80, actor=audit.SYSTEM)
            assert await other.get(session, definition) == 80
            raise RuntimeError("rollback")

    async with sessions.begin() as session:
        assert await other.get(session, definition) == 60
        entries = list(await session.scalars(select(AuditLog).order_by(AuditLog.id)))
        assert [(entry.before, entry.after) for entry in entries] == [(None, 40), (40, 60)]
