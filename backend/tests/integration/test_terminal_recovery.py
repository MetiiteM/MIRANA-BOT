import secrets
from datetime import timedelta

import pyotp
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.errors import InvalidOperation
from app.core.security import SecretBox
from app.jobs import queue
from app.models import Admin, AdminPasskey, AdminRecoveryCode, AdminSession, AuditLog, Role
from app.services import seed, terminal
from tests.integration.test_bot_runtime import settings
from tests.integration.test_commerce import Sessions


@pytest.mark.asyncio
async def test_terminal_factor_recovery_replaces_factor_after_verification(
    sessions: Sessions,
) -> None:
    cipher = SecretBox(settings())
    password = SecretStr(secrets.token_urlsafe(30))
    original = pyotp.TOTP(pyotp.random_base32())
    replacement = pyotp.TOTP(pyotp.random_base32())
    async with sessions.begin() as db:
        await seed.seed(db)
        role = await db.scalar(select(Role).where(Role.key == "owner"))
        assert role is not None
        now = await queue.database_now(db)
        admin_id = await terminal.create_admin(
            db,
            cipher,
            "test-terminal-admin",
            role.id,
            password,
            SecretStr(original.secret),
            SecretStr(original.at(now.timestamp())),
        )
        db.add_all(
            (
                AdminPasskey(
                    admin_id=admin_id,
                    credential_id=secrets.token_bytes(32),
                    public_key=secrets.token_bytes(32),
                    sign_count=0,
                    label="test key",
                ),
                AdminRecoveryCode(admin_id=admin_id, code_hash=secrets.token_hex(32)),
                AdminSession(
                    token_hash=secrets.token_hex(32),
                    admin_id=admin_id,
                    security_version=1,
                    expires_at=now + timedelta(minutes=30),
                    last_seen_at=now,
                    request_window_at=now,
                ),
            )
        )
    async with sessions.begin() as db:
        admin = await db.get_one(Admin, admin_id)
        current_version = admin.security_version
        assert admin.totp_secret_enc is not None
        with pytest.raises(InvalidOperation):
            await terminal.recover_admin(
                db,
                admin_id,
                authenticator=(cipher, SecretStr(replacement.secret), SecretStr("bad")),
            )
        assert cipher.decrypt(admin.totp_secret_enc).get_secret_value() == original.secret
        now = await queue.database_now(db)
        await terminal.recover_admin(
            db,
            admin_id,
            authenticator=(
                cipher,
                SecretStr(replacement.secret),
                SecretStr(replacement.at(now.timestamp())),
            ),
        )
        assert admin.security_version == current_version + 1
        assert cipher.decrypt(admin.totp_secret_enc).get_secret_value() == replacement.secret
        assert await db.scalar(select(func.count()).select_from(AdminPasskey)) == 0
        assert await db.scalar(select(func.count()).select_from(AdminRecoveryCode)) == 0
        assert await db.scalar(select(func.count()).select_from(AdminSession)) == 0
        entry = await db.scalar(select(AuditLog).where(AuditLog.action == "admin.two_factor_reset"))
        assert entry is not None and entry.actor_type == "system"
