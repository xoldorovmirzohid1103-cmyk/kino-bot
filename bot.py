"""Kirish nuqtasi.

- aiohttp health-check server PORT'da ishlaydi (Render Web Service talabi).
- aiogram bot long-polling rejimida ishlaydi.
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web

from config import BOT_TOKEN, PORT
from database import Database
from handlers import admin, user
from middlewares import SubscriptionMiddleware, UserMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("bot")


async def health(_request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def start_health_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("Health server ishga tushdi: port %s", PORT)
    return runner


async def main() -> None:
    db = Database()
    await db.connect()

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()

    # Middleware'lar: avval foydalanuvchini yozish, keyin obunani tekshirish
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(UserMiddleware(db))
        observer.outer_middleware(SubscriptionMiddleware(db))

    # Admin router birinchi bo'lishi shart (admin holatlari matnli qidiruvdan oldin ushlansin)
    dp.include_router(admin.router)
    dp.include_router(user.router)

    runner = await start_health_server()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        log.info("Bot ishga tushdi (polling).")
        await dp.start_polling(bot, db=db)
    finally:
        await runner.cleanup()
        await bot.session.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
