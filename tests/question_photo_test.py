"""Тест фото в вопросах: вопрос, присланный на фото, сохраняет своё фото, а в Quizizz попадает ссылка.

Без ИИ и интернета (режим mock). Распознавание фото ИИ здесь подменяется: проверяем привязку фото к вопросам.

Запуск:  .venv\\Scripts\\python tests\\question_photo_test.py
"""
import io
import os
import sys
import tempfile
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp, 'test.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["SECRET_KEY"] = "test"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncio  # noqa: E402

from openpyxl import load_workbook  # noqa: E402
from PIL import Image  # noqa: E402

from app import services as svc  # noqa: E402
from app.config import WEB_APP_URL  # noqa: E402
from app.db import init_db  # noqa: E402


def png(size: tuple[int, int], color: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


init_db()
owner = svc.get_or_create_user(tg_id=4242, name="Owner")
other = svc.get_or_create_user(tg_id=4243, name="Other")

TEXT = ("1. Что такое инфляция?\nA) Рост цен *\nB) Снижение цен\n\n"
        "2. Что такое ВВП?\nA) Валовой продукт *\nB) Налог")

# 1. Одно фото: оно становится фото у каждого вопроса, уменьшается до 1280 px
photo = png((3000, 2000), "red")
v1 = svc.create_victorina(owner.id, "Фото", subject_id=None)
n = asyncio.run(svc.import_questions(owner.id, v1.id, TEXT, [photo]))
assert n == 2, n
v1 = svc.get_victorina(owner.id, v1.id)
for q in v1.questions:
    assert q.image_token, "у вопроса с фото должна быть ссылка"
    data = svc.vquestion_photo(owner.id, q.id)
    assert data and Image.open(io.BytesIO(data)).size[0] <= 1280, "фото должно быть уменьшено"
    assert svc.photo_by_token(q.image_token) == data
    assert svc.vquestion_photo(other.id, q.id) is None, "чужое фото не отдаём"

# 2. Без фото (текст или файл): у вопросов фото нет
v2 = svc.create_victorina(owner.id, "Текст", subject_id=None)
asyncio.run(svc.import_questions(owner.id, v2.id, TEXT))
assert all(q.image_token is None for q in svc.get_victorina(owner.id, v2.id).questions)

# 3. Несколько фото: вопрос берёт фото своей страницы («Страница N»), а не чужое
pages = [png((800, 600), "red"), png((800, 600), "blue")]
v3 = svc.create_victorina(owner.id, "Страницы", subject_id=None)
asyncio.run(svc.import_questions(owner.id, v3.id, "Страница 1\n" + TEXT.split("\n\n")[0] + "\n\nСтраница 2\n"
                                 + TEXT.split("\n\n")[1], pages))
qs = svc.get_victorina(owner.id, v3.id).questions
# В mock-режиме номер страницы не распознаётся (0): при нескольких фото фото не привязываем вовсе
assert len(qs) == 2 and all(q.image_token is None for q in qs)
# Привязка по номеру страницы (как вернёт ИИ): страница 2 → второе фото, неизвестная страница → без фото
assert svc._question_photo(2, pages)["image"] == svc._compact_photo(pages[1])
assert svc._question_photo(0, pages) == {} and svc._question_photo(5, pages) == {}

# 4. Экспорт в Quizizz: столбец Image Link содержит публичную ссылку на фото
name, blob, count = svc.export_quizizz(owner.id, v1.id)
ws = load_workbook(io.BytesIO(blob)).active
header = [c.value for c in ws[1]]
link_col = header.index("Image Link")
link = ws.cell(row=2, column=link_col + 1).value
assert link == f"{WEB_APP_URL}/api/images/{v1.questions[0].image_token}", link
name, blob, count = svc.export_quizizz(owner.id, v2.id)
ws = load_workbook(io.BytesIO(blob)).active
assert ws.cell(row=2, column=link_col + 1).value in (None, ""), "без фото ссылки быть не должно"

print("OK: фото привязано к вопросам, уменьшено, доступно владельцу и по ссылке; Quizizz получает Image Link")

# 5. Фото-вопросы попадают в тест предмета (бот и сайт), ИИ подменён заглушкой
from datetime import date  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from fastapi import HTTPException  # noqa: E402

from app import ai  # noqa: E402
from app.api import test_question_image  # noqa: E402
from app.db import SessionLocal, Topic  # noqa: E402


async def fake_generate(topics, chunks, n, lang, topic_chunks=None, avoid=None):
    return [SimpleNamespace(topic_id=topics[0]["id"], question=f"Вопрос ИИ {i}", options=["a", "b", "c", "d"],
                            correct_index=0, explanation="", source_chunk_id=None) for i in range(n)]


ai.generate_questions = fake_generate
subj = svc.create_subject(owner.id, "Экономика", date(2030, 1, 1))
with SessionLocal() as s:
    s.add(Topic(subject_id=subj.id, title="Инфляция", summary="", chunk_ids=[]))
    s.commit()
vs = svc.create_victorina(owner.id, "Мои вопросы", subject_id=subj.id)
asyncio.run(svc.import_questions(owner.id, vs.id, TEXT, [photo]))  # 2 вопроса с фото по предмету

quiz = asyncio.run(svc.create_quiz(owner.id, subj.id, "daily", 9))
qs = quiz.questions
assert len(qs) == 9, len(qs)
photo_qs = [q for q in qs if q.has_photo]
assert len(photo_qs) == 2 and {q.text for q in photo_qs} == {"Что такое инфляция?", "Что такое ВВП?"}, photo_qs
assert all(q.topic_id == 0 for q in photo_qs)
assert svc.question_photo(owner.id, photo_qs[0].id) and svc.question_photo(other.id, photo_qs[0].id) is None
assert svc.question_photo(owner.id, [q for q in qs if not q.has_photo][0].id) is None

# Ответы на все вопросы и итог: вопрос без темы не ломает подсчёт и не попадает в список тем
for q in qs:
    svc.answer_question(owner.id, q.id, q.correct)
res = svc.finish_quiz(owner.id, quiz.id)
assert res["total"] == 9 and res["correct"] == 9, res
assert all(t["id"] != 0 for t in res["topics"]), res["topics"]

# Ссылка на фото в API: владельцу отдаём JPEG, другим — 404
resp = test_question_image(photo_qs[0].id, uid=owner.id)
assert resp.media_type == "image/jpeg" and resp.body[:2] == b"\xff\xd8", "ожидается JPEG"
try:
    test_question_image(photo_qs[0].id, uid=other.id)
    raise AssertionError("чужое фото отдано")
except HTTPException as e:
    assert e.status_code == 404

print("OK: фото-вопросы попадают в тест предмета, ответы и итог считаются, фото доступно только владельцу")
