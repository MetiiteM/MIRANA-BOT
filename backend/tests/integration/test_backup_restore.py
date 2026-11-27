from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.db import create_session_factory
from app.core.errors import InvalidOperation
from app.core.security import SecretBox
from app.models import Payment, Receipt, User
from app.services import backups
from tests.integration.conftest import ROOT, _upgrade
from tests.integration.test_bot_runtime import settings
from tests.integration.test_commerce import Sessions

pytestmark = pytest.mark.asyncio


async def test_encrypted_database_backup_and_restore(sessions: Sessions, tmp_path: Path) -> None:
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
        )
        destination = SecretStr(restored_url.render_as_string(hide_password=False))
        cipher = SecretBox(config)
        source = create_async_engine(source_url, hide_parameters=True)
        restored = create_async_engine(restored_url, hide_parameters=True)
        try:
            async with source.begin() as connection:
                await connection.run_sync(_upgrade)
            async with create_session_factory(source).begin() as session:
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
            archive = tmp_path / "backup.mbak"
            await backups.dump(config, archive)
            encrypted = archive.read_bytes()
            assert b"PGDMP" not in encrypted and b"backup-round-trip" not in encrypted
            broken = tmp_path / "tampered.mbak"
            broken.write_bytes(encrypted[:-1] + bytes([encrypted[-1] ^ 1]))
            with pytest.raises(InvalidOperation, match="backup key"):
                await backups.restore(config, broken, destination)
            async with restored.connect() as connection:
                assert not await connection.scalar(text("SELECT to_regclass('public.users')"))
            await backups.restore(config, archive, destination)
            async with create_session_factory(restored)() as session:
                assert await session.scalar(select(User.name)) == "backup-round-trip"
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
