"""Middleware'lar:
- UserMiddleware: har bir foydalanuvchini bazaga yozib boradi.
- SubscriptionMiddleware: majburiy kanallarga obunani tekshiradi.
"""
import logging
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, TelegramObject

from config import ADMIN_IDS, SUB_CACHE_TTL, normalize_chat_id
from keyboards import subscription_kb

log = logging.getLogger(__name__)

SUB_OK_TTL = 300  # obuna muvaffaqiyatli bo'lsa, shuncha soniya qayta tekshirilmaydi

_channels_cache: dict = {"at": 0.0, "data": []}
_subscribed_until: dict[int, float] = {}

SUB_TEXT = (
    "❗ Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling, "
    "so'ng «✅ Tekshirish» tugmasini bosing."
)


def invalidate_channels_cache() -> None:
    _channels_cache["at"] = 0.0


def mark_subscribed(user_id: int) -> None:
    _subscribed_until[user_id] = time.monotonic() + SUB_OK_TTL


def is_marked_subscribed(user_id: int) -> bool:
    return _subscribed_until.get(user_id, 0.0) > time.monotonic()


async def cached_channels(db) -> list[dict]:
    if time.monotonic() - _channels_cache["at"] > SUB_CACHE_TTL:
        _channels_cache["data"] = await db.channels()
        _channels_cache["at"] = time.monotonic()
    return _channels_cache["data"]


async def unsubscribed(bot: Bot, channels: list[dict], user_id: int) -> list[dict]:
    """Foydalanuvchi obuna bo'lmagan kanallar ro'yxatini qaytaradi."""
    missing = []
    for ch in channels:
        try:
            member = await bot.get_chat_member(
                chat_id=normalize_chat_id(ch["chat_id"]), user_id=user_id
            )
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except TelegramAPIError as e:
            # Bot kanalda admin bo'lmasa xato chiqadi; foydalanuvchini bloklamaymiz
            log.error("Kanalni tekshirib bo'lmadi (%s): %s", ch["chat_id"], e)
    return missing


class UserMiddleware(BaseMiddleware):
    def __init__(self, db) -> None:
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is not None and not user.is_bot:
            await self.db.upsert_user(user.id, user.username, user.full_name)
        return await handler(event, data)


class SubscriptionMiddleware(BaseMiddleware):
    def __init__(self, db) -> None:
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        bot: Bot = data["bot"]

        # Adminlar va allaqachon tekshirilganlar uchun o'tkazib yuboramiz
        if user is None or user.id in ADMIN_IDS or is_marked_subscribed(user.id):
            return await handler(event, data)

        # "Tekshirish" tugmasini handler o'zi tekshiradi
        if isinstance(event, CallbackQuery) and event.data == "check_sub":
            return await handler(event, data)

        channels = await cached_channels(self.db)
        if not channels:
            return await handler(event, data)

        missing = await unsubscribed(bot, channels, user.id)
        if not missing:
            mark_subscribed(user.id)
            return await handler(event, data)

        await bot.send_message(user.id, SUB_TEXT, reply_markup=subscription_kb(missing))
        if isinstance(event, CallbackQuery):
            await event.answer()
        return None
