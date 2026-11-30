"""Admin panel: kino/serial qo'shish, qism biriktirish, kanallar, statistika, broadcast."""
import asyncio
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import ADMIN_IDS, STORAGE_CHANNEL_ID, normalize_chat_id
from keyboards import admin_menu_kb, channels_kb
from middlewares import invalidate_channels_cache

router = Router(name="admin")
# Faqat adminlar uchun: barcha xabar va callback'lar shu filtrdan o'tadi
router.message.filter(F.from_user.id.in_(list(ADMIN_IDS)))
router.callback_query.filter(F.from_user.id.in_(list(ADMIN_IDS)))

log = logging.getLogger(__name__)


class AddContent(StatesGroup):
    title = State()
    meta = State()
    description = State()
    code = State()
    poster = State()
    video = State()


class AddEpisode(StatesGroup):
    video = State()


class AddChannel(StatesGroup):
    data = State()


class Broadcast(StatesGroup):
    message = State()


def is_plain_text(message: Message) -> bool:
    return bool(message.text) and not message.text.startswith("/")


async def _store(message: Message):
    """Videoni yopiq saqlash kanaliga nusxalaydi. Muvaffaqiyatsiz bo'lsa None."""
    try:
        sent = await message.copy_to(chat_id=STORAGE_CHANNEL_ID)
        return sent.message_id
    except TelegramAPIError as e:
        log.error("Storage kanalga yozib bo'lmadi: %s", e)
        await message.answer(
            "❌ Videoni saqlash kanaliga yozib bo'lmadi. "
            "Bot storage kanalda admin ekanini va STORAGE_CHANNEL_ID to'g'riligini tekshiring."
        )
        return None


async def start_add(message: Message, state: FSMContext, kind: str) -> None:
    await state.clear()
    await state.update_data(kind=kind)
    await state.set_state(AddContent.title)
    label = "kino" if kind == "movie" else "serial"
    await message.answer(f"🎬 Yangi {label}. Nomini yozing:\n\n(Bekor qilish: /cancel)")


# ---------- umumiy ----------
@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("❌ Bekor qilindi.", reply_markup=admin_menu_kb())


@router.message(Command("admin"))
async def admin_panel(message: Message) -> None:
    await message.answer("🛠 <b>Admin panel</b>", reply_markup=admin_menu_kb())


# ---------- kino / serial qo'shish ----------
@router.message(Command("add_movie"))
async def cmd_add_movie(message: Message, state: FSMContext) -> None:
    await start_add(message, state, "movie")


@router.message(Command("add_serial"))
async def cmd_add_serial(message: Message, state: FSMContext) -> None:
    await start_add(message, state, "serial")


@router.callback_query(F.data == "adm:movie")
async def cb_add_movie(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    if cb.message:
        await start_add(cb.message, state, "movie")


@router.callback_query(F.data == "adm:serial")
async def cb_add_serial(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    if cb.message:
        await start_add(cb.message, state, "serial")


@router.message(AddContent.title, is_plain_text)
async def add_title(message: Message, state: FSMContext) -> None:
    await state.update_data(title=message.text.strip()[:200])
    await state.set_state(AddContent.meta)
    await message.answer(
        "🎭 Janr, yil va tilni vergul bilan yozing.\n"
        "Masalan: <code>Drama, 2020, O'zbek</code>"
    )


@router.message(AddContent.meta, is_plain_text)
async def add_meta(message: Message, state: FSMContext) -> None:
    parts = [p.strip() for p in message.text.split(",")]
    parts += [""] * (3 - len(parts))
    await state.update_data(genre=parts[0][:100], year=parts[1][:10], language=parts[2][:50])
    await state.set_state(AddContent.description)
    await message.answer("📝 Qisqa tavsif yozing (yoki /skip):")


async def _ask_code(message: Message, state: FSMContext) -> None:
    await state.set_state(AddContent.code)
    await message.answer("🔢 Kodini kiriting (faqat raqam, masalan: 105):")


@router.message(AddContent.description, Command("skip"))
async def skip_description(message: Message, state: FSMContext) -> None:
    await state.update_data(description="")
    await _ask_code(message, state)


@router.message(AddContent.description, is_plain_text)
async def add_description(message: Message, state: FSMContext) -> None:
    await state.update_data(description=message.text.strip()[:1000])
    await _ask_code(message, state)


@router.message(AddContent.code, is_plain_text)
async def add_code(message: Message, state: FSMContext, db) -> None:
    code = message.text.strip()
    if not code.isdigit():
        await message.answer("❌ Kod faqat raqamlardan iborat bo'lishi kerak. Qayta kiriting:")
        return
    if await db.get_content(code):
        await message.answer("❌ Bu kod band. Boshqa kod kiriting:")
        return
    await state.update_data(code=code)
    await state.set_state(AddContent.poster)
    await message.answer("📷 Poster rasmini yuboring yoki /skip")


async def _finish_content(message: Message, state: FSMContext, db, poster_file_id) -> None:
    d = await state.get_data()
    await db.add_content(
        code=d["code"],
        kind=d["kind"],
        title=d["title"],
        genre=d.get("genre", ""),
        year=d.get("year", ""),
        language=d.get("language", ""),
        description=d.get("description", ""),
        poster_file_id=poster_file_id,
    )
    if d["kind"] == "movie":
        await state.set_state(AddContent.video)
        await message.answer("🎥 Endi kino videosini yuboring:")
    else:
        await state.set_state(AddEpisode.video)
        await state.update_data(code=d["code"])
        await message.answer(
            f"✅ Serial yaratildi (kod: <code>{escape(d['code'])}</code>).\n"
            "Endi 1-qism videolarini ketma-ket yuboring. Tugatish: /done"
        )


@router.message(AddContent.poster, F.photo)
async def add_poster(message: Message, state: FSMContext, db) -> None:
    await _finish_content(message, state, db, message.photo[-1].file_id)


@router.message(AddContent.poster, Command("skip"))
async def skip_poster(message: Message, state: FSMContext, db) -> None:
    await _finish_content(message, state, db, None)


@router.message(AddContent.video, F.video)
async def add_movie_video(message: Message, state: FSMContext, db) -> None:
    d = await state.get_data()
    storage_id = await _store(message)
    if storage_id is None:
        return
    await db.set_movie_video(d["code"], storage_id, message.video.file_id)
    await state.clear()
    await message.answer(
        f"✅ Kino saqlandi! Kod: <code>{escape(d['code'])}</code>", reply_markup=admin_menu_kb()
    )


@router.message(AddContent.video)
async def add_movie_video_fallback(message: Message) -> None:
    await message.answer("🎥 Iltimos, kino videosini yuboring.")


# ---------- serial qismlari ----------
@router.message(Command("addep"))
async def cmd_addep(message: Message, command: CommandObject, state: FSMContext, db) -> None:
    code = (command.args or "").strip()
    if not code:
        await message.answer("Foydalanish: <code>/addep KOD</code>")
        return
    content = await db.get_content(code)
    if not content or content["kind"] != "serial":
        await message.answer("❌ Bunday serial topilmadi.")
        return
    await state.clear()
    await state.update_data(code=code)
    await state.set_state(AddEpisode.video)
    n = await db.next_episode_number(code)
    await message.answer(
        f"📺 <b>{escape(content['title'])}</b> — {n}-qismdan boshlab videolarni yuboring.\n"
        "Tugatish: /done"
    )


@router.message(AddEpisode.video, Command("done"))
async def episodes_done(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("✅ Qism qo'shish tugadi.", reply_markup=admin_menu_kb())


@router.message(AddEpisode.video, F.video)
async def add_episode_video(message: Message, state: FSMContext, db) -> None:
    d = await state.get_data()
    code = d["code"]
    number = await db.next_episode_number(code)
    storage_id = await _store(message)
    if storage_id is None:
        return
    await db.add_episode(code, number, storage_id, message.video.file_id)
    await message.answer(f"✅ {number}-qism saqlandi. Keyingisini yuboring yoki /done")


@router.message(AddEpisode.video)
async def add_episode_fallback(message: Message) -> None:
    await message.answer("🎥 Video yuboring yoki tugatish uchun /done")


# ---------- majburiy obuna kanallari ----------
async def show_channels(message: Message, db) -> None:
    rows = await db.channels()
    text = "📢 <b>Majburiy obuna kanallari:</b>" if rows else "📢 Hozircha kanallar yo'q."
    await message.answer(text, reply_markup=channels_kb(rows))


@router.message(Command("channels"))
async def cmd_channels(message: Message, db) -> None:
    await show_channels(message, db)


@router.callback_query(F.data == "adm:channels")
async def cb_channels(cb: CallbackQuery, db) -> None:
    await cb.answer()
    if cb.message:
        await show_channels(cb.message, db)


@router.callback_query(F.data == "adm:addch")
async def cb_add_channel(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(AddChannel.data)
    if cb.message:
        await cb.message.answer(
            "Kanalni quyidagi formatda yuboring:\n"
            "<code>chat_id | Nomi | invite-link</code>\n\n"
            "Masalan:\n<code>@mykanal | Mening kanalim | https://t.me/mykanal</code>\n\n"
            "Maxfiy kanal uchun: <code>-1001234567890 | Kanal | https://t.me/+AbC123</code>\n\n"
            "Eslatma: bot kanalda admin bo'lishi shart. Bekor qilish: /cancel"
        )


@router.message(AddChannel.data, is_plain_text)
async def add_channel(message: Message, state: FSMContext, db, bot: Bot) -> None:
    parts = [p.strip() for p in message.text.split("|")]
    if len(parts) != 3 or not parts[2].startswith("https://"):
        await message.answer("❌ Format noto'g'ri. Qayta yuboring: <code>chat_id | Nomi | https://...</code>")
        return
    chat_id, title, link = parts
    try:
        await bot.get_chat(normalize_chat_id(chat_id))
    except TelegramAPIError:
        await message.answer("❌ Kanal topilmadi yoki bot u yerda admin emas. Tekshirib qayta yuboring.")
        return
    await db.add_channel(chat_id, title, link)
    invalidate_channels_cache()
    await state.clear()
    await message.answer("✅ Kanal qo'shildi.", reply_markup=admin_menu_kb())


@router.callback_query(F.data.startswith("delch:"))
async def cb_delete_channel(cb: CallbackQuery, db) -> None:
    chat_id = cb.data.split(":", 1)[1]
    await db.delete_channel(chat_id)
    invalidate_channels_cache()
    await cb.answer("🗑 O'chirildi")
    if cb.message:
        try:
            await cb.message.edit_reply_markup(reply_markup=channels_kb(await db.channels()))
        except TelegramAPIError:
            pass


# ---------- statistika ----------
async def build_stats(db) -> str:
    s = await db.stats()
    top = "\n".join(
        f"{i}. <code>{escape(str(r['query']))}</code> — {r['count']}"
        for i, r in enumerate(s["top_queries"], 1)
    ) or "—"
    return (
        "📊 <b>Statistika</b>\n\n"
        f"👥 Foydalanuvchilar: {s['users']}\n"
        f"🎬 Kinolar: {s['movies']}\n"
        f"📺 Seriallar: {s['serials']}\n"
        f"🎞 Qismlar: {s['episodes']}\n\n"
        f"🔍 <b>Eng ko'p qidirilganlar:</b>\n{top}"
    )


@router.message(Command("stats"))
async def cmd_stats(message: Message, db) -> None:
    await message.answer(await build_stats(db))


@router.callback_query(F.data == "adm:stats")
async def cb_stats(cb: CallbackQuery, db) -> None:
    await cb.answer()
    if cb.message:
        await cb.message.answer(await build_stats(db))


# ---------- broadcast ----------
@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, state: FSMContext) -> None:
    await state.set_state(Broadcast.message)
    await message.answer("📣 Yuboriladigan xabarni yuboring (matn, rasm, video...). Bekor: /cancel")


@router.callback_query(F.data == "adm:broadcast")
async def cb_broadcast(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await state.set_state(Broadcast.message)
    if cb.message:
        await cb.message.answer("📣 Yuboriladigan xabarni yuboring (matn, rasm, video...). Bekor: /cancel")


@router.message(Broadcast.message)
async def do_broadcast(message: Message, state: FSMContext, db) -> None:
    await state.clear()
    user_ids = await db.user_ids()
    await message.answer(f"📤 Yuborish boshlandi: {len(user_ids)} ta foydalanuvchi...")

    ok = fail = 0
    for uid in user_ids:
        try:
            await message.copy_to(chat_id=uid)
            ok += 1
        except TelegramRetryAfter as e:
            # Flood limit: kutib, bir marta qayta urinamiz
            await asyncio.sleep(e.retry_after + 1)
            try:
                await message.copy_to(chat_id=uid)
                ok += 1
            except TelegramAPIError:
                fail += 1
        except TelegramForbiddenError:
            # Foydalanuvchi botni bloklagan
            await db.mark_blocked(uid)
            fail += 1
        except TelegramAPIError:
            fail += 1
        await asyncio.sleep(0.05)  # ~20 xabar/soniya: Telegram limitidan past

    await message.answer(f"✅ Tugadi.\nYuborildi: {ok}\nXatolik / bloklagan: {fail}")
