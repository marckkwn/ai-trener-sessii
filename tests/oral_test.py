"""Проверка устного зачёта, выбора количества вопросов и «Пройти ещё» в режиме AI_PROVIDER=mock.

Запуск:  .venv\\Scripts\\python tests\\oral_test.py
"""
import asyncio
import os
import sqlite3
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

DB = Path(tempfile.mkdtemp(), "o.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB.as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Старая база без новых столбцов: init_db должен их добавить
con = sqlite3.connect(DB)
con.executescript("""
CREATE TABLE subjects (id INTEGER PRIMARY KEY, user_id INTEGER, title VARCHAR(200), exam_date DATE, created_at DATETIME);
CREATE TABLE questions (id INTEGER PRIMARY KEY, quiz_id INTEGER, position INTEGER, topic_id INTEGER, text TEXT,
  options JSON, correct INTEGER, explanation TEXT, source_chunk_id INTEGER, user_answer INTEGER);
INSERT INTO subjects VALUES (99, 1, 'Старый', '2030-01-01', '2026-01-01');
""")
con.close()

from app import services as svc  # noqa: E402
from app.db import init_db  # noqa: E402

LECTURE = "\n\n".join(
    f"Раздел {i}. Инфляция означает устойчивый рост общего уровня цен. Центральный банк повышает "
    f"базовую ставку, чтобы сдерживать инфляцию. Безработица бывает фрикционной, структурной и "
    f"циклической. " * 6 for i in range(5))


async def main():
    init_db()
    cols = {r[1] for r in sqlite3.connect(DB).execute("PRAGMA table_info(subjects)")}
    assert "exam_format" in cols, cols
    assert sqlite3.connect(DB).execute("SELECT exam_format FROM subjects WHERE id=99").fetchone()[0] == "test"

    u = svc.get_or_create_user(42, "Студент")

    # --- Обычный тест: количество вопросов и «Пройти ещё» ---
    s = svc.create_subject(u.id, "Экономика", date.today() + timedelta(days=5))
    await svc.add_material(u.id, s.id, "economics.txt", LECTURE.encode())
    svc.build_plan(u.id, s.id)
    quiz = await svc.create_quiz(u.id, s.id, "daily")
    assert len(quiz.questions) == 10, len(quiz.questions)
    quiz7 = await svc.create_quiz(u.id, s.id, "daily", 7)
    assert len(quiz7.questions) == 7
    for q in quiz.questions:
        svc.answer_question(u.id, q.id, q.correct)
    assert svc.finish_quiz(u.id, quiz.id)["correct"] == 10
    extra = await svc.create_quiz(u.id, s.id, "extra", 5)
    assert extra.kind == "extra" and len(extra.questions) == 5
    try:
        await svc.create_quiz(u.id, s.id, "bogus")
        raise AssertionError("неизвестный тип должен давать ошибку")
    except svc.UserError:
        pass

    # --- Устный зачёт ---
    o = svc.create_subject(u.id, "История", date.today() + timedelta(days=5), "oral")
    assert o.exam_format == "oral"
    await svc.add_material(u.id, o.id, "history.txt", LECTURE.encode())
    svc.build_plan(u.id, o.id)
    oq = await svc.create_quiz(u.id, o.id, "daily", 4)
    assert len(oq.questions) == 4 and all(q.kind == "open" and q.explanation for q in oq.questions)
    try:
        svc.answer_question(u.id, oq.questions[0].id, 0)
        raise AssertionError("на открытый вопрос нельзя ответить вариантом")
    except svc.UserError:
        pass
    good = await svc.answer_open(u.id, oq.questions[0].id, oq.questions[0].explanation)
    assert good.score == 1.0, good.score
    bad = await svc.answer_open(u.id, oq.questions[1].id, "не знаю")
    assert bad.score == 0.0
    try:
        await svc.answer_voice(u.id, oq.questions[2].id, b"OggS...", "audio/ogg")
        raise AssertionError("голосовое в mock должно давать понятную ошибку")
    except svc.UserError as e:
        print("Голос в mock:", e)
    res = svc.finish_quiz(u.id, oq.id)
    assert res["open"] and res["total"] == 2 and res["correct"] == 1, res
    prof = svc.user_profile(u.id)
    assert prof["stats"]["answered"] == 12, prof["stats"]

    svc.set_exam_format(u.id, o.id, "test")
    assert svc.subject_overview(u.id, o.id)["exam_format"] == "test"
    print("Вопрос устного зачёта:", oq.questions[0].text[:100])
    print("УСТНЫЙ ЗАЧЁТ, КОЛИЧЕСТВО ВОПРОСОВ И «ПРОЙТИ ЕЩЁ» РАБОТАЮТ")


asyncio.run(main())
