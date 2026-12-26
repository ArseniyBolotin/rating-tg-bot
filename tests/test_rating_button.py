from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Chat, MenuButtonDefault, MenuButtonWebApp, User, WebAppInfo
from telegram.constants import ChatType
from telegram.error import NetworkError

from src import main, rating_button


def profile(enabled):
    return User(
        id=42, first_name="Bot", username="test_bot",
        is_bot=True, has_main_web_app=enabled,
    )


@pytest.fixture
def command(monkeypatch):
    bot = AsyncMock()
    bot.bot = bot.get_me.return_value = profile(False)
    bot.get_chat_menu_button.return_value = MenuButtonWebApp(
        text="Рейтинг", web_app=WebAppInfo("https://example.org/ratings/")
    )
    bot.send_poll.return_value = SimpleNamespace(
        message_id=7, poll=SimpleNamespace(id="p1")
    )
    ctx = SimpleNamespace(bot=bot, args=[], application=SimpleNamespace(bot_data={}))
    update = SimpleNamespace(effective_chat=Chat(id=123, type=ChatType.PRIVATE))
    monkeypatch.setattr(main.db, "with_pool", Mock(return_value={"@Alice": 1512.4}))
    return update, ctx


def button(send):
    markup = send.await_args.kwargs["reply_markup"].to_dict()
    [[item]] = markup["inline_keyboard"]
    assert item.pop("text") == "📈 Открыть рейтинг"
    return item


@pytest.mark.asyncio
async def test_private_deep_link_and_poll_use_menu_app(command):
    update, ctx = command
    ctx.args = ["rating"]
    await main.start(update, ctx)
    expected = {"web_app": {"url": "https://example.org/ratings/"}}
    assert button(ctx.bot.send_message) == expected

    ctx.args = []
    await main.poll(update, ctx)
    assert button(ctx.bot.send_poll) == expected
    ctx.bot.get_chat_menu_button.assert_awaited_once()
    ctx.bot.get_me.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [ChatType.GROUP, ChatType.SUPERGROUP])
@pytest.mark.parametrize("enabled", [False, True])
async def test_group_messages_errors_and_polls_use_links(command, kind, enabled):
    update, ctx = command
    update.effective_chat = Chat(id=-123, type=kind)
    ctx.bot.get_me.return_value = profile(enabled)
    param = "startapp" if enabled else "start"
    expected = {"url": f"https://t.me/test_bot?{param}=rating"}

    await main.rating(update, ctx)
    assert button(ctx.bot.send_message) == expected
    assert ctx.bot.send_message.await_args.kwargs["text"] == "Alice 1512"
    await main.score(update, ctx)
    assert ctx.bot.send_message.await_count == 2
    assert button(ctx.bot.send_message) == expected
    await main.poll(update, ctx)
    assert button(ctx.bot.send_poll) == expected
    ctx.bot.get_me.assert_awaited_once()
    ctx.bot.get_chat_menu_button.assert_not_awaited()


@pytest.mark.asyncio
async def test_group_switches_to_main_app_and_keeps_link_on_timeout(command, monkeypatch):
    update, ctx = command
    update.effective_chat = Chat(id=-123, type=ChatType.SUPERGROUP)
    ctx.bot.get_me.side_effect = [profile(False), profile(True), NetworkError("offline")]
    monkeypatch.setattr(rating_button, "monotonic", iter([100, 161, 222]).__next__)
    for param in ("start", "startapp", "startapp"):
        await main.rating(update, ctx)
        assert button(ctx.bot.send_message) == {"url": f"https://t.me/test_bot?{param}=rating"}


@pytest.mark.asyncio
async def test_private_menu_refresh_uses_last_valid_address_on_timeout(command, monkeypatch):
    update, ctx = command
    menu = ctx.bot.get_chat_menu_button
    menu.side_effect = [
        menu.return_value,
        NetworkError("offline"),
        MenuButtonWebApp(text="Рейтинг", web_app=WebAppInfo("https://example.org/new/")),
    ]
    monkeypatch.setattr(rating_button, "monotonic", iter([100, 161, 162, 172]).__next__)
    for path in ("ratings", "ratings", "ratings", "new"):
        await main.start(update, ctx)
        assert button(ctx.bot.send_message) == {"web_app": {"url": f"https://example.org/{path}/"}}
    assert menu.await_count == 3


@pytest.mark.asyncio
async def test_first_group_lookup_timeout_uses_initialized_bot(command):
    update, ctx = command
    update.effective_chat = Chat(id=-123, type=ChatType.GROUP)
    ctx.bot.get_me.side_effect = NetworkError("offline")
    await main.rating(update, ctx)
    assert button(ctx.bot.send_message) == {"url": "https://t.me/test_bot?start=rating"}


@pytest.mark.asyncio
async def test_private_missing_menu_never_loops_to_start(command):
    update, ctx = command
    ctx.bot.get_chat_menu_button.return_value = MenuButtonDefault()
    ctx.bot.get_me.side_effect = NetworkError("offline")
    await main.start(update, ctx)
    assert ctx.bot.send_message.await_args.kwargs["reply_markup"] is None
