import math
import logging
import random
import re
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

from psycopg2 import pool
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    ContextTypes,
    CommandHandler,
    PollAnswerHandler,
    filters,
)

from .config import load_config
from . import constants
from .game_scores import CORPORATIONS, CORPORATION_HELP, PlayerScore, read_corporation
from .rating_button import rating_keyboard
from .rating_systems.multielo import MultiEloRS
from .repository import db


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)


def without_mentions(text: str) -> str:
    """Remove @ before handles in outgoing text, preserving email addresses."""
    return re.sub(r"(?<!\w)@+(?=\w)", "", text)


async def send_message(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, *, start_arg=None):
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=without_mentions(text),
        reply_markup=await rating_keyboard(update, context, start_arg=start_arg),
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_message(
        update,
        context,
        "Кнопка под сообщением в группе открывает её рейтинг. "
        "В меню бота можно выбрать одну из своих групп.",
        start_arg=context.args[0] if context.args and len(context.args) == 1 else None,
    )


def player_name(nickname: str) -> str:
    """Keep the original spelling, excluding Telegram's mention prefix."""
    return nickname.lstrip("@")


SCORE_HELP = (
    "Сначала укажите число поколений (целое число больше нуля).\n"
    "Для каждого игрока нужны ник, очки и корпорация. Можно использовать сокращения.\n"
    "/score 10 Alice 67 eco Bob 64 mg\n"
    "Дату и пометку «нерейтинговая» можно добавить по отдельности или вместе.\n"
    "/score 05.12.2026 10 нерейтинговая Alice 67 Ecoline Bob 64 Mining Guild\n\n"
    + CORPORATION_HELP
)


def parse_scores(args: list[str] | None) -> dict[str, PlayerScore]:
    """Bind each corporation to the player before sorting by score or rating."""
    fields = args or []
    scores = {}
    i = 0
    while i < len(fields):
        name = player_name(fields[i])
        if not name:
            raise ValueError("Укажите ник игрока.")
        if name in scores:
            raise ValueError(f"Игрок {name} указан дважды. Партия не сохранена.")
        try:
            points = float(fields[i + 1])
            if not math.isfinite(points):
                raise ValueError
        except (ValueError, IndexError):
            raise ValueError(f"Укажите очки игрока {name} числом.") from None
        code, i = read_corporation(fields, i + 2, name)
        scores[name] = PlayerScore(points, code)
    return scores


def parse_game(args: list[str] | None) -> tuple[int, date | None, bool, dict[str, PlayerScore]]:
    played_on = None
    rated = True
    fields = []
    for token in args or ():
        if token.casefold() in ("нерейтинговая", "--unrated"):
            if not rated:
                raise ValueError("Пометка «нерейтинговая» указана дважды.")
            rated = False
        elif re.fullmatch(r"[0-9]+[./-][0-9]+[./-][0-9]+", token):
            if played_on is not None:
                raise ValueError("Укажите только одну дату партии.")
            try:
                fmt = "%d.%m.%Y" if "." in token else "%Y-%m-%d"
                played_on = datetime.strptime(token, fmt).date()
            except ValueError:
                raise ValueError("Проверьте дату партии. Формат ДД.ММ.ГГГГ или ГГГГ-ММ-ДД.") from None
            if played_on > datetime.now(ZoneInfo("Europe/Moscow")).date():
                raise ValueError("Дата партии не может быть в будущем.")
        else:
            fields.append(token)

    if not fields or not re.fullmatch(r"[0-9]{1,10}", fields[0]):
        raise ValueError(SCORE_HELP)
    generations = int(fields[0])
    if not 1 <= generations <= 2_147_483_647:
        raise ValueError(SCORE_HELP)
    scores = parse_scores(fields[1:])
    if len(scores) < 2:
        raise ValueError("Укажите хотя бы двух игроков.\n" + SCORE_HELP)
    return generations, played_on, rated, scores


def build_poll_question(args: list[str] | None) -> str:
    if not args:
        return constants.DEFAULT_POLL_QUESTION
    custom = without_mentions(" ".join(args).strip())
    return custom if custom else constants.DEFAULT_POLL_QUESTION


async def score(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # TODO: resolve group id change (chat migration to supergroup) and  user id change

    chat_id = str(update.effective_chat.id)
    try:
        generations, played_on, rated, scores = parse_game(context.args)
    except ValueError as exc:
        await send_message(update, context, str(exc))
        return
    game_id = str(uuid.uuid4())
    db_pool = context.application.bot_data.get("db_pool")
    new_ratings = None
    if rated:
        ratings = db.with_pool(db_pool, db.get_ratings, chat_id, scores.keys())
        points = {name: result.points for name, result in scores.items()}
        new_ratings = MultiEloRS().calc_ratings(points, ratings)

    # Changelog entries for the ongoing season are stored with season_number = NULL
    # They get assigned a season_number when end_season is called
    db.with_pool(
        db_pool,
        db.save_game_results,
        chat_id,
        game_id,
        scores,
        new_ratings,
        season_number=None,
        generations=generations,
        played_on=played_on,
    )

    details = [f"Поколений: {generations}"]
    if played_on:
        details.append(played_on.strftime("%d.%m.%Y"))
    if new_ratings is None:
        details.append("Нерейтинговая партия")
        lines = [
            f"{name} {result.points:g} · {CORPORATIONS[result.corporation]}"
            for name, result in sorted(scores.items(), key=lambda item: -item[1].points)
        ]
    else:
        lines = []
        for name, rating in new_ratings.items():
            old = math.floor(ratings[name]) if name in ratings else None
            value = math.floor(rating)
            change = value - old if old is not None else "?"
            label = CORPORATIONS[scores[name].corporation]
            lines.append(f"{name} {old if old is not None else '?'} -> {value} ({change}) · {label}")
    await send_message(update, context, "\n".join([*lines, " · ".join(details)]))


async def rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    db_pool = context.application.bot_data.get("db_pool")
    ratings = db.with_pool(db_pool, db.get_chat_ratings, chat_id)
    ratings_list = [(rating, user_id) for (user_id, rating) in ratings.items()]

    if len(ratings_list) == 0:
        await send_message(update, context, "Нет актуальных рейтингов")
        return

    ratings_list.sort(reverse=True)

    await send_message(
        update,
        context,
        text="\n".join(
            (f"{user_id} {math.floor(rating)}" for (rating, user_id) in ratings_list)
        ),
    )


async def shuffle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    expected format:
    [mars]
    @nickname1
    @nickname2
    """
    reply = update.effective_message.reply_to_message
    use_mars = "mars" in (context.args or [])

    # If reply to a poll message, take users who accepted poll from DB
    if reply and getattr(reply, "poll", None):
        poll_id = reply.poll.id
        db_pool = context.application.bot_data.get("db_pool")
        selected = db.with_pool(db_pool, db.retrieve_accepted_voters, poll_id)
    else:
        # Fallback to manual args list
        selected = list(context.args or [])
        if "mars" in selected:
            selected.remove("mars")

    text = ""
    if use_mars:
        mars_map = random.choice(constants.MARS_MAPS)
        text += "Map: " + mars_map + "\n"

    random.shuffle(selected)
    text += "\n".join(selected)
    await send_message(update, context, text)


async def poll(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    question = build_poll_question(context.args)
    options = constants.POLL_OPTIONS

    message = await context.bot.send_poll(
        chat_id=chat_id,
        question=question,
        options=options,
        is_anonymous=False,
        allows_multiple_answers=False,
        reply_markup=await rating_keyboard(update, context),
    )

    db_pool = context.application.bot_data.get("db_pool")
    db.with_pool(
        db_pool,
        db.save_poll,
        message.poll.id,
        str(chat_id),
        message.message_id,
        question,
    )


async def on_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pa = update.poll_answer
    if not pa or not pa.user:
        return
    poll_id = pa.poll_id
    user = pa.user
    option_ids = set(pa.option_ids or [])

    nickname = player_name(user.username) if user.username else None
    is_accepted = constants.ACCEPT_OPTION_INDEX in option_ids

    db_pool = context.application.bot_data.get("db_pool")
    db.with_pool(
        db_pool, db.upsert_poll_answer, poll_id, str(user.id), nickname, is_accepted
    )


async def revert(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    db_pool = context.application.bot_data.get("db_pool")

    # Check if revert would cross season boundary
    latest_season = db.with_pool(db_pool, db.get_latest_season, chat_id)

    if latest_season:
        last_game_ts = db.with_pool(db_pool, db.get_last_game_created_at, chat_id)
        if last_game_ts is None or last_game_ts < latest_season["created_at"]:
            await send_message(update, context, "Нельзя откатить игру через границу сезона")
            return

    # Current season changelog entries have season_number = NULL
    previous = db.with_pool(db_pool, db.revert_last_game, chat_id, season_number=None)

    if previous is None:
        await send_message(update, context, "Нерейтинговая партия отменена. Рейтинг не изменился.")
        return
    if not previous:
        await send_message(update, context, "Нет игр для отката")
        return

    # Sort: numeric ratings descending first, then None (deleted) last
    ratings_items = list(previous.items())  # (user_id, rating|None)
    ratings_items.sort(
        key=lambda item: (item[1] is None, -item[1] if item[1] is not None else 0)
    )

    await send_message(
        update,
        context,
        text="\n".join(
            (
                (
                    f"{user_id} {math.floor(rating)}"
                    if rating is not None
                    else f"{user_id} удален"
                )
                for (user_id, rating) in ratings_items
            )
        ),
    )


async def is_user_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Check if user is admin (either in config by username or chat admin)."""
    user = update.effective_user
    user_id = user.id
    username = user.username.lower() if user.username else None
    
    # Check config admin_usernames
    config_admin_usernames = context.application.bot_data.get("admin_usernames", [])
    if username and username in config_admin_usernames:
        return True
    
    # Check if user is chat admin/owner
    chat_id = update.effective_chat.id
    try:
        chat_admins = await context.bot.get_chat_administrators(chat_id)
        admin_user_ids = [admin.user.id for admin in chat_admins]
        return user_id in admin_user_ids
    except Exception:
        # If we can't get admins (e.g., private chat), fall back to config only
        return False


async def end_season(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """End current season (admin only). Saves ratings and starts fresh."""
    if not await is_user_admin(update, context):
        await send_message(update, context, "Только админ может завершить сезон")
        return

    chat_id = str(update.effective_chat.id)
    db_pool = context.application.bot_data.get("db_pool")

    season_number, games_count, ratings = db.with_pool(db_pool, db.end_season, chat_id)

    if not ratings:
        await send_message(update, context, "Нет рейтингов для сохранения")
        return

    # Sort ratings descending
    ratings_list = [(rating, uid) for (uid, rating) in ratings.items()]
    ratings_list.sort(reverse=True)

    await send_message(
        update,
        context,
        text=f"🏆 Сезон #{season_number} завершён!\nИгр сыграно: {games_count}\n\nИтоговые результаты:\n"
        + "\n".join(
            f"{i+1}. {uid} — {math.floor(rating)}"
            for i, (rating, uid) in enumerate(ratings_list)
        ),
    )


async def season(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show results for a specific season by number. Usage: /season <number>"""
    chat_id = str(update.effective_chat.id)
    db_pool = context.application.bot_data.get("db_pool")

    if not context.args:
        # Show latest season info
        latest = db.with_pool(db_pool, db.get_latest_season, chat_id)
        if not latest:
            await send_message(update, context, "Нет завершённых сезонов")
            return
        season_number = latest["season_number"]
    else:
        try:
            season_number = int(context.args[0])
        except ValueError:
            await send_message(update, context, "Укажите номер сезона: /season <номер>")
            return

    result = db.with_pool(db_pool, db.get_season_results, chat_id, season_number)

    if result is None:
        await send_message(update, context, f"Сезон #{season_number} не найден")
        return

    games_count, ratings = result

    if not ratings:
        await send_message(update, context, f"Сезон #{season_number} пуст")
        return

    # Sort ratings descending
    ratings_list = [(rating, uid) for (uid, rating) in ratings.items()]
    ratings_list.sort(reverse=True)

    await send_message(
        update,
        context,
        text=f"🏆 Сезон #{season_number}\nИгр сыграно: {games_count}\n\n"
        + "\n".join(
            f"{i+1}. {uid} — {math.floor(rating)}"
            for i, (rating, uid) in enumerate(ratings_list)
        ),
    )


if __name__ == "__main__":
    config = load_config("config.ini")
    db_pool = pool.SimpleConnectionPool(
        minconn=2,
        maxconn=5,
        user=config.rating_db.user,
        password=config.rating_db.password,
        host=config.rating_db.host,
        port=config.rating_db.port,
        database=config.rating_db.database,
    )

    application = ApplicationBuilder().token(config.telegram.token).build()
    application.bot_data["db_pool"] = db_pool
    application.bot_data["admin_usernames"] = config.telegram.admin_usernames

    rating_handler = CommandHandler("rating", rating)
    score_handler = CommandHandler("score", score)
    shuffle_handler = CommandHandler("shuffle", shuffle)
    revert_handler = CommandHandler("revert", revert)
    poll_handler = CommandHandler("poll", poll)
    poll_answer_handler = PollAnswerHandler(on_poll_answer)
    end_season_handler = CommandHandler("end_season", end_season)
    season_handler = CommandHandler("season", season)

    application.add_handler(CommandHandler("start", start, filters=filters.ChatType.PRIVATE))
    application.add_handler(rating_handler)
    application.add_handler(score_handler)
    application.add_handler(shuffle_handler)
    application.add_handler(revert_handler)
    application.add_handler(poll_handler)
    application.add_handler(poll_answer_handler)
    application.add_handler(end_season_handler)
    application.add_handler(season_handler)

    application.run_polling()
