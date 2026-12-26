"""Telegram launch buttons for the rating Mini App."""
import logging
from time import monotonic

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp
from telegram.constants import ChatType
from telegram.error import TelegramError


LABEL = "📈 Открыть рейтинг"


async def _cached(context, key, get):
    """Keep button lookups off the hot path and retain the last good Telegram reply."""
    cache = context.application.bot_data
    expires, previous = cache.get(key, (0, None))
    now = monotonic()
    if now < expires:
        return previous
    try:
        value = await get(read_timeout=3, connect_timeout=3)
    except TelegramError:
        logging.warning("Could not refresh %s for the rating button", key)
        cache[key] = (now + 10, previous)
        return previous
    cache[key] = (now + 60, value)
    return value


async def rating_keyboard(update, context) -> InlineKeyboardMarkup | None:
    chat_type = getattr(update.effective_chat, "type", None)
    if not chat_type:
        return None

    bot = context.bot
    if chat_type == ChatType.PRIVATE:
        menu = await _cached(context, "rating_menu", bot.get_chat_menu_button)
        if isinstance(menu, MenuButtonWebApp):
            return InlineKeyboardMarkup.from_button(
                InlineKeyboardButton(LABEL, web_app=menu.web_app)
            )

    # Telegram only accepts inline web_app buttons in private chats. Recheck
    # getMe so enabling Main Mini App in BotFather takes effect without a restart.
    me = await _cached(context, "rating_profile", bot.get_me) or bot.bot
    if me.has_main_web_app:
        launch = "startapp=rating"
    elif chat_type != ChatType.PRIVATE:
        launch = "start=rating"
    else:
        # A link back to /start in a private chat would create a loop.
        return None
    return InlineKeyboardMarkup.from_button(
        InlineKeyboardButton(LABEL, url=f"https://t.me/{me.username}?{launch}")
    )
