"""Тест игрового прогресса: очки, уровни, серия дней и ответ /finish с наградой.

Запуск:  .venv\\Scripts\\python tests\\game_test.py
"""
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp, 'test.db').as_posix()}"
os.environ["DEV_LOGIN"] = "1"
os.environ["AI_PROVIDER"] = "mock"
os.environ["SECRET_KEY"] = "test"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import services as svc  # noqa: E402
from app.api import app  # noqa: E402
from app.db import Question, Quiz, SessionLocal, init_db  # noqa: E402

# Уровни: 1-й — 100 очков, 2-й — 150, 3-й — 200
assert svc._level(0) == {"level": 1, "level_points": 0, "level_size": 100}
assert svc._level(99)["level"] == 1
assert svc._level(100) == {"level": 2, "level_points": 0, "level_size": 150}
assert svc._level(260) == {"level": 3, "level_points": 10, "level_size": 200}

# Серия
today = date.today()
assert svc._streak({today, today - timedelta(1), today - timedelta(2)}, today) == 3
assert svc._streak({today - timedelta(1), today - timedelta(2)}, today) == 2   # вчера ещё считается
assert svc._streak({today - timedelta(2)}, today) == 0

init_db()
c = TestClient(app)
assert c.post("/api/auth/dev").status_code == 200
assert c.get("/api/game").json()["points"] == 0

s = c.post("/api/subjects", json={"title": "Физика", "exam_date": (today + timedelta(10)).isoformat(),
                                  "exam_format": "test"}).json()
lec = "\n\n".join(f"Глава {i}. Закон сохранения энергии гласит, что энергия не исчезает. " * 30 for i in range(4))
r = c.post(f"/api/subjects/{s['id']}/materials", files={"file": ("lec.txt", lec.encode(), "text/plain")})
assert r.status_code == 200, r.text
c.post(f"/api/subjects/{s['id']}/plan")
quiz = c.post(f"/api/subjects/{s['id']}/quiz", json={"kind": "daily", "n": 5}).json()
for q in quiz["questions"]:
    c.post(f"/api/questions/{q['id']}/answer", json={"answer": 0})
res = c.post(f"/api/quizzes/{quiz['id']}/finish").json()
g = res["game"]
expected = round(10 * res["correct"]) + 20 + (15 if any(d["done"] for d in c.get(f"/api/subjects/{s['id']}").json()["plan"]) else 0)
assert res["earned"] == g["points"] == expected, (res["earned"], g, expected)
assert g["streak"] == 1 and g["today_done"] is True, g
assert c.get("/api/profile").json()["game"] == g

# Тест, пройденный вчера, продлевает серию до 2 дней
with SessionLocal() as db:
    q = db.get(Quiz, quiz["id"])
    q2 = Quiz(subject_id=q.subject_id, kind="extra", finished_at=datetime.now() - timedelta(days=1), score=1)
    db.add(q2)
    db.commit()
    q2_id = q2.id  # тест без ответов: серию пока не продлевает
assert c.get("/api/game").json()["streak"] == 1, "пустой тест не должен считаться"
with SessionLocal() as db:
    db.add(Question(quiz_id=q2_id, position=0, topic_id=0, text="?", options=["a", "b"], correct=0, user_answer=0))
    db.commit()
assert c.get("/api/game").json()["streak"] == 2

# Пустой тест, закрытый сразу, не даёт очков
before = c.get("/api/game").json()["points"]
quiz3 = c.post(f"/api/subjects/{s['id']}/quiz", json={"kind": "extra", "n": 3}).json()
r3 = c.post(f"/api/quizzes/{quiz3['id']}/finish").json()
assert r3["earned"] == 0 and c.get("/api/game").json()["points"] == before, r3

# Несуществующий вариант ответа отклоняется
quiz4 = c.post(f"/api/subjects/{s['id']}/quiz", json={"kind": "extra", "n": 3}).json()
qid = quiz4["questions"][0]["id"]
assert c.post(f"/api/questions/{qid}/answer", json={"answer": 99}).status_code == 400
assert c.post(f"/api/questions/{qid}/answer", json={"answer": -1}).status_code == 400
assert c.post(f"/api/questions/{qid}/answer", json={"answer": 0}).status_code == 200

print("OK: levels, streak, points, finish reward:", g)
