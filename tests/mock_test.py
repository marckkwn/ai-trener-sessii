"""Проверка тестового режима AI_PROVIDER=mock и выбора провайдера (без ключей и интернета).

Запуск:  .venv\\Scripts\\python tests\\mock_test.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'm.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai, services as svc  # noqa: E402
from app.db import init_db  # noqa: E402

assert ai.AI_PROVIDER == "mock", ai.AI_PROVIDER


async def main():
    init_db()
    u = svc.get_or_create_user(42, "Студент")
    s = svc.create_subject(u.id, "Экономика", date.today() + timedelta(days=5))
    lecture = "\n\n".join(
        f"Раздел {i}. Инфляция означает устойчивый рост общего уровня цен. Центральный банк повышает "
        f"базовую ставку, чтобы сдерживать инфляцию. Безработица бывает фрикционной, структурной и "
        f"циклической. " * 6 for i in range(5))
    topics = await svc.add_material(u.id, s.id, "economics.txt", lecture.encode())
    assert topics and all(t.title for t in topics)
    svc.build_plan(u.id, s.id)
    quiz = await svc.create_quiz(u.id, s.id, "daily")
    assert quiz.questions
    for q in quiz.questions:
        assert len(q.options) == 4 and 0 <= q.correct < 4 and "_____" in q.text, q.text
        svc.answer_question(u.id, q.id, q.correct)
    res = svc.finish_quiz(u.id, quiz.id)
    assert res["correct"] == res["total"]
    try:
        await ai.transcribe_image(b"x", "image/png")
        raise AssertionError("фото в mock должно давать понятную ошибку")
    except ai.AIError:
        pass
    print("Пример вопроса:", quiz.questions[0].text[:120], quiz.questions[0].options)
    print("MOCK-РЕЖИМ РАБОТАЕТ")


asyncio.run(main())
