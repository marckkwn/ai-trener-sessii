"""Запуск ИИ-тренера: веб-сервер и Telegram-бот в одном процессе.

    .venv\\Scripts\\python main.py
"""
import asyncio
import logging

import uvicorn

from app.api import app
from app.ai import provider_name
from app.config import AI_PROVIDER, PASSWORD_LOGIN, PORT, TELEGRAM_BOT_TOKEN, WEB_APP_URL
from app.db import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")


async def run() -> None:
    init_db()
    log.info("ИИ: %s", provider_name())
    if AI_PROVIDER == "mock":
        log.warning("Тестовый режим без ИИ: темы и вопросы шаблонные. "
                    "Для настоящего ИИ впишите ANTHROPIC_API_KEY или GEMINI_API_KEY в .env.")

    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=PORT, log_level="info"))
    tasks = [asyncio.create_task(server.serve())]

    if PASSWORD_LOGIN:
        # Готовим демо-предмет заранее, чтобы первый вход преподавателя был быстрым,
        # и следим, чтобы дата демо-экзамена не прошла
        from app.demo import demo_loop
        tasks.append(asyncio.create_task(demo_loop()))

    if TELEGRAM_BOT_TOKEN:
        from app.bot import create_bot, reminder_loop, setup_commands
        bot, dp = create_bot(TELEGRAM_BOT_TOKEN)
        await setup_commands(bot)
        tasks.append(asyncio.create_task(dp.start_polling(bot, handle_signals=False)))
        tasks.append(asyncio.create_task(reminder_loop(bot)))
        log.info("Telegram-бот запущен.")
    else:
        log.warning("TELEGRAM_BOT_TOKEN не задан: работает только веб-приложение.")

    log.info("Веб-приложение: %s", WEB_APP_URL)
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for task in tasks:
        task.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
