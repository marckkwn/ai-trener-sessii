"""Викторины для Quizizz в режиме mock: выбор тем, включение/исключение вопросов,
импорт своих вопросов (текст и Excel), выгрузка Excel в формате Quizizz.

Запуск:  .venv\\Scripts\\python tests\\victorina_test.py
"""
import asyncio
import io
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'v.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook  # noqa: E402

from app import services as svc  # noqa: E402
from app.db import init_db  # noqa: E402

MY_QUESTIONS = """1. Что такое инфляция?
A) Рост общего уровня цен *
B) Снижение цен
C) Рост зарплат

2. Кто повышает базовую ставку?
A) Правительство
B) Национальный банк
Ответ: B
"""


async def main():
    init_db()
    u = svc.get_or_create_user(77, "Преподаватель")
    s = svc.create_subject(u.id, "Экономика", date.today() + timedelta(days=9))
    text = "\n\n".join(f"Раздел {i}. Инфляция означает устойчивый рост общего уровня цен. "
                       f"Национальный банк повышает базовую ставку. " * 8 for i in range(6))
    await svc.add_material(u.id, s.id, "econ.txt", text.encode())
    topics = svc.topics_of(s.id)
    assert len(topics) >= 2

    # /quiz: только две выбранные темы
    v = svc.create_victorina(u.id, "Экономика — тест", subject_id=s.id)
    picked = [topics[0].id, topics[1].id]
    n = await svc.generate_victorina(u.id, v.id, picked, 6)
    v = svc.get_victorina(u.id, v.id)
    assert n == 6 and len(v.questions) == 6
    allowed = {topics[0].title, topics[1].title}
    assert all(q.topic_title in allowed for q in v.questions), "вопросы не по выбранным темам"
    try:
        await svc.generate_victorina(u.id, v.id, [], 5)
        raise AssertionError("пустой выбор тем должен давать ошибку")
    except svc.UserError:
        pass

    # исключаем 2 вопроса
    svc.toggle_vquestion(u.id, v.questions[0].id)
    svc.toggle_vquestion(u.id, v.questions[1].id)

    # /import текстом
    added = await svc.import_questions(u.id, v.id, MY_QUESTIONS)
    assert added == 2, added
    v = svc.get_victorina(u.id, v.id)
    mine = [q for q in v.questions if q.source == "user"]
    assert mine[0].options[mine[0].correct] == "Рост общего уровня цен"
    assert mine[1].options[mine[1].correct] == "Национальный банк"

    # выгрузка: 6 - 2 + 2 = 6 вопросов, правильный ответ — номер варианта
    filename, data, count = svc.export_quizizz(u.id, v.id)
    assert filename.endswith(".xlsx") and count == 6, (filename, count)
    ws = load_workbook(io.BytesIO(data)).active
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == svc.QUIZIZZ_HEADERS
    assert len(rows) == 7
    last = rows[-1]
    assert last[0] == "Кто повышает базовую ставку?" and last[1] == "Multiple Choice" and last[7] == "2"

    # /import из Excel (тот же файл можно загрузить обратно)
    v2 = svc.create_victorina(u.id, "Из Excel")
    txt = await svc.text_from_upload("q.xlsx", data)
    assert "Кто повышает базовую ставку?" in txt
    # в mock-режиме таблица разбирается простым разборщиком только если в ней есть пометки;
    # здесь проверяем, что текст извлечён — разбор таблиц делает ИИ (claude/gemini)

    # всё исключено → понятная ошибка
    svc.set_all_vquestions(u.id, v.id, False)
    try:
        svc.export_quizizz(u.id, v.id)
        raise AssertionError("пустая викторина не должна выгружаться")
    except svc.UserError:
        pass

    # чужой пользователь
    other = svc.get_or_create_user(78, "Другой")
    try:
        svc.get_victorina(other.id, v.id)
        raise AssertionError("доступ к чужой викторине")
    except svc.UserError:
        pass

    # клавиатуры бота собираются
    from app.bot_quiz import questions_keyboard, topics_keyboard
    svc.set_all_vquestions(u.id, v.id, True)
    kb = questions_keyboard(svc.get_victorina(u.id, v.id), "ru")
    assert any(b.callback_data.startswith("vexp:") for row in kb.inline_keyboard for b in row)
    topics_keyboard(topics, set(picked), "kk")
    assert all(len(b.callback_data.encode()) <= 64 for row in kb.inline_keyboard for b in row)
    print("ВИКТОРИНЫ РАБОТАЮТ")


asyncio.run(main())
