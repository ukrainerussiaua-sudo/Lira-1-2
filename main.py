import asyncio
import logging
import os
import sys
from aiogram import Bot, Dispatcher
from config import LIRA_BOT_TOKEN, BOT_NAME, ATTEMPTS_RESTORE_HOURS, FREE_ATTEMPTS
from database.db import init_db, get_all_user_ids, get_user, restore_attempts, is_premium
from handlers import start, search, cabinet, premium, support
from middlewares.antiflood import AntiFloodMiddleware
from middlewares.subscription import SubscriptionMiddleware
from storage import SQLiteStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

LOCK_FILE = "/tmp/lira_bot.lock"


def acquire_lock():
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE) as f:
                pid = int(f.read().strip())
            if pid == os.getpid() or pid == 1:
                raise ProcessLookupError
            os.kill(pid, 0)
            cmdline_path = f"/proc/{pid}/cmdline"
            if os.path.exists(cmdline_path):
                with open(cmdline_path, "rb") as f:
                    cmdline = f.read().decode(errors="replace")
                if "python" not in cmdline.lower():
                    raise ProcessLookupError
            logging.error(f"Bot is already running (PID {pid}). Exiting.")
            sys.exit(1)
        except (ProcessLookupError, ValueError, OSError):
            pass
    with open(LOCK_FILE, "w") as f:
        f.write(str(os.getpid()))


def release_lock():
    try:
        os.remove(LOCK_FILE)
    except FileNotFoundError:
        pass


async def keepalive(bot):
    """Ping bot every 5 minutes to prevent hosting sleep."""
    while True:
        try:
            await asyncio.sleep(300)
            await bot.get_me()
        except Exception:
            pass


async def attempts_restore_task():
    """
    Фоновая задача: каждые 30 минут проходит по всем юзерам
    и восстанавливает попытки тем, у кого прошло ATTEMPTS_RESTORE_HOURS часов.
    Это делает систему стабильной независимо от активности пользователя.
    """
    while True:
        try:
            await asyncio.sleep(1800)  # каждые 30 минут
            user_ids = await get_all_user_ids()
            restored = 0
            for uid in user_ids:
                try:
                    user = await get_user(uid)
                    if user and not is_premium(user):
                        old_att = user.get("attempts", 0)
                        await restore_attempts(uid)
                        user2 = await get_user(uid)
                        if user2 and user2.get("attempts", 0) > old_att:
                            restored += 1
                except Exception:
                    pass
            if restored:
                logging.info(f"[AutoRestore] Восстановлены попытки у {restored} пользователей")
        except Exception as e:
            logging.error(f"[AutoRestore] Ошибка: {e}")


async def main():
    acquire_lock()
    try:
        await init_db()
        logging.info("Database initialized")
        bot = Bot(token=LIRA_BOT_TOKEN)

        storage = SQLiteStorage()
        dp = Dispatcher(storage=storage)

        dp.message.middleware(AntiFloodMiddleware())
        dp.message.middleware(SubscriptionMiddleware())
        dp.callback_query.middleware(AntiFloodMiddleware())

        dp.include_router(start.router)
        dp.include_router(search.router)
        dp.include_router(cabinet.router)
        dp.include_router(premium.router)
        dp.include_router(support.router)

        await bot.delete_webhook(drop_pending_updates=True)
        logging.info(f"✅ {BOT_NAME} Search Bot started!")

        await asyncio.gather(
            keepalive(bot),
            attempts_restore_task(),
            dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
        )
    finally:
        release_lock()

if __name__ == "__main__":
    asyncio.run(main())
