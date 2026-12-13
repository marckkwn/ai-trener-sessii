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

# 1. Фото прикрепляется только по метке «[картинка N]»: вопрос 1 — с меткой, вопрос 2 — без метки, без фото
#    (даже если фото одно). Фото уменьшается до 1280 px.
MARK1 = "[картинка 1]\n" + TEXT
MARKED = "[картинка 1]\n" + TEXT.split("\n\n")[0] + "\n\n[картинка 2]\n" + TEXT.split("\n\n")[1]
photo = png((3000, 2000), "red")
v1 = svc.create_victorina(owner.id, "Фото", subject_id=None)
n = asyncio.run(svc.import_questions(owner.id, v1.id, MARK1, [photo]))
assert n == 2, n
q1, q2 = svc.get_victorina(owner.id, v1.id).questions
assert q1.image_token, "вопрос с меткой должен получить фото"
assert q2.image_token is None, "вопрос без метки не получает фото, даже если фото одно"
data = svc.vquestion_photo(owner.id, q1.id)
assert data and Image.open(io.BytesIO(data)).size[0] <= 1280, "фото должно быть уменьшено"
assert svc.photo_by_token(q1.image_token) == data
assert svc.vquestion_photo(other.id, q1.id) is None, "чужое фото не отдаём"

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
assert link == f"{WEB_APP_URL}/api/images/{q1.image_token}", link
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
asyncio.run(svc.import_questions(owner.id, vs.id, MARKED, [photo, photo]))  # оба вопроса с метками — с фото по предмету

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

# 6. Картинки из DOCX: текст идёт по порядку, картинка связывается с вопросом по метке «[картинка N]»
from docx import Document  # noqa: E402
from docx.shared import Cm  # noqa: E402

pic_a = png((640, 400), "orange")
pic_b = png((640, 400), "purple")
doc = Document()
doc.add_paragraph("Проверка: вопросы с картинками из документа.")
doc.add_paragraph("Вопрос 1. Какой квартал максимальный (см. график)?")
doc.add_picture(io.BytesIO(pic_a), width=Cm(10))
for line in ("A) I квартал", "B) II квартал", "C) III квартал", "Ответ: C"):
    doc.add_paragraph(line)
doc.add_paragraph("Вопрос 2. Что такое инфляция?")
for line in ("A) Рост цен", "B) Снижение цен", "Ответ: A"):
    doc.add_paragraph(line)
doc.add_paragraph("Вопрос 3. Что показано на схеме?")
doc.add_picture(io.BytesIO(pic_b), width=Cm(10))
for line in ("A) Спрос", "B) Предложение", "Ответ: B"):
    doc.add_paragraph(line)
buf_doc = io.BytesIO()
doc.save(buf_doc)

from app.ingest import docx_with_images  # noqa: E402

text, images = docx_with_images(buf_doc.getvalue())
assert len(images) == 2, len(images)
assert images[0] == pic_a and images[1] == pic_b, "картинки должны совпасть с исходными"
assert "[картинка 1]" in text and "[картинка 2]" in text, text
assert text.index("[картинка 1]") < text.index("Вопрос 2."), "метка стоит на своём месте"

vd = svc.create_victorina(owner.id, "Из документа", subject_id=None)
n = asyncio.run(svc.import_questions(owner.id, vd.id, text, images))
assert n == 3, n
qd = svc.get_victorina(owner.id, vd.id).questions
assert [q.text for q in qd] == ["Какой квартал максимальный (см. график)?", "Что такое инфляция?",
                                "Что показано на схеме?"], [q.text for q in qd]
assert svc.vquestion_photo(owner.id, qd[0].id) == svc._compact_photo(pic_a), "вопрос 1 — картинка 1"
assert svc.vquestion_photo(owner.id, qd[1].id) is None, "вопрос без картинки — без фото"
assert svc.vquestion_photo(owner.id, qd[2].id) == svc._compact_photo(pic_b), "вопрос 3 — картинка 2"
print("OK: картинки из DOCX связаны с вопросами по меткам; вопрос без картинки остаётся без фото")

# 7. Картинки из PDF: метки стоят на своих местах, логотип на каждой странице не берём, скан картинок не даёт
import pymupdf  # noqa: E402

from app import ai as ai_mod  # noqa: E402
from app.ingest import extract_with_images  # noqa: E402

FONT = r"C:\Windows\Fonts\arial.ttf"


def make_pdf() -> bytes:
    doc = pymupdf.open()
    logo = png((300, 60), "teal")
    for page_no in (1, 2):
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="arial", fontfile=FONT)
        page.insert_image(pymupdf.Rect(40, 10, 340, 70), stream=logo)  # логотип есть на обеих страницах

        def at(y: int, s: str) -> None:
            page.insert_text((40, y), s, fontname="arial", fontsize=12)

        if page_no == 1:
            at(110, "Вопрос 1. Какой квартал максимальный?")
            page.insert_image(pymupdf.Rect(40, 125, 340, 325), stream=png((300, 200), "orange"))
            for y, s in [(350, "A) I квартал"), (366, "B) II квартал"), (382, "C) III квартал"),
                         (398, "D) IV квартал"), (420, "Ответ: C")]:
                at(y, s)
            at(450, "Вопрос 2. Что такое инфляция?")
            for y, s in [(470, "A) Рост цен"), (486, "B) Снижение цен"), (502, "Ответ: A")]:
                at(y, s)
            at(530, "Вопрос 3. Что показано на схеме?")
            page.insert_image(pymupdf.Rect(40, 545, 340, 745), stream=png((300, 200), "purple"))
            for y, s in [(765, "A) Спрос"), (781, "B) Предложение"), (797, "Ответ: B")]:
                at(y, s)
        else:
            at(110, "Вопрос 4. Что такое ВВП?")
            page.insert_image(pymupdf.Rect(40, 125, 340, 325), stream=png((300, 200), "blue"))
            for y, s in [(350, "A) Валовой внутренний продукт"), (366, "B) Налог"), (382, "Ответ: A")]:
                at(y, s)
    return doc.tobytes()


def center_color(data: bytes) -> tuple[int, int, int]:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    return img.getpixel((img.width // 2, img.height // 2))


def close(c: tuple[int, int, int], expect: tuple[int, int, int]) -> bool:
    return all(abs(a - b) < 40 for a, b in zip(c, expect))


pdf_bytes = make_pdf()
pdf_text, pdf_pics = asyncio.run(extract_with_images("вопросы.pdf", pdf_bytes))
assert len(pdf_pics) == 3, f"ожидали 3 картинки (логотип отброшен), получили {len(pdf_pics)}"
assert close(center_color(pdf_pics[0]), (255, 165, 0)), "картинка 1 — оранжевая"
assert close(center_color(pdf_pics[1]), (128, 0, 128)), "картинка 2 — фиолетовая"
assert close(center_color(pdf_pics[2]), (0, 0, 255)), "картинка 3 — синяя"
assert pdf_text.index("[картинка 1]") < pdf_text.index("Вопрос 2.") < pdf_text.index("[картинка 2]") \
    < pdf_text.index("Вопрос 4."), pdf_text
assert pdf_text.index("Вопрос 3.") < pdf_text.index("[картинка 2]"), "картинка 2 стоит после вопроса 3"
assert "[картинка 3]" in pdf_text[pdf_text.index("Вопрос 4."):], "картинка 3 стоит у вопроса 4"

vp = svc.create_victorina(owner.id, "Из PDF", subject_id=None)
txt, imgs = asyncio.run(svc.text_and_images_from_upload("вопросы.pdf", pdf_bytes))
assert len(imgs) == 3, len(imgs)
n_pdf = asyncio.run(svc.import_questions(owner.id, vp.id, txt, imgs))
assert n_pdf == 4, n_pdf
qp = svc.get_victorina(owner.id, vp.id).questions
assert [q.text for q in qp] == ["Какой квартал максимальный?", "Что такое инфляция?", "Что показано на схеме?",
                                "Что такое ВВП?"], [q.text for q in qp]
assert svc.vquestion_photo(owner.id, qp[0].id) == svc._compact_photo(imgs[0]), "вопрос 1 — картинка 1"
assert svc.vquestion_photo(owner.id, qp[1].id) is None, "вопрос 2 без картинки"
assert svc.vquestion_photo(owner.id, qp[2].id) == svc._compact_photo(imgs[1]), "вопрос 3 — картинка 2"
assert svc.vquestion_photo(owner.id, qp[3].id) == svc._compact_photo(imgs[2]), "вопрос 4 — картинка 3"

# скан (страница только из картинки): текст идёт в ИИ, картинку со скана в вопрос не берём
scan = pymupdf.open()
scan.new_page(width=595, height=842).insert_image(pymupdf.Rect(40, 40, 540, 440), stream=png((500, 400), "gray"))
scan_bytes = scan.tobytes()


async def fake_transcribe(pdf: bytes, first: int, last: int) -> str:
    return "Вопрос 9. Тестовый вопрос со скана страницы?\nA) да *\nB) нет\nтекст распознан ИИ"


ai_mod.transcribe_pdf = fake_transcribe
scan_text, scan_pics = asyncio.run(extract_with_images("скан.pdf", scan_bytes))
assert scan_pics == [], "картинок со скана быть не должно"
assert "Вопрос 9" in scan_text, scan_text
print("OK: из PDF картинки берутся с метками на своих местах, логотип и скан-картинки отбрасываются")
