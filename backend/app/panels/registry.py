from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from pydantic import SecretStr

from app.panels.base import PanelConfigurationError, PanelDriver
from app.panels.xui.config import parse_credentials
from app.panels.xui.driver import open_xui


@asynccontextmanager
async def _open_xui(url: str, credentials: SecretStr) -> AsyncIterator[PanelDriver]:
    async with open_xui(url, parse_credentials(credentials)) as driver:
        yield driver


Factory = Callable[[str, SecretStr], AbstractAsyncContextManager[PanelDriver]]
_FACTORIES: dict[str, Factory] = {"xui": _open_xui}


def open_panel(
    kind: str, url: str, credentials: SecretStr
) -> AbstractAsyncContextManager[PanelDriver]:
    factory = _FACTORIES.get(kind)
    if factory is None:
        raise PanelConfigurationError("The configured panel driver is unsupported.")
    return factory(url, credentials)
