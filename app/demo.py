"""Тестовый аккаунт для преподавателя: вход по логину и паролю и готовый демо-предмет.

Аккаунт не связан с Telegram (tg_id = -1, такого id у настоящих пользователей не бывает).
При первом входе ему создаётся предмет с демо-лекцией: ИИ выделяет темы и составляет план,
так что основной сценарий можно сразу пройти до результата. Если базу на сервере сбросили
(бесплатный Render без внешней базы), предмет создаётся заново при следующем входе.
"""
import asyncio
import logging
from datetime import date, timedelta

from . import services as svc
from .config import BASE_DIR

log = logging.getLogger("demo")

DEMO_TG_ID = -1
DEMO_NAME = "Преподаватель (тестовый доступ)"
DEMO_SUBJECT = "Основы искусственного интеллекта (демо)"
DEMO_FILE = BASE_DIR / "demo" / "lecture_ai_basics.txt"
_lock = asyncio.Lock()


async def ensure_demo_user() -> int:
    """Возвращает id тестового пользователя; при необходимости создаёт демо-предмет."""
    user = svc.get_or_create_user(DEMO_TG_ID, DEMO_NAME)
    async with _lock:
        if not svc.list_subjects(user.id) and DEMO_FILE.exists():
            subj = svc.create_subject(user.id, DEMO_SUBJECT, date.today() + timedelta(days=10))
            try:
                await svc.add_material(user.id, subj.id, DEMO_FILE.name, DEMO_FILE.read_bytes())
                svc.build_plan(user.id, subj.id)
                log.info("Демо-предмет создан для тестового аккаунта")
            except svc.UserError as e:
                # ИИ временно недоступен: предмет остаётся, материал можно загрузить вручную
                log.warning("Не удалось загрузить демо-лекцию: %s", e)
    return user.id
