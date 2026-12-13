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
    calls = {"gen": 0, "grade": 0}
    orig_gen, orig_grade = svc.ai.generate_questions, svc.ai.grade_open_answers

    async def counted_gen(*a, **kw):
        calls["gen"] += 1
        return await orig_gen(*a, **kw)

    async def counted_grade(*a, **kw):
        calls["grade"] += 1
        return await orig_grade(*a, **kw)

    svc.ai.generate_questions, svc.ai.grade_open_answers = counted_gen, counted_grade

    # --- Обычный тест: количество вопросов и «Пройти ещё» ---
    s = svc.create_subject(u.id, "Экономика", date.today() + timedelta(days=5))
    await svc.add_material(u.id, s.id, "economics.txt", LECTURE.encode())
    svc.build_plan(u.id, s.id)
    quiz = await svc.create_quiz(u.id, s.id, "daily")
    assert len(quiz.questions) == 10, len(quiz.questions)
    assert calls["gen"] == 1
    # Второй тест берётся из запаса, сгенерированного с первым, — без запроса к ИИ.
    # Сегодня в плане одна тема (5 вопросов в запасе), поэтому тест на 5 вопросов; на 7 не хватает — идёт к ИИ.
    quiz7 = await svc.create_quiz(u.id, s.id, "daily", 5)
    assert len(quiz7.questions) == 5 and calls["gen"] == 1, calls
    assert not {q.id for q in quiz7.questions} & {q.id for q in quiz.questions}
    # Запас (3 вопроса) не скрыт за API
    from app.db import Quiz, SessionLocal
    with SessionLocal() as db:
        pool = db.query(Quiz).filter_by(subject_id=s.id, kind=svc.pool_kind("ru")).one()
        pool_id, pool_q = pool.id, pool.questions[0].id
    for bad_call in (lambda: svc.get_quiz(u.id, pool_id), lambda: svc.finish_quiz(u.id, pool_id),
                     lambda: svc.answer_question(u.id, pool_q, 0)):
        try:
            bad_call()
            raise AssertionError("запас вопросов не должен быть доступен как тест")
        except svc.UserError:
            pass
    # 5 вопросов: 3 из запаса + 2 новых (и ещё запас на следующий раз)
    q5 = await svc.create_quiz(u.id, s.id, "daily", 5)
    assert len(q5.questions) == 5 and calls["gen"] == 2, calls
    # Сменили язык — запас на русском не подходит: вопросы составляются заново на новом языке
    svc.set_lang(u.id, "en")
    q_en = await svc.create_quiz(u.id, s.id, "daily", 5)
    assert len(q_en.questions) == 5 and calls["gen"] == 3, calls
    svc.set_lang(u.id, "ru")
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
    # Ответы сохраняются без ИИ; оценка — одним запросом при завершении
    good = await svc.answer_open(u.id, oq.questions[0].id, oq.questions[0].explanation)
    assert good.score is None and good.user_text and good.just_answered
    again = await svc.answer_open(u.id, oq.questions[0].id, "другой ответ")
    assert not again.just_answered and again.user_text == oq.questions[0].explanation
    # Студент исправляет ответ (голос распознан неверно): до проверки засчитывается последний вариант
    fixed = await svc.answer_open(u.id, oq.questions[0].id, "исправленный ответ", replace=True)
    assert fixed.just_answered and fixed.user_text == "исправленный ответ"
    good = await svc.answer_open(u.id, oq.questions[0].id, oq.questions[0].explanation, replace=True)
    bad = await svc.answer_open(u.id, oq.questions[1].id, "не знаю")
    assert bad.score is None
    try:
        await svc.answer_voice(u.id, oq.questions[2].id, b"OggS...", "audio/ogg")
        raise AssertionError("голосовое в mock должно давать понятную ошибку")
    except svc.UserError as e:
        print("Голос в mock:", e)
    try:
        svc.finish_quiz(u.id, oq.id)
        raise AssertionError("нельзя завершить, пока ответы не проверены")
    except svc.UserError:
        pass
    assert calls["grade"] == 0
    assert await svc.grade_pending(u.id, oq.id) == 2 and calls["grade"] == 1, calls
    assert await svc.grade_pending(u.id, oq.id) == 0 and calls["grade"] == 1  # повторно не тратит запрос
    try:  # после проверки ответ уже не заменить
        await svc.answer_open(u.id, oq.questions[0].id, "поздно", replace=True)
        q0 = svc.get_quiz(u.id, oq.id).questions[0]
        assert q0.user_text == oq.questions[0].explanation, q0.user_text
    except svc.UserError:
        pass
    res = svc.finish_quiz(u.id, oq.id)
    assert res["open"] and res["total"] == 2 and res["correct"] == 1, res
    prof = svc.user_profile(u.id)
    assert prof["stats"]["answered"] == 12, prof["stats"]
    svc.ai.generate_questions, svc.ai.grade_open_answers = orig_gen, orig_grade

    svc.set_exam_format(u.id, o.id, "test")
    assert svc.subject_overview(u.id, o.id)["exam_format"] == "test"
    print("Вопрос устного зачёта:", oq.questions[0].text[:100])
    print("УСТНЫЙ ЗАЧЁТ, КОЛИЧЕСТВО ВОПРОСОВ И «ПРОЙТИ ЕЩЁ» РАБОТАЮТ")


asyncio.run(main())
