"""Дымовой тест всего сценария без настоящих ключей: ответы ИИ подменяются заглушками.

Запуск:  .venv\\Scripts\\python -m pip install httpx
         .venv\\Scripts\\python tests\\smoke_test.py
"""
import hashlib
import hmac
import os
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp, 'test.db').as_posix()}"
os.environ["DEV_LOGIN"] = "1"
os.environ["TELEGRAM_BOT_TOKEN"] = "123:TEST"
os.environ["SECRET_KEY"] = "test"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, services as svc  # noqa: E402
from app.api import app  # noqa: E402
from app.db import init_db  # noqa: E402


async def fake_topics(chunks, lang, syllabus_hint=""):
    return [ai._TopicOut(title=f"Тема {i}", summary="Описание", difficulty=(i % 3) + 1, chunk_ids=[cid])
            for i, (cid, _) in enumerate(chunks, 1)]


async def fake_questions(topics, chunks, n, lang, topic_chunks=None, avoid=None):
    cid = next(iter(chunks))
    out = []
    for k in range(n):
        tp = topics[k % len(topics)]
        out.append(ai._QuestionOut(topic_id=tp["id"], question=f"Вопрос {k}", options=["a", "b", "c", "d"],
                                   correct_index=0, explanation="Потому что", source_chunk_id=cid))
    return out


ai.extract_topics = fake_topics
ai.generate_questions = fake_questions
init_db()
c = TestClient(app)


def ok(r):
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()


# Вход без Telegram и создание предмета
assert c.get("/api/me").status_code == 401
ok(c.post("/api/auth/dev"))
me = ok(c.get("/api/me"))
exam = (date.today() + timedelta(days=6)).isoformat()
sid = ok(c.post("/api/subjects", json={"title": "История Казахстана", "exam_date": exam}))["id"]
assert c.post("/api/subjects", json={"title": "x", "exam_date": "2000-01-01"}).status_code == 400

# Загрузка материала: 4 абзаца по ~1000 символов → несколько фрагментов → темы
lecture = "\n\n".join(f"Раздел {i}. " + ("Учебный текст лекции. " * 50) for i in range(4))
added = ok(c.post(f"/api/subjects/{sid}/materials", files={"file": ("lecture.txt", lecture.encode(), "text/plain")}))
assert len(added["added"]) >= 2, added
bad = c.post(f"/api/subjects/{sid}/materials", files={"file": ("x.exe", b"123", "application/octet-stream")})
assert bad.status_code == 400

# План: дни до экзамена, последний — итоговый тест, все темы распределены
ov = ok(c.post(f"/api/subjects/{sid}/plan"))
plan = ov["plan"]
assert plan[-1]["kind"] == "final" and plan[0]["day"] == date.today().isoformat(), plan
planned = [t["id"] for d in plan for t in d["topics"]]
assert sorted(planned) == sorted(t["id"] for t in ov["topics"]), "не все темы в плане"

# Тест дня: на половину вопросов отвечаем неверно
quiz = ok(c.post(f"/api/subjects/{sid}/quiz", json={"kind": "daily"}))
assert quiz["questions"] and "correct" not in quiz["questions"][0]
for i, q in enumerate(quiz["questions"]):
    res = ok(c.post(f"/api/questions/{q['id']}/answer", json={"answer": 0 if i % 2 else 1}))
    assert res["source"].startswith("«lecture.txt»")
result = ok(c.post(f"/api/quizzes/{quiz['id']}/finish"))
assert result["total"] == len(quiz["questions"])
ov = ok(c.get(f"/api/subjects/{sid}"))
assert ov["plan"][0]["done"] is True
assert any(t["mastery"] is not None for t in ov["topics"])
if any(t["weak"] for t in result["topics"]):
    assert ov["plan"][1]["review"], "слабые темы не попали в повторение на завтра"
assert ov["quizzes"] and ov["readiness"] > 0
ok(c.get(f"/api/quizzes/{quiz['id']}"))
assert c.post(f"/api/questions/{quiz['questions'][0]['id']}/answer", json={"answer": 0}).status_code == 400

# Повторение и итоговый тест
ok(c.post(f"/api/subjects/{sid}/quiz", json={"kind": "final"}))

# Чужой пользователь не видит предмет
other = svc.get_or_create_user(999, "Другой")
try:
    svc.get_subject(other.id, sid)
    raise AssertionError("доступ к чужому предмету")
except svc.UserError:
    pass

# Вход по ссылке из бота (/web): одноразовый токен
token = svc.create_login_token(me["id"])
c2 = TestClient(app)
r = c2.get(f"/login?token={token}", follow_redirects=False)
assert r.status_code == 303 and "sid" in r.cookies
assert c2.get(f"/login?token={token}", follow_redirects=False).headers["location"].endswith("error=expired")

# Вход через Telegram Login Widget: проверка подписи
fields = {"id": 555, "first_name": "Айгерим", "auth_date": int(time.time())}
check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
sig = hmac.new(hashlib.sha256(b"123:TEST").digest(), check.encode(), hashlib.sha256).hexdigest()
c3 = TestClient(app)
ok(c3.post("/api/auth/telegram", json={**fields, "hash": sig}))
assert ok(c3.get("/api/me"))["name"] == "Айгерим"
assert TestClient(app).post("/api/auth/telegram", json={**fields, "hash": "0" * 64}).status_code == 401

# Тексты бота собираются без ошибок
from app import bot as botmod  # noqa: E402
user = svc.get_user(me["id"])
subj = svc.get_subject(user.id, sid)
assert "История" in botmod.plan_text(user, subj)
botmod.today_text(user, subj)
assert c.get("/").status_code == 200 and c.get("/static/app.js").status_code == 200

print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
