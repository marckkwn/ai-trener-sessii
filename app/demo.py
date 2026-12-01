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
from .db import SessionLocal, Subject

log = logging.getLogger("demo")

DEMO_TG_ID = -1
DEMO_NAME = "Преподаватель (тестовый доступ)"
DEMO_SUBJECT = "Основы искусственного интеллекта (демо)"
DEMO_FILE = BASE_DIR / "demo" / "lecture_ai_basics.txt"
DEMO_DAYS = 10     # на сколько дней вперёд ставится демо-экзамен
DEMO_MIN_DAYS = 3  # если осталось меньше — дата переносится
_lock = asyncio.Lock()


async def ensure_demo_user() -> int:
    """Возвращает id тестового пользователя; при необходимости создаёт демо-предмет."""
    user = svc.get_or_create_user(DEMO_TG_ID, DEMO_NAME)
    async with _lock:
        if not svc.list_subjects(user.id) and DEMO_FILE.exists():
            subj = svc.create_subject(user.id, DEMO_SUBJECT, date.today() + timedelta(days=DEMO_DAYS))
            try:
                await svc.add_material(user.id, subj.id, DEMO_FILE.name, DEMO_FILE.read_bytes())
                svc.build_plan(user.id, subj.id)
                log.info("Демо-предмет создан для тестового аккаунта")
            except svc.UserError as e:
                # ИИ временно недоступен: предмет остаётся, материал можно загрузить вручную
                log.warning("Не удалось загрузить демо-лекцию: %s", e)
        refresh_demo_exam(user.id)
    return user.id


def refresh_demo_exam(user_id: int) -> bool:
    """Не даёт демо-экзамену пройти: если осталось меньше DEMO_MIN_DAYS дней, переносит дату
    и пересоставляет план. Темы, тесты и другие предметы не меняются."""
    subj = next((x for x in svc.list_subjects(user_id) if x.title == DEMO_SUBJECT), None)
    if not subj or (subj.exam_date - date.today()).days >= DEMO_MIN_DAYS:
        return False
    with SessionLocal() as s:
        s.get(Subject, subj.id).exam_date = date.today() + timedelta(days=DEMO_DAYS)
        s.commit()
    try:
        svc.build_plan(user_id, subj.id)
    except svc.UserError as e:
        # Нет тем или все темы уже выучены: дата перенесена, план строить не из чего
        log.warning("Дата демо-экзамена перенесена, но план не пересоставлен: %s", e)
    else:
        log.info("Дата демо-экзамена перенесена, план пересоставлен")
    return True


async def demo_loop() -> None:
    """Готовит демо-предмет при запуске, затем раз в час проверяет дату экзамена
    (вход преподавателя хранится 30 дней, поэтому проверки только при входе мало)."""
    try:
        await ensure_demo_user()
    except Exception:
        log.exception("demo setup error")
    while True:
        await asyncio.sleep(3600)
        try:
            async with _lock:
                refresh_demo_exam(svc.get_or_create_user(DEMO_TG_ID, DEMO_NAME).id)
        except Exception:
            log.exception("demo loop error")
