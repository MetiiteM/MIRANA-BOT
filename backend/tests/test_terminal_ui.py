from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from textual.widgets import Input, Static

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
        assert terminal_panel.query_one("#wordmark", Static).display
        prompt = terminal_panel.query_one("#entry", Input)
        assert prompt.region.y < 24
        await pilot.resize_terminal(60, 18)
        assert not terminal_panel.query_one("#wordmark", Static).display
        assert prompt.region.bottom <= 18
        await pilot.resize_terminal(80, 24)
        await pilot.press("3", "enter", "2", "enter", "e", "l", "i")
        assert terminal_panel.current.title == "Find a user"
        assert prompt.value == "eli"
        await pilot.press("escape", "0", "enter")
        assert terminal_panel.current.title == "Main menu"
        await pilot.press("x")
        assert not prompt.value
        await pilot.press("4")
        assert terminal_panel.current.title == "Main menu"
        await pilot.press("enter")
        assert len([option for option in terminal_panel.current.options if option != "9"]) == 7
        await pilot.press("9", "enter")
        assert terminal_panel.current.lines == ("Page 2",)
        assert terminal_panel.current.options["1"][0] == "Record 8"
        await pilot.press("8", "enter", "0", "enter", "9", "enter", "1", "enter", "1", "enter")
        assert terminal_panel.current.title == "Confirm"
        await pilot.press("enter")
        action.assert_not_awaited()
        await pilot.press("1", "enter", "1", "enter")
        action.assert_awaited_once_with(None, enabled=True)
        await pilot.press("0", "enter", "5", "enter")
        assert terminal_panel.current.title == "Bot content and plans"
        assert prompt.region.bottom <= 24
        await pilot.press("3", "enter", "1", "enter")
        assert terminal_panel.current.title == "Welcome"
        assert terminal_panel.current.options["1"][0] == "Persian"
        await pilot.press(*("0", "enter") * 5)
    assert terminal_panel.return_value == 0
