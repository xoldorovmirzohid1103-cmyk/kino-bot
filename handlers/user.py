"""Foydalanuvchi uchun handler'lar: qidirish, kino/serial yuborish, saqlanganlar, top, tasodifiy."""
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

from config import STORAGE_CHANNEL_ID
from keyboards import main_menu, movie_kb, results_kb, serial_kb
from middlewares import mark_subscribed, unsubscribed

router = Router(name="user")
log = logging.getLogger(__name__)


# ---------- filtrlar ----------
def is_code(message: Message) -> bool:
    return bool(message.text) and message.text.strip().isdigit()


def is_plain_text(message: Message) -> bool:
    return bool(message.text) and not message.text.startswith("/")


# ---------- yordamchi funksiyalar ----------
def format_info(c: dict) -> str:
    kind = "📺 Serial" if c["kind"] == "serial" else "🎬 Kino"
    lines = [f"<b>{escape(c['title'])}</b>", f"{kind} | 🔢 Kod: <code>{escape(c['code'])}</code>"]
    if c.get("genre"):
        lines.append(f"🎭 Janr: {escape(c['genre'])}")
    if c.get("year"):
        lines.append(f"📅 Yil: {escape(c['year'])}")
    if c.get("language"):
        lines.append(f"🌐 Til: {escape(c['language'])}")
    if c.get("description"):
        # Telegram caption limiti (1024 belgi) uchun qisqartiramiz (HTML belgilar buzilmasligi uchun xom matnda)
        lines.append("")
        lines.append(escape(c["description"][:600]))
    return "\n".join(lines)


async def send_stored(bot: Bot, chat_id: int, storage_msg_id, file_id, caption=None, reply_markup=None) -> bool:
    """Videoni avval yopiq kanaldan nusxalaydi, bo'lmasa file_id orqali yuboradi."""
    if storage_msg_id:
        try:
            await bot.copy_message(
                chat_id=chat_id,
                from_chat_id=STORAGE_CHANNEL_ID,
                message_id=storage_msg_id,
                caption=caption,
                reply_markup=reply_markup,
            )
            return True
        except TelegramAPIError as e:
            log.warning("copy_message xatosi: %s", e)
    if file_id:
        try:
            await bot.send_video(chat_id, file_id, caption=caption, reply_markup=reply_markup)
            return True
        except TelegramAPIError as e:
            log.error("send_video xatosi: %s", e)
    return False


async def build_kb(db, code: str, user_id: int, page: int = 1):
    c = await db.get_content(code)
    saved = await db.is_saved(user_id, code)
    if c and c["kind"] == "serial":
        numbers = await db.episode_numbers(code)
        return seri
