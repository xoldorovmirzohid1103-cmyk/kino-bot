"""Loyiha sozlamalari. Hammasi muhit o'zgaruvchilaridan (Environment Variables) o'qiladi."""
import os


def _parse_ids(raw: str) -> set[int]:
    """'123, 456' -> {123, 456}"""
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            ids.add(int(part))
    return ids


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = _parse_ids(os.getenv("ADMIN_IDS", ""))
STORAGE_CHANNEL_ID = int(os.getenv("STORAGE_CHANNEL_ID", "0") or 0)
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()   # bo'sh bo'lsa SQLite ishlaydi
SQLITE_PATH = os.getenv("SQLITE_PATH", "bot.db")
PORT = int(os.getenv("PORT", "10000"))

PAGE_SIZE = 10          # serial qismlari sahifasidagi tugmalar soni
SUB_CACHE_TTL = 120     # majburiy kanallar ro'yxati keshi (soniya)

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN muhit o'zgaruvchisi o'rnatilmagan!")


def normalize_chat_id(value: str):
    """Kanal ID'sini Telegram API uchun to'g'ri ko'rinishga keltiradi.
    '-1001234' -> -1001234 (int), '@kanal' -> '@kanal' (str)."""
    value = str(value).strip()
    return int(value) if value.lstrip("-").isdigit() else value
