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
        return serial_kb(code, numbers, page, saved)
    return movie_kb(code, saved)


async def deliver(bot: Bot, db, chat_id: int, user_id: int, code: str) -> bool:
    """Kod bo'yicha kontentni foydalanuvchiga yuboradi."""
    c = await db.get_content(code)
    if not c:
        return False
    saved = await db.is_saved(user_id, code)
    info = format_info(c)

    if c["kind"] == "movie":
        if c["poster_file_id"]:
            await bot.send_photo(chat_id, c["poster_file_id"], caption=info)
        else:
            await bot.send_message(chat_id, info)
        ok = await send_stored(
            bot, chat_id, c["storage_msg_id"], c["file_id"],
            caption=c["title"], reply_markup=movie_kb(code, saved),
        )
        if ok:
            await db.inc_views(code)
        else:
            await bot.send_message(chat_id, "⚠️ Video hozircha mavjud emas.")
        return True

    # Serial: ma'lumot + qismlar tugmalari
    numbers = await db.episode_numbers(code)
    kb = serial_kb(code, numbers, 1, saved)
    if c["poster_file_id"]:
        await bot.send_photo(chat_id, c["poster_file_id"], caption=info, reply_markup=kb)
    else:
        await bot.send_message(chat_id, info, reply_markup=kb)
    if not numbers:
        await bot.send_message(chat_id, "ℹ️ Bu serialga hali qismlar qo'shilmagan.")
    return True


# ---------- buyruqlar va matnli tugmalar ----------
@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "👋 Assalomu alaykum!\n\n"
        "🔢 Kino yoki serial <b>kodini</b> yuboring (masalan: <code>105</code>)\n"
        "🔎 Yoki <b>nomining bir qismini</b> yozing.",
        reply_markup=main_menu(),
    )


@router.message(F.text == "🔥 Top kinolar")
async def top_movies(message: Message, db) -> None:
    rows = await db.top_movies()
    if not rows:
        await message.answer("Hozircha kinolar yo'q.")
        return
    await message.answer("🔥 <b>Eng ko'p ko'rilgan kinolar:</b>", reply_markup=results_kb(rows))


@router.message(F.text == "🎲 Tasodifiy kino")
async def random_movie(message: Message, db, bot: Bot) -> None:
    row = await db.random_movie()
    if not row:
        await message.answer("Hozircha kinolar yo'q.")
        return
    await deliver(bot, db, message.chat.id, message.from_user.id, row["code"])


@router.message(F.text == "💾 Saqlanganlar")
async def saved_list(message: Message, db) -> None:
    rows = await db.saved_list(message.from_user.id)
    if not rows:
        await message.answer("Hozircha saqlanganlaringiz yo'q.")
        return
    await message.answer("💾 <b>Saqlanganlaringiz:</b>", reply_markup=results_kb(rows))


@router.message(is_code)
async def by_code(message: Message, db, bot: Bot) -> None:
    code = message.text.strip()
    await db.log_search(code)
    if not await deliver(bot, db, message.chat.id, message.from_user.id, code):
        await message.answer("❌ Bunday kod topilmadi. Kodni tekshirib qayta yuboring yoki nom bilan qidiring.")


@router.message(is_plain_text)
async def by_name(message: Message, db) -> None:
    query = message.text.strip()[:100]
    if len(query) < 2:
        await message.answer("🔎 Kamida 2 ta harf yozing.")
        return
    await db.log_search(query.lower())
    rows = await db.search_title(query)
    if not rows:
        await message.answer("😔 Hech narsa topilmadi.")
        return
    await message.answer(f"🔎 Topildi: {len(rows)} ta", reply_markup=results_kb(rows))


# ---------- callback'lar ----------
@router.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery) -> None:
    await cb.answer()


@router.callback_query(F.data == "check_sub")
async def check_sub(cb: CallbackQuery, db, bot: Bot) -> None:
    missing = await unsubscribed(bot, await db.channels(), cb.from_user.id)
    if missing:
        await cb.answer("❌ Hali hamma kanallarga obuna bo'lmagansiz", show_alert=True)
        return
    mark_subscribed(cb.from_user.id)
    await cb.answer("✅ Tasdiqlandi")
    if cb.message:
        try:
            await cb.message.delete()
        except TelegramAPIError:
            pass
    await bot.send_message(
        cb.from_user.id, "✅ Rahmat! Endi kino yoki serial kodini yuboring.", reply_markup=main_menu()
    )


@router.callback_query(F.data.startswith("c:"))
async def cb_open(cb: CallbackQuery, db, bot: Bot) -> None:
    code = cb.data.split(":", 1)[1]
    await cb.answer()
    if not await deliver(bot, db, cb.from_user.id, cb.from_user.id, code):
        await bot.send_message(cb.from_user.id, "❌ Kontent topilmadi.")


@router.callback_query(F.data.startswith("pg:"))
async def cb_page(cb: CallbackQuery, db) -> None:
    _, code, page = cb.data.split(":")
    markup = await build_kb(db, code, cb.from_user.id, int(page))
    await cb.answer()
    if cb.message:
        try:
            await cb.message.edit_reply_markup(reply_markup=markup)
        except TelegramAPIError:
            pass


@router.callback_query(F.data.startswith("ep:"))
async def cb_episode(cb: CallbackQuery, db, bot: Bot) -> None:
    _, code, num = cb.data.split(":")
    episode = await db.get_episode(code, int(num))
    content = await db.get_content(code)
    if not episode or not content:
        await cb.answer("Qism topilmadi", show_alert=True)
        return
    await cb.answer("▶️ Yuborilmoqda...")
    caption = f"{content['title']} — {num}-qism"
    ok = await send_stored(bot, cb.from_user.id, episode["storage_msg_id"], episode["file_id"], caption=caption)
    if ok:
        await db.inc_views(code)


@router.callback_query(F.data.startswith("sv:"))
async def cb_save(cb: CallbackQuery, db) -> None:
    _, code, page = cb.data.split(":")
    now_saved = await db.toggle_saved(cb.from_user.id, code)
    await cb.answer("💾 Saqlandi" if now_saved else "🗑 Olib tashlandi")
    if cb.message:
        markup = await build_kb(db, code, cb.from_user.id, int(page))
        try:
            await cb.message.edit_reply_markup(reply_markup=markup)
        except TelegramAPIError:
            pass
