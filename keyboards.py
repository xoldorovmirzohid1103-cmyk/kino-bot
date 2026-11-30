"""Barcha klaviatura (tugma) yasovchi funksiyalar."""
import math

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from config import PAGE_SIZE


# ---------- foydalanuvchi ----------
def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔥 Top kinolar"), KeyboardButton(text="🎲 Tasodifiy kino")],
            [KeyboardButton(text="💾 Saqlanganlar")],
        ],
        resize_keyboard=True,
    )


def subscription_kb(channels: list[dict]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"📢 {ch['title'] or 'Kanal'}", url=ch["invite_link"])]
        for ch in channels
    ]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _save_text(saved: bool) -> str:
    return "🗑 Saqlanganlardan olib tashlash" if saved else "💾 Saqlash"


def movie_kb(code: str, saved: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=_save_text(saved), callback_data=f"sv:{code}:1")]]
    )


def serial_kb(code: str, numbers: list[int], page: int, saved: bool) -> InlineKeyboardMarkup:
    pages = max(1, math.ceil(len(numbers) / PAGE_SIZE))
    page = min(max(page, 1), pages)
    chunk = numbers[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]

    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for n in chunk:
        row.append(InlineKeyboardButton(text=f"{n}-qism", callback_data=f"ep:{code}:{n}"))
        if len(row) == 5:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    if pages > 1:
        nav = []
        if page > 1:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"pg:{code}:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page}/{pages}", callback_data="noop"))
        if page < pages:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=f"pg:{code}:{page + 1}"))
        rows.append(nav)

    rows.append([InlineKeyboardButton(text=_save_text(saved), callback_data=f"sv:{code}:{page}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def results_kb(items: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for it in items:
        icon = "📺" if it.get("kind") == "serial" else "🎬"
        year = f" ({it['year']})" if it.get("year") else ""
        rows.append([
            InlineKeyboardButton(text=f"{icon} {it['title']}{year}"[:60], callback_data=f"c:{it['code']}")
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- admin ----------
def admin_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎬 Kino qo'shish", callback_data="adm:movie")],
        [InlineKeyboardButton(text="📺 Serial qo'shish", callback_data="adm:serial")],
        [InlineKeyboardButton(text="📢 Majburiy kanallar", callback_data="adm:channels")],
        [InlineKeyboardButton(text="➕ Kanal qo'shish", callback_data="adm:addch")],
        [InlineKeyboardButton(text="📊 Statistika", callback_data="adm:stats")],
        [InlineKeyboardButton(text="📣 Broadcast", callback_data="adm:broadcast")],
    ])


def channels_kb(channels: list[dict]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"🗑 {ch['title'] or ch['chat_id']}", callback_data=f"delch:{ch['chat_id']}")]
        for ch in channels
    ]
    rows.append([InlineKeyboardButton(text="➕ Kanal qo'shish", callback_data="adm:addch")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
