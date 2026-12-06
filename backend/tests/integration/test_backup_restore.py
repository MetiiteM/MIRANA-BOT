from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import uuid4

import pytest
from aiogram import Bot
from aiogram.methods import SendDocument, SendMessage
from aiogram.types import FSInputFile
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.bot import topic_delivery
from app.core.admin_credentials import hash_password
from app.core.config import Settings
from app.core.db import create_session_factory
from app.core.errors import InvalidOperation
from app.core.security import SecretBox
from app.jobs import queue
from app.jobs.worker import execute_claim
from app.models import Admin, Job, Payment, Receipt, Role, TelegramAdminAccess, User
from app.services import audit, backups, defaults, topic_reports
from app.services.settings import SettingsStore
from tests.integration.conftest import ROOT, _upgrade
from tests.integration.test_bot_runtime import StubTelegram, settings
from tests.integration.test_commerce import Sessions

pytestmark = pytest.mark.asyncio


async def test_encrypted_database_backup_and_restore(
    sessions: Sessions, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = sessions.kw["bind"].url
    template = create_async_engine(base, isolation_level="AUTOCOMMIT", hide_parameters=True)
    source_name, restored_name = (f"mirana_test_backup_{uuid4().hex}" for _ in range(2))
    databases: list[str] = []
    try:
        async with template.connect() as admin:
            allowed = await admin.scalar(
                text("SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname=current_user")
            )
            if not allowed:
                pytest.skip(
                    "Backup round trip needs permission to create disposable PostgreSQL databases."
                )
            for name in (source_name, restored_name):
                await admin.execute(text(f'CREATE DATABASE "{name}"'))
                databases.append(name)
        source_url = base.set(database=source_name)
        restored_url = base.set(database=restored_name)
        config = settings(
            database_url=SecretStr(source_url.render_as_string(hide_password=False)),
            postgres_bin_dir=Settings(_env_file=ROOT / ".env").postgres_bin_dir,
            backup_dir=tmp_path / "backups",
        )
        destination = SecretStr(restored_url.render_as_string(hide_password=False))
        cipher = SecretBox(config)
        source = create_async_engine(source_url, hide_parameters=True)
        restored = create_async_engine(restored_url, hide_parameters=True)
        try:
            async with source.begin() as connection:
                await connection.run_sync(_upgrade)
                await connection.execute(text("CREATE SCHEMA mirana_bot_12345678"))
                await connection.execute(
                    text("CREATE TABLE mirana_bot_12345678.customers (id int)")
                )
                await connection.execute(
                    text(
                        "INSERT INTO storefronts "
                        "(bot_id, label, username, token_enc, webhook_secret_enc) "
                        "VALUES (12345678, 'Example', 'extra_example', 'fixture', 'fixture')"
                    )
                )
            async with create_session_factory(source).begin() as session:
                role = Role(key="owner", label="Fixture owner")
                session.add(role)
                await session.flush()
                admin = Admin(
                    username="fixture-admin",
                    role_id=role.id,
                    telegram_id=12345,
                    password_hash=await hash_password(SecretStr("synthetic-backup-owner-only")),
                )
                session.add(admin)
                await session.flush()
                now = datetime.now(UTC)
                session.add(
                    TelegramAdminAccess(
                        admin_id=admin.id,
                        security_version=admin.security_version,
                        telegram_id=12345,
                        bot_id=123456,
                        generation="fixture",
                        code_expires_at=now,
                        confirmed_until=now,
                        persistent_owner=True,
                    )
                )
                user = User(telegram_id=8675309, name="backup-round-trip")
                session.add(user)
                await session.flush()
                payment = Payment(
                    user_id=user.id,
                    kind="wallet_topup",
                    provider="card_to_card",
                    amount=200,
                    status="pending",
                    idempotency_key="backup-payment",
                )
                session.add(payment)
                await session.flush()
                session.add(
                    Receipt(
                        payment_id=payment.id,
                        file_path="private",
                        image_enc=cipher.seal(b"synthetic-restore-image"),
                        sha256="1" * 64,
                    )
                )
            target = defaults.TopicDestination(chat_id=-1001234567890, thread_id=42)
            async with sessions.begin() as db:
                await SettingsStore().set(
                    db,
                    defaults.ADMIN_TOPICS,
                    defaults.TopicRoutes(backups=target),
                    actor=audit.SYSTEM,
                )
                request = await queue.enqueue(db, backups.BACKUP, {})
                archive = backups.archive_for_job(config, request)
                claim = await queue.claim(db, "backup-test", [backups.BACKUP])
            assert claim is not None
            assert await execute_claim(
                sessions, claim, {backups.BACKUP: partial(backups.run, settings=config)}
            )
            encrypted = archive.read_bytes()
            assert b"PGDMP" not in encrypted and b"backup-round-trip" not in encrypted
            stub = StubTelegram()
            assert config.telegram_bot_token is not None
            bot = Bot(config.telegram_bot_token.get_secret_value(), session=stub)
            handler = partial(topic_delivery.send_backup, bot, config)
            async with sessions.begin() as db:
                delivery = await queue.claim(db, "telegram-test", [topic_reports.DELIVER_BACKUP])
            assert delivery is not None
            stub.fail_send = True
            assert not await execute_claim(
                sessions, delivery, {topic_reports.DELIVER_BACKUP: handler}
            )
            async with sessions.begin() as db:
                assert (await db.get_one(Job, claim.job_id)).status == "completed"
                retry = await db.get_one(Job, delivery.job_id)
                retry.run_at = await queue.database_now(db)
            async with sessions.begin() as db:
                delivery = await queue.claim(db, "telegram-test", [topic_reports.DELIVER_BACKUP])
            assert delivery is not None
            assert await execute_claim(sessions, delivery, {topic_reports.DELIVER_BACKUP: handler})
            upload = stub.requests[-1]
            assert isinstance(upload, SendDocument) and isinstance(upload.document, FSInputFile)
            assert (upload.chat_id, upload.message_thread_id) == (target.chat_id, target.thread_id)
            assert Path(upload.document.path).read_bytes() == encrypted
            async with sessions.begin() as db:
                report = await db.get_one(Job, delivery.job_id)
                monkeypatch.setattr(topic_delivery, "TELEGRAM_FILE_LIMIT", 1)
                await handler(db, report)
                assert isinstance(stub.requests[-1], SendMessage)
                assert "بزرگ‌تر" in stub.requests[-1].text
                recipients = defaults.TopicRoutes(
                    backups=target.model_copy(update={"thread_id": 43})
                )
                await SettingsStore().set(db, defaults.ADMIN_TOPICS, recipients, actor=audit.SYSTEM)
                before = len(stub.requests)
                await handler(db, report)
                assert len(stub.requests) == before
            broken = tmp_path / "tampered.mbak"
            broken.write_bytes(encrypted[:-1] + bytes([encrypted[-1] ^ 1]))
            with pytest.raises(InvalidOperation, match="backup key"):
                await backups.restore(config, broken, destination)
            async with restored.connect() as connection:
                assert not await connection.scalar(text("SELECT to_regclass('public.users')"))
            await backups.restore(config, archive, destination)
            async with create_session_factory(restored)() as session:
                assert await session.scalar(select(User.name)) == "backup-round-trip"
                assert await session.scalar(text("SELECT count(*) FROM storefronts")) == 0
                assert not await session.scalar(
                    text("SELECT to_regclass('mirana_bot_12345678.customers')")
                )
                assert (
                    await session.scalar(select(func.count()).select_from(TelegramAdminAccess)) == 0
                )
                image = await session.scalar(select(Receipt.image_enc))
                assert image is not None and cipher.unseal(image) == b"synthetic-restore-image"
                assert (
                    await session.scalar(text("SELECT version_num FROM alembic_version"))
                    == ScriptDirectory.from_config(
                        Config(str(ROOT / "alembic.ini"))
                    ).get_current_head()
                )
            with pytest.raises(InvalidOperation, match="empty database"):
                await backups.restore(config, archive, destination)
        finally:
            await source.dispose()
            await restored.dispose()
    finally:
        try:
            async with template.connect() as admin:
                for name in databases:
                    await admin.execute(text(f'DROP DATABASE "{name}"'))
        finally:
            await template.dispose()
