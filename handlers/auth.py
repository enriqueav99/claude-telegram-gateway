from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from telegram import Update
    from telegram.ext import ContextTypes

log = logging.getLogger(__name__)


def require_auth(func: Callable[..., Coroutine[Any, Any, None]]):
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        config = context.bot_data["config"]
        user = update.effective_user
        if user is None or (config.allowed_users and user.id not in config.allowed_users):
            log.warning("Acceso denegado a user_id=%s", user.id if user else None)
            if update.callback_query:
                await update.callback_query.answer("⛔ Sin acceso.", show_alert=True)
            elif update.effective_message:
                await update.effective_message.reply_text("⛔ Sin acceso.")
            return
        return await func(update, context, *args, **kwargs)

    return wrapper
