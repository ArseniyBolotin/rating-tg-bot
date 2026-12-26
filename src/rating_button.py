"""Telegram launch buttons for the rating Mini App."""
import hmac
import logging
import re
from time import monotonic
from urllib.parse import urlsplit

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, WebAppInfo
from telegram.constants import ChatType
from telegram.error import TelegramError


LABEL = "📈 Открыть рейтинг"


def group_key(token: str, chat_id: int) -> str:
    """Opaque routing key shared with the Mini App. Membership is checked separately."""
    data = f"mars-rating:v1:{chat_id}".encode()
    return "rating_" + hmac.digest(token.encode(), data, "sha256")[:16].hex()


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


async def rating_keyboard(update, context, *, start_arg=None) -> InlineKeyboardMarkup | None:
    chat_type = getattr(update.effective_chat, "type", None)
    if not chat_type:
        return None

    bot = context.bot
    if chat_type in (ChatType.GROUP, ChatType.SUPERGROUP):
        # Only the bot profile is cached. Never reuse one group's link for another.
        target = group_key(bot.token, update.effective_chat.id)
    elif chat_type == ChatType.PRIVATE:
        # /start can relay a group button when the Main Mini App is disabled.
        target = start_arg if re.fullmatch(r"rating_[0-9a-f]{32}", start_arg or "") else "rating"
        menu = await _cached(context, "rating_menu", bot.get_chat_menu_button)
        if isinstance(menu, MenuButtonWebApp):
            app = menu.web_app
            if target != "rating":
                url = urlsplit(app.url)
                query = (url.query + "&" if url.query else "") + "mars_group=" + target
                app = WebAppInfo(url._replace(query=query).geturl())
            return InlineKeyboardMarkup.from_button(
                InlineKeyboardButton(LABEL, web_app=app)
            )
    else:
        return None

    # Telegram only accepts inline web_app buttons in private chats. Recheck
    # getMe so enabling Main Mini App in BotFather takes effect without a restart.
    me = await _cached(context, "rating_profile", bot.get_me) or bot.bot
    if me.has_main_web_app:
        launch = f"startapp={target}"
    elif chat_type != ChatType.PRIVATE:
        launch = f"start={target}"
    else:
        # A link back to /start in a private chat would create a loop.
        return None
    return InlineKeyboardMarkup.from_button(
        InlineKeyboardButton(LABEL, url=f"https://t.me/{me.username}?{launch}")
    )
