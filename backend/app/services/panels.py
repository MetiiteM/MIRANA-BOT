from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import SecretBox
from app.models import Panel
from app.panels.base import PanelConfigurationError, PanelConflict, PanelDriver, PanelNotFound
from app.panels.registry import open_panel
from app.panels.xui.config import XuiCredentials, base_url
from app.services import audit


async def register_xui(
    session: AsyncSession,
    *,
    name: str,
    url: str,
    credentials: XuiCredentials,
    cipher: SecretBox,
    actor: audit.Actor,
    is_staging: bool = False,
) -> int:
    name = name.strip()
    if not name or len(name) > 128:
        raise PanelConfigurationError("Use a panel name between 1 and 128 characters.")
    statement = (
        insert(Panel)
        .values(
            name=name,
            type="xui",
            base_url=base_url(url),
            auth_mode=credentials.auth_mode,
            is_staging=is_staging,
            credentials_enc=cipher.encrypt(credentials.plaintext_for_encryption()),
        )
        .on_conflict_do_nothing(index_elements=[Panel.name])
        .returning(Panel.id)
    )
    panel_id = await session.scalar(statement)
    if panel_id is None:
        raise PanelConflict("A panel already uses this name.")
    await audit.log(
        session,
        actor=actor,
        action="panel.add",
        entity="panel",
        entity_id=panel_id,
        after={
            "type": "xui",
            "auth_mode": credentials.auth_mode,
            **({"is_staging": True} if is_staging else {}),
        },
    )
    return panel_id


async def get_panel(session: AsyncSession, name: str) -> Panel:
    panel = await session.scalar(select(Panel).where(Panel.name == name))
    if panel is None:
        raise PanelNotFound("No configured panel has this name.")
    return panel


@asynccontextmanager
async def driver_for(panel: Panel, cipher: SecretBox) -> AsyncIterator[PanelDriver]:
    async with open_panel(
        panel.type, panel.base_url, cipher.decrypt(panel.credentials_enc)
    ) as driver:
        yield driver
