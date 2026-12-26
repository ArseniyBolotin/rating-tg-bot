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
    context.args = ["9", "@Alice_1", "10", "Bob", "8"]
    with_pool.side_effect = [{"Alice_1": 1500.0}, None]

    await main.score(update, context)

    scores, ratings = with_pool.call_args.args[4:6]
    assert list(with_pool.call_args_list[0].args[3]) == ["Alice_1", "Bob"]
    assert scores == {"Alice_1": 10, "Bob": 8}
    assert ratings.keys() == scores.keys()
    assert with_pool.call_args.kwargs["played_on"] is None
    assert with_pool.call_args.kwargs["generations"] == 9
    lines = context.bot.send_message.await_args.kwargs["text"].splitlines()
    assert lines[0].startswith("Alice_1 1500 -> ")
    assert lines[1].startswith("Bob ? -> ")
    assert lines[2] == "Поколений: 9"


@pytest.mark.asyncio
async def test_score_rejects_duplicate_player_before_writing(command):
    update, context, with_pool = command
    context.args = ["10", "@Alice_1", "10", "Bob", "8", "Alice_1", "7"]
    await main.score(update, context)

    with_pool.assert_not_called()
    text = context.bot.send_message.await_args.kwargs["text"]
    assert "Alice_1 указан дважды" in text
    assert "@" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", [
    "", "нерейтинговая", "01.03.2024", "0", "-2", "1.5", "2147483648",
    "31.02.2024 9", "01.03.2024 9 02.03.2024", "9 2999-01-01",
    "9 нерейтинговая --unrated", "10 11",
])
async def test_invalid_game_details_never_touch_db(command, prefix):
    update, context, with_pool = command
    context.args = prefix.split() + ["Alice", "10", "Bob", "8"]
    await main.score(update, context)
    with_pool.assert_not_called()
    message = context.bot.send_message.await_args.kwargs["text"]
    if not prefix:
        assert "/score 10" in message and "поколений" in message


@pytest.mark.asyncio
async def test_unrated_without_date_skips_elo(command, monkeypatch):
    update, context, with_pool = command
    context.args = "10 Нерейтинговая @Alice 7.5 Bob 8".split()
    monkeypatch.setattr(main, "MultiEloRS", Mock(side_effect=AssertionError))
    await main.score(update, context)
    assert with_pool.call_count == 1
    assert with_pool.call_args.args[1] is main.db.save_game_results
    assert with_pool.call_args.args[4:] == ({"Alice": 7.5, "Bob": 8}, None)
    assert with_pool.call_args.kwargs["played_on"] is None
    text = context.bot.send_message.await_args.kwargs["text"]
    assert text == "Bob 8\nAlice 7.5\nПоколений: 10 · Нерейтинговая партия"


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
