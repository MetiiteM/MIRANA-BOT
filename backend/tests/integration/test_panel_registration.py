import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import SecretBox
from app.models import AuditLog
from app.panels.base import PanelConflict
from app.panels.xui.config import XuiCredentials, parse_credentials
from app.services import audit, panels


@pytest.mark.asyncio
async def test_panel_registration_encrypts_credentials_and_audits_change(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    cipher = SecretBox(Settings(app_encryption_key=SecretStr(Fernet.generate_key().decode())))
    credentials = XuiCredentials(
        username=SecretStr("sample-user"),
        password=SecretStr("sample-password"),
        identity_key=SecretStr("sample-identity-" * 3),
    )
    async with sessions.begin() as session:
        args = {
            "name": "Test panel",
            "url": "https://panel.example.invalid/prefix",
            "credentials": credentials,
            "cipher": cipher,
            "actor": audit.SYSTEM,
        }
        panel_id = await panels.register_xui(session, **args)
        with pytest.raises(PanelConflict):
            await panels.register_xui(session, **args)
        panel = await panels.get_panel(session, "Test panel")
        assert panel.id == panel_id
        assert "sample-password" not in panel.credentials_enc
        assert parse_credentials(cipher.decrypt(panel.credentials_enc)) == credentials
        entry = (await session.execute(select(AuditLog))).scalar_one()
        assert entry.action == "panel.add" and entry.after == {
            "type": "xui",
            "auth_mode": "cookie_login",
        }
