import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.base import StorageKey
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageReplyMarkup,
    EditMessageText,
    GetChatMember,
    GetMe,
    SendDocument,
    SendMessage,
    SendPhoto,
)
from aiogram.methods.base import TelegramMethod
from aiogram.types import ChatMemberLeft, ChatMemberMember, InlineKeyboardMarkup, Message, Update
from aiogram.types import User as TelegramUser
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import main
from app.bot.callbacks import CallbackSigner
from app.bot.dispatcher import BotRuntime, build_bot
from app.bot.handlers import LanguageChoice
from app.bot.middleware import Throttle
from app.bot.storage import PostgreSQLStorage
from app.core.config import Settings
from app.core.logging import correlation_id
from app.models import BotText, MenuLabel, MenuNode, User
from app.services import audit, defaults
from app.services.seed import seed
from app.services.settings import SettingsStore

Sessions = async_sessionmaker[AsyncSession]
pytestmark = pytest.mark.asyncio
_SENDER = {"id": 75001, "is_bot": False, "first_name": "<Example>", "language_code": "fa"}
_CHAT = {"id": 75001, "type": "private"}
_BOT = {"id": 123456, "is_bot": True, "first_name": "Example bot"}


class StubTelegram(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self.correlation: list[str | None] = []
        self.member = False
        self.fail_send = False
        self.unchanged = 0
        self._edits: dict[tuple[int | str | None, int | None], EditMessageText] = {}
        self._retired: set[tuple[int | str | None, int | None]] = set()
        self._deleted: set[tuple[int | str, int]] = set()

    async def make_request(
        self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        self.requests.append(method)
        self.correlation.append(correlation_id.get())
        if isinstance(method, EditMessageText | EditMessageReplyMarkup):
            key = (method.chat_id, method.message_id)
            unchanged = (
                self._edits.get(key) == method
                if isinstance(method, EditMessageText)
                else key in self._retired
            )
            if unchanged:
                self.unchanged += 1
                raise TelegramBadRequest(
                    method=method, message="Bad Request: message is not modified"
                )
            if isinstance(method, EditMessageText):
                self._edits[key] = method
            else:
                self._retired.add(key)
            return True
        if isinstance(method, SendMessage | SendPhoto | SendDocument):
            if self.fail_send:
                self.fail_send = False
                raise TelegramBadRequest(method=method, message="synthetic-private-error")
            return Message.model_validate({"message_id": 100, "date": 1760000000, "chat": _CHAT})
        if isinstance(method, AnswerCallbackQuery):
            return True
        if isinstance(method, GetMe):
            return TelegramUser.model_validate({**_BOT, "username": "example_mirana_bot"})
        if isinstance(method, DeleteMessage):
            target = (method.chat_id, method.message_id)
            if target in self._deleted:
                raise TelegramBadRequest(method=method, message="Message to delete not found")
            self._deleted.add(target)
            return True
        if isinstance(method, GetChatMember):
            user = TelegramUser.model_validate(_SENDER)
            return ChatMemberMember(user=user) if self.member else ChatMemberLeft(user=user)
        raise AssertionError(type(method).__name__)

    async def close(self) -> None:
        pass

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncIterator[bytes]:
        raise AssertionError("The bot core should not download files.")
        yield b""

    @property
    def sends(self) -> list[SendMessage]:
        return [item for item in self.requests if isinstance(item, SendMessage)]

    @property
    def screens(self) -> list[SendMessage | EditMessageText]:
        return [item for item in self.requests if isinstance(item, SendMessage | EditMessageText)]

    @property
    def answers(self) -> list[AnswerCallbackQuery]:
        return [item for item in self.requests if isinstance(item, AnswerCallbackQuery)]


def command_payload(number: int, text: str = "/start") -> dict[str, Any]:
    return {
        "update_id": number,
        "message": {
            "message_id": number,
            "date": 1760000000,
            "chat": _CHAT,
            "from": _SENDER,
            "text": text,
            "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}],
        },
    }


def text_payload(number: int, text: str) -> dict[str, Any]:
    update = command_payload(number, text)
    del update["message"]["entities"]
    return update


def callback_payload(number: int, data: str, *, photo: bool = False) -> dict[str, Any]:
    content = (
        {
            "photo": [{"file_id": "image", "file_unique_id": "image", "width": 32, "height": 32}],
        }
        if photo
        else {"text": "Current bot screen"}
    )
    return {
        "update_id": number,
        "callback_query": {
            "id": str(number),
            "from": _SENDER,
            "chat_instance": "synthetic",
            "data": data,
            "message": {
                "message_id": 101 if photo else 100,
                "date": 1760000000,
                "chat": _CHAT,
                "from": _BOT,
                **content,
            },
        },
    }


def callback_for(message: SendMessage | EditMessageText, label: str) -> str:
    assert isinstance(message.reply_markup, InlineKeyboardMarkup)
    button = next(
        button
        for row in message.reply_markup.inline_keyboard
        for button in row
        if button.text == label
    )
    assert button.callback_data is not None
    return button.callback_data


def settings(**kwargs: Any) -> Settings:
    return Settings(
        telegram_bot_token=SecretStr("123456:" + "X" * 35),
        app_encryption_key=SecretStr(Fernet.generate_key().decode()),
        **kwargs,
    )


async def init_bot(
    sessions: Sessions, *, throttle: Throttle | None = None
) -> tuple[BotRuntime, StubTelegram, Settings]:
    async with sessions.begin() as session:
        await seed(session)
    stub = StubTelegram()
    config = settings()
    return build_bot(config, sessions, session=stub, throttle=throttle), stub, config


async def feed(runtime: BotRuntime, payload: dict[str, Any]) -> None:
    await runtime.dispatcher.feed_update(runtime.bot, Update.model_validate(payload))


async def test_live_edit_of_menu_labels_order_visibility_and_old_callback(
    sessions: Sessions,
) -> None:
    runtime, stub, _ = await init_bot(sessions)
    await feed(runtime, command_payload(1))
    first = stub.sends[-1]
    old_wallet = callback_for(first, "💰 کیف پول")
    assert isinstance(first.reply_markup, InlineKeyboardMarkup)
    assert [[button.text for button in row] for row in first.reply_markup.inline_keyboard][:3] == [
        ["🛒 خرید اشتراک"],
        ["📦 سرویس‌های من"],
        ["💰 کیف پول"],
    ]
    assert first.reply_markup.inline_keyboard[0][0].style == "primary"
    assert first.text.startswith("<b>👋 به میرانا خوش آمدید</b>\n\n")
    assert stub.correlation[-1]

    async with sessions.begin() as session:
        buy = (await session.execute(select(MenuNode).where(MenuNode.key == "buy"))).scalar_one()
        profile = (
            await session.execute(select(MenuNode).where(MenuNode.key == "profile"))
        ).scalar_one()
        wallet = (
            await session.execute(select(MenuNode).where(MenuNode.key == "wallet"))
        ).scalar_one()
        label = await session.get_one(MenuLabel, (profile.id, "fa"))
        label.label = "Edited item"
        profile.sort = buy.sort - 1
        wallet.visibility_json = {"trust": 2}

    await feed(runtime, command_payload(2, "/menu"))
    menu = stub.sends[-1].reply_markup
    assert isinstance(menu, InlineKeyboardMarkup)
    assert menu.inline_keyboard[0][0].text == "👤 Edited item"
    assert [button.text for button in menu.inline_keyboard[2]] == ["📦 سرویس‌های من"]
    assert [button.text for button in menu.inline_keyboard[3]] == [
        "💬 پشتیبانی",
        "🧭 راهنمای اتصال",
    ]
    before = len(stub.sends)
    await feed(runtime, callback_payload(3, old_wallet))
    assert len(stub.sends) == before
    assert stub.answers[-1].text == defaults.TEXTS["unavailable"]["fa"]
    tampered = old_wallet[:-1] + ("x" if old_wallet[-1] != "x" else "y")
    await feed(runtime, callback_payload(4, tampered))
    assert len(stub.sends) == before and stub.answers[-1].show_alert


async def test_language_choice_survives_dispatcher_restart(sessions: Sessions) -> None:
    runtime, stub, config = await init_bot(sessions)
    await feed(runtime, command_payload(1))
    language_button = callback_for(stub.sends[-1], "🌐 زبان")
    await feed(runtime, callback_payload(2, language_button))
    english = callback_for(stub.screens[-1], "English")
    key = StorageKey(bot_id=runtime.bot.id, chat_id=_CHAT["id"], user_id=_SENDER["id"])
    assert await PostgreSQLStorage(sessions).get_state(key) == LanguageChoice.selecting.state

    second_stub = StubTelegram()
    restarted = build_bot(config, sessions, session=second_stub)
    await feed(restarted, callback_payload(3, english))
    assert second_stub.screens[-1].text.startswith("<b>🏠 Mirana main menu</b>\n\n")
    assert await PostgreSQLStorage(sessions).get_state(key) is None
    async with sessions() as session:
        assert (
            await session.scalar(select(User.lang).where(User.telegram_id == _SENDER["id"])) == "en"
        )


async def test_force_join_then_maintenance_and_block(sessions: Sessions) -> None:
    runtime, stub, _ = await init_bot(sessions)
    store = SettingsStore()
    async with sessions.begin() as session:
        await store.set(session, defaults.FORCE_JOIN, ["@example_channel"], actor=audit.SYSTEM)
    await feed(runtime, command_payload(1))
    challenge = stub.sends[-1]
    assert isinstance(challenge.reply_markup, InlineKeyboardMarkup)
    assert challenge.reply_markup.inline_keyboard[0][0].url == "https://t.me/example_channel"
    button = callback_for(challenge, defaults.TEXTS["join_check"]["fa"])
    stub.member = True
    await feed(runtime, callback_payload(2, button))
    assert stub.screens[-1].text.startswith("<b>🏠 منوی اصلی میرانا</b>\n\n")

    async with sessions.begin() as session:
        await store.set(session, defaults.MAINTENANCE_MODE, True, actor=audit.SYSTEM)
    await feed(runtime, command_payload(3))
    assert stub.sends[-1].text == defaults.TEXTS["maintenance"]["fa"]
    async with sessions.begin() as session:
        await session.execute(
            update(User).where(User.telegram_id == _SENDER["id"]).values(status="blocked")
        )
    await feed(runtime, command_payload(4))
    assert stub.sends[-1].text == defaults.TEXTS["blocked"]["fa"]


async def test_throttling_and_error_output(sessions: Sessions) -> None:
    clock = [10.0]
    runtime, stub, _ = await init_bot(sessions, throttle=Throttle(lambda: clock[0]))
    for number in range(1, 9):
        await feed(runtime, command_payload(number))
    assert len(stub.sends) == 6
    assert stub.sends[-1].text == defaults.TEXTS["rate_limited"]["fa"]
    clock[0] += 2
    stub.fail_send = True
    await feed(runtime, command_payload(9))
    assert stub.sends[-1].text == defaults.TEXTS["maintenance"]["fa"]
    assert stub.correlation[-1]


async def test_text_updates_and_html_escaping(sessions: Sessions) -> None:
    runtime, stub, _ = await init_bot(sessions)
    await feed(runtime, command_payload(1))
    async with sessions.begin() as session:
        row = await session.get_one(BotText, ("welcome", "fa"))
        row.value = "Edited <script>{{ name }}</script>"
    await feed(runtime, command_payload(2))
    assert stub.sends[-1].text == "<b>Edited &lt;script&gt;&lt;Example&gt;&lt;/script&gt;</b>"
    menu = stub.sends[-1]
    await feed(runtime, callback_payload(3, callback_for(menu, "👤 پروفایل من")))
    assert "&lt;Example&gt;" in stub.screens[-1].text
    callback_for(stub.screens[-1], defaults.TEXTS["back"]["fa"])
    await feed(runtime, callback_payload(4, callback_for(menu, "💬 پشتیبانی")))
    assert (
        stub.screens[-1].text.replace("<b>", "").replace("</b>", "")
        == defaults.TEXTS["support_home"]["fa"]
    )
    back = callback_for(stub.screens[-1], defaults.TEXTS["back"]["fa"])
    await feed(runtime, callback_payload(5, back))
    assert stub.screens[-1].text.startswith("<b>🏠 منوی اصلی میرانا</b>\n\n")


async def test_support_and_repeated_back_edit_one_message(sessions: Sessions) -> None:
    runtime, stub, _ = await init_bot(sessions)
    await feed(runtime, command_payload(1))
    support = callback_for(stub.sends[-1], "💬 پشتیبانی")
    await feed(runtime, callback_payload(2, support))
    screen = stub.screens[-1]
    assert isinstance(screen, EditMessageText) and screen.message_id == 100
    assert (
        screen.text.replace("<b>", "").replace("</b>", "") == defaults.TEXTS["support_home"]["fa"]
    )
    back = callback_for(screen, defaults.TEXTS["back"]["fa"])
    for update_id in (3, 4, 5):
        await feed(runtime, callback_payload(update_id, back))
    screen = stub.screens[-1]
    assert isinstance(screen, EditMessageText) and screen.message_id == 100
    assert screen.text.startswith("<b>🏠 منوی اصلی میرانا</b>\n\n")
    assert len(stub.sends) == 1
    assert stub.unchanged == 2
    assert all(not answer.show_alert for answer in stub.answers)


async def test_back_from_photo_retires_controls_and_opens_one_menu(sessions: Sessions) -> None:
    runtime, stub, config = await init_bot(sessions)
    back = CallbackSigner(config).sign("c", "h", bot_id=_BOT["id"], chat_id=75001, user_id=75001)
    await feed(runtime, callback_payload(1, back, photo=True))
    await feed(runtime, callback_payload(2, back, photo=True))
    retired = [item for item in stub.requests if isinstance(item, EditMessageReplyMarkup)]
    assert len(retired) == 2 and all(item.reply_markup is None for item in retired)
    assert len(stub.sends) == 1 and stub.unchanged == 1
    assert stub.sends[0].text.startswith("<b>🏠 منوی اصلی میرانا</b>\n\n")


async def test_fsm_data_merges_across_storage_instances(sessions: Sessions) -> None:
    initial, second = PostgreSQLStorage(sessions), PostgreSQLStorage(sessions)
    key = StorageKey(bot_id=1, chat_id=42, user_id=42)
    await initial.set_state(key, LanguageChoice.selecting)
    await asyncio.gather(
        initial.update_data(key, {"source": "start"}), second.update_data(key, {"step": 1})
    )
    assert await second.get_state(key) == LanguageChoice.selecting.state
    assert await second.get_data(key) == {"source": "start", "step": 1}
    assert await initial.get_data(replace(key, bot_id=2)) == {}


async def test_webhook_checks_secret_size_and_payload_before_dispatch(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions.begin() as session:
        await seed(session)
    config = settings(
        database_url=SecretStr("postgresql+asyncpg://localhost/test_db"),
        telegram_mode="webhook",
        telegram_webhook_secret=SecretStr("synthetic-webhook-secret"),
    )
    stub = StubTelegram()
    monkeypatch.setattr(main, "create_engine", lambda _: sessions.kw["bind"])
    monkeypatch.setattr(
        main, "build_bot", lambda supplied, sessions: build_bot(supplied, sessions, session=stub)
    )
    app = main.create_app(config)
    header = {"X-Telegram-Bot-Api-Secret-Token": "synthetic-webhook-secret"}
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        endpoint = "/tg/webhook"
        bad = await client.post(endpoint, json=command_payload(1))
        duplicate = await client.post(
            endpoint, headers=[*header.items(), *header.items()], json=command_payload(1)
        )
        invalid = await client.post(endpoint, headers=header, content=b"{}")
        oversized = await client.post(endpoint, headers=header, content=b"a" * (256 * 1024 + 1))
        assert (
            bad.status_code,
            duplicate.status_code,
            invalid.status_code,
            oversized.status_code,
        ) == (403, 403, 400, 413)
        assert not stub.requests
        valid = await client.post(endpoint, headers=header, json=command_payload(2))
        assert valid.status_code == 200
        assert (
            stub.sends[-1].text.replace("<b>", "").replace("</b>", "")
            == defaults.TEXTS["welcome"]["fa"]
        )
        assert stub.correlation[-1] == valid.headers["X-Request-ID"]
