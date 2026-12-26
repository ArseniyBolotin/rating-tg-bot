from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src import main


@pytest.fixture
def command(monkeypatch):
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=123),
        effective_message=SimpleNamespace(reply_to_message=None),
    )
    context = SimpleNamespace(bot=AsyncMock(), application=SimpleNamespace(bot_data={}))
    with_pool = Mock()
    monkeypatch.setattr(main.db, "with_pool", with_pool)
    return update, context, with_pool


@pytest.mark.asyncio
async def test_score_looks_up_saves_and_sends_plain_names(command):
    update, context, with_pool = command
    context.args = ["@Alice_1", "10", "Bob", "8"]
    with_pool.side_effect = [{"Alice_1": 1500.0}, None]

    await main.score(update, context)

    scores, ratings = with_pool.call_args.args[4:6]
    assert list(with_pool.call_args_list[0].args[3]) == ["Alice_1", "Bob"]
    assert scores == {"Alice_1": 10, "Bob": 8}
    assert ratings.keys() == scores.keys()
    lines = context.bot.send_message.await_args.kwargs["text"].splitlines()
    assert lines[0].startswith("Alice_1 1500 -> ")
    assert lines[1].startswith("Bob ? -> ")


@pytest.mark.asyncio
async def test_score_rejects_duplicate_player_before_writing(command):
    update, context, with_pool = command
    context.args = ["@Alice_1", "10", "Bob", "8", "Alice_1", "7"]
    await main.score(update, context)

    with_pool.assert_not_called()
    text = context.bot.send_message.await_args.kwargs["text"]
    assert "Alice_1 указан дважды" in text
    assert "@" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("username", ["Alice_1", "@Alice_1", None])
async def test_poll_answer_preserves_account_id_and_stores_plain_name(command, username):
    update, context, with_pool = command
    update.poll_answer = SimpleNamespace(
        poll_id="p", option_ids=[0], user=SimpleNamespace(id=42, username=username)
    )
    await main.on_poll_answer(update, context)

    with_pool.assert_called_once_with(
        None, main.db.upsert_poll_answer, "p", "42", "Alice_1" if username else None, True
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("from_poll", [False, True])
async def test_shuffle_sends_plain_names(command, from_poll):
    update, context, with_pool = command
    context.args = ["mars"]
    if from_poll:
        update.effective_message.reply_to_message = SimpleNamespace(
            poll=SimpleNamespace(id="p")
        )
        with_pool.return_value = ["@Alice_1", "@bobby"]
    else:
        context.args.extend(["@Alice_1", "bobby"])

    await main.shuffle(update, context)

    header, *players = context.bot.send_message.await_args.kwargs["text"].splitlines()
    assert header.startswith("Map: ")
    assert sorted(players) == ["Alice_1", "bobby"]


@pytest.mark.asyncio
async def test_poll_removes_mentions_but_keeps_email(command):
    update, context, _ = command
    context.args = ["Игра", "(@Alice_1,", "@bobby)", "team@example.org"]

    await main.poll(update, context)

    question = context.bot.send_poll.await_args.kwargs["question"]
    assert question == "Игра (Alice_1, bobby) team@example.org"
