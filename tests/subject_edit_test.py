"""Тест редактирования предметов: переименование, смена даты (с пересборкой плана), удаление,
плюс проверка, что карточка предмета в боте собирается на обоих языках.

Запуск:  .venv\\Scripts\\python tests\\subject_edit_test.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp, 'test.db').as_posix()}"
os.environ["TELEGRAM_BOT_TOKEN"] = "123:TEST"
os.environ["SECRET_KEY"] = "test"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai, services as svc  # noqa: E402
from app.bot import subject_card  # noqa: E402
from app.db import init_db  # noqa: E402


async def fake_topics(chunks, lang, syllabus_hint=""):
    return [ai._TopicOut(title=f"Тема {i}", summary="Описание", difficulty=2, chunk_ids=[cid])
            for i, (cid, _) in enumerate(chunks, 1)]

ai.extract_topics = fake_topics
init_db()

user = svc.get_or_create_user(555, "Тестер")
subj = svc.create_subject(user.id, "Физика", date.today() + timedelta(days=20))

# Переименование
assert svc.rename_subject(user.id, subj.id, "  Физика 2  ").title == "Физика 2"
for bad in ("", "   "):
    try:
        svc.rename_subject(user.id, subj.id, bad)
        raise AssertionError("пустое название принято")
    except svc.UserError:
        pass

# Чужой предмет нельзя менять
other = svc.get_or_create_user(777, "Чужой")
try:
    svc.rename_subject(other.id, subj.id, "Взлом")
    raise AssertionError("чужой предмет переименован")
except svc.UserError:
    pass

# Материал и план, затем перенос даты ближе — план должен уложиться в новую дату
text = ("Лекция про механику. " * 200 + "\n\n") * 3
asyncio.run(svc.add_material(user.id, subj.id, "lec.txt", text.encode("utf-8")))
svc.build_plan(user.id, subj.id)
new_date = date.today() + timedelta(days=5)
svc.set_exam_date(user.id, subj.id, new_date)
plan = svc.plan_of(subj.id)
assert plan and max(d.day for d in plan) < new_date, [d.day for d in plan]
assert svc.get_subject(user.id, subj.id).exam_date == new_date
try:
    svc.set_exam_date(user.id, subj.id, date.today())
    raise AssertionError("прошедшая дата принята")
except svc.UserError:
    pass

# Карточка в боте
for lang in ("ru", "kk"):
    svc.set_lang(user.id, lang)
    card, markup = subject_card(svc.get_user(user.id), svc.get_subject(user.id, subj.id))
    assert "Физика 2" in card, card
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert f"sren:{subj.id}" in datas and f"sdate:{subj.id}" in datas and f"sdel:{subj.id}" in datas, datas

# Удаление
svc.delete_subject(user.id, subj.id)
assert svc.list_subjects(user.id) == []
assert svc.current_subject(user.id) is None

print("OK: rename, exam date + plan rebuild, delete, bot card")
