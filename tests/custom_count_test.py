"""Своё число вопросов в боте: тест и викторина Quizizz, проверка ввода, большие устные тесты.
Режим mock, без сети и без Telegram — обработчики вызываются с подменёнными сообщениями.

Запуск:  .venv\\Scripts\\python tests\\custom_count_test.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'c.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram.fsm.context import FSMContext  # noqa: E402
from aiogram.fsm.storage.base import StorageKey  # noqa: E402
from aiogram.fsm.storage.memory import MemoryStorage  # noqa: E402

from app import bot as B, bot_quiz as BQ, services as svc  # noqa: E402
from app.db import init_db  # noqa: E402

TG = 777
LECTURE = "\n\n".join(" ".join(f"Опыт номер{i}x{k} показывает, что световой луч преломляется углом{i}x{k}."
                                for k in range(30)) for i in range(40))


class Sent:
    """Сообщение, которое «отправил» бот."""
    def __init__(self, log, text, markup=None):
        self.log, self.text, self.markup = log, text, markup

    async def edit_text(self, text, reply_markup=None):
        self.log.append(text)

    async def delete(self):
        pass


class Msg:
    def __init__(self, log, text=""):
        self.log, self.text = log, text
        self.from_user = SimpleNamespace(id=TG, full_name="Тестер")
        self.chat = SimpleNamespace(id=TG)
        self.last = None

    async def answer(self, text, reply_markup=None, **kw):
        self.log.append(text)
        self.last = Sent(self.log, text, reply_markup)
        return self.last


class Cb:
    def __init__(self, log, data):
        self.data, self.message = data, Msg(log)
        self.from_user = self.message.from_user

    async def answer(self, *a, **kw):
        pass


class FakeBot:
    async def send_chat_action(self, *a, **kw):
        pass


def buttons(sent: Sent) -> list[str]:
    return [b.callback_data for row in sent.markup.inline_keyboard for b in row]


async def main():
    init_db()
    log: list[str] = []
    bot = FakeBot()
    state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=TG, user_id=TG))
    u = svc.get_or_create_user(TG, "Тестер")
    s = svc.create_subject(u.id, "Физика", date.today() + timedelta(days=5))
    await svc.add_material(u.id, s.id, "optics.txt", LECTURE.encode())
    svc.build_plan(u.id, s.id)

    # --- Тест: кнопки, «Своё число», неверный ввод, 45 вопросов ---
    m = Msg(log)
    await B.ask_count(m, u, "extra")
    btns = buttons(m.last)
    assert "qn:extra:30" in btns and "qn:extra:50" in btns and "qcustom:extra" in btns, btns
    assert "до 100" in m.last.text, m.last.text

    await B.cb_custom_count(Cb(log, "qcustom:extra"), state)
    assert await state.get_state() == B.CustomCount.wait.state
    for bad in ("abc", "2", "101", "²", "1 0", "-5"):
        await B.on_custom_count(Msg(log, bad), state, bot)
        assert "от 3 до 100" in log[-1], (bad, log[-1])
        assert await state.get_state() == B.CustomCount.wait.state, bad
    await B.on_custom_count(Msg(log, " 45 "), state, bot)
    assert await state.get_state() != B.CustomCount.wait.state
    from app.db import Quiz, SessionLocal
    with SessionLocal() as db:
        last = db.query(Quiz).filter_by(subject_id=s.id, kind="extra").order_by(Quiz.id.desc()).first()
        n_q = len(last.questions)
    assert n_q == 45, n_q
    assert "1 из 45" in log[-1] or "<b>Вопрос 1 из 45</b>" in log[-1], log[-1]

    # --- «Тест по плану дня» на 45: тем дня мало — добавляются другие темы, вопросов ровно 45 ---
    await B.start_quiz(Msg(log), u, "daily", bot, state, 45)
    with SessionLocal() as db:
        last = db.query(Quiz).filter_by(subject_id=s.id, kind="daily").order_by(Quiz.id.desc()).first()
        assert len(last.questions) == 45, len(last.questions)
        assert len({q.topic_id for q in last.questions}) >= 6
    assert "разных вопросов" not in "".join(log[-3:])

    # --- Если вопросов вышло меньше, бот об этом говорит ---
    orig_gen = svc.ai.generate_questions

    async def few(*a, **kw):
        return (await orig_gen(*a, **kw))[:4]

    svc.ai.generate_questions = few
    log.clear()
    await B.start_quiz(Msg(log), u, "review" if any(t.mastery is not None for t in svc.topics_of(s.id)) else "extra",
                       bot, state, 30)
    svc.ai.generate_questions = orig_gen
    assert any("разных вопросов из 30" in x for x in log), log

    # --- Викторина Quizizz: темы → «Своё число» → 35 вопросов ---
    log.clear()
    await BQ.open_topic_picker(Msg(log), u, state)
    await BQ.cb_toggle_topic(Cb(log, "vtall:1"), state)
    cb = Cb(log, "vtnext")
    await BQ.cb_topics_next(cb, state)
    vb = buttons(cb.message.last)
    assert "vn:30" in vb and "vn:50" in vb and "qcustom:vic" in vb, vb
    await B.cb_custom_count(Cb(log, "qcustom:vic"), state)
    await B.on_custom_count(Msg(log, "0"), state, bot)
    assert "от 3 до 100" in log[-1]
    await B.on_custom_count(Msg(log, "35"), state, bot)
    assert await state.get_state() is None and await state.get_data() == {}
    from app.db import Victorina
    with SessionLocal() as db:
        vic = db.query(Victorina).order_by(Victorina.id.desc()).first()
        n_v = len(vic.questions)
    assert n_v == 35, n_v
    # обычные кнопки тоже работают
    await BQ.open_topic_picker(Msg(log), u, state)
    await BQ.cb_toggle_topic(Cb(log, "vtall:1"), state)
    await BQ.cb_count(Cb(log, "vn:50"), state, bot)
    with SessionLocal() as db:
        n_v2 = len(db.query(Victorina).order_by(Victorina.id.desc()).first().questions)
    assert n_v2 == 50, n_v2

    # --- Устный тест на 45 вопросов: проверка пачками, оценки сохраняются по пачкам ---
    with SessionLocal() as db:
        db.get(svc.Subject, s.id).exam_format = "oral"
        db.commit()
    oq = await svc.create_quiz(u.id, s.id, "daily", 45)
    assert len(oq.questions) == 45 and all(q.kind == "open" for q in oq.questions)
    for q in oq.questions:
        await svc.answer_open(u.id, q.id, "Световой луч преломляется")
    orig, calls = svc.ai.grade_open_answers, []

    async def flaky(items, lang):
        calls.append(len(items))
        if len(calls) == 2:
            raise svc.ai.AIError("лимит")
        return await orig(items, lang)

    svc.ai.grade_open_answers = flaky
    try:
        await svc.grade_pending(u.id, oq.id)
        raise AssertionError("ошибка ИИ должна дойти до пользователя")
    except svc.UserError:
        pass
    graded = sum(q.score is not None for q in svc.get_quiz(u.id, oq.id).questions)
    assert calls == [20, 20] and graded == 20, (calls, graded)
    await svc.grade_pending(u.id, oq.id)  # повтор: только оставшиеся 25
    assert calls == [20, 20, 20, 5], calls
    assert all(q.score is not None for q in svc.get_quiz(u.id, oq.id).questions)
    svc.ai.grade_open_answers = orig

    print("СВОЁ ЧИСЛО ВОПРОСОВ (ТЕСТ, ВИКТОРИНА, УСТНЫЙ НА 45) РАБОТАЕТ")


asyncio.run(main())
