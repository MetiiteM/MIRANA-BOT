from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import control, terminal_ui
from app.services import terminal


@pytest.mark.asyncio
async def test_numeric_page_back_and_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    records = [control.Row(identifier, f"Record {identifier}") for identifier in range(1, 12)]

    async def page(
        _db: AsyncSession,
        *,
        kind: control.Listing,
        offset: int,
        search: str | None,
        user_id: int | None,
    ) -> list[control.Row]:
        assert kind == "orders"
        return records[offset : offset + 8]

    async def transaction(operation: Callable[..., Awaitable[object]]) -> object:
        return await operation(None)

    action = AsyncMock()
    monkeypatch.setattr(terminal_ui, "transaction", transaction)
    monkeypatch.setattr(control, "records", page)
    monkeypatch.setattr(terminal, "maintenance", action)
    terminal_panel = terminal_ui.TerminalPanel(hosted=False)
    async with terminal_panel.run_test(size=(80, 24)) as pilot:
        assert terminal_panel.current.title == "Main menu"
        await pilot.press("4")
        assert len([option for option in terminal_panel.current.options if option != "9"]) == 7
        await pilot.press("9")
        assert terminal_panel.current.lines == ("Page 2",)
        assert terminal_panel.current.options["1"][0] == "Record 8"
        await pilot.press("8", "0", "9", "1", "1")
        assert terminal_panel.current.title == "Confirm"
        await pilot.press("enter")
        action.assert_not_awaited()
        await pilot.press("1", "1")
        action.assert_awaited_once_with(None, enabled=True)
        await pilot.press("0", "0", "0")
    assert terminal_panel.return_value == 0
