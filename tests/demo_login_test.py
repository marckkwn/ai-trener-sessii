"""Проверка тестового входа преподавателя по логину и паролю и демо-предмета (без ключей ИИ).

Запуск:  .venv\\Scripts\\python tests\\demo_login_test.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'd.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["DEMO_LOGIN"] = "teacher"
os.environ["DEMO_PASSWORD"] = "test-pass-123"
os.environ["TELEGRAM_BOT_TOKEN"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.api import app  # noqa: E402
from app.db import init_db  # noqa: E402

init_db()
c = TestClient(app)

assert c.get("/api/config").json()["password_login"] is True
assert c.get("/health").json() == {"ok": True}
assert c.head("/health").status_code == 200
assert c.post("/api/auth/password", json={"login": "teacher", "password": "wrong"}).status_code == 401
assert c.get("/api/me").status_code == 401

r = c.post("/api/auth/password", json={"login": "teacher", "password": "test-pass-123"})
assert r.status_code == 200, r.text
me = c.get("/api/me").json()
subjects = c.get("/api/subjects").json()
assert len(subjects) == 1, subjects
ov = c.get(f"/api/subjects/{subjects[0]['id']}").json()
assert ov["topics"] and ov["plan"], "у демо-предмета должны быть темы и план"

quiz = c.post(f"/api/subjects/{subjects[0]['id']}/quiz", json={"kind": "daily"}).json()
assert quiz["questions"]
for q in quiz["questions"]:
    assert c.post(f"/api/questions/{q['id']}/answer", json={"answer": 0}).status_code == 200
res = c.post(f"/api/quizzes/{quiz['id']}/finish").json()
assert res["total"] == len(quiz["questions"])

# Профиль: данные пользователя и прогресс после теста
p = c.get("/api/profile").json()
assert p["user"]["account"] == "test" and p["user"]["name"]
assert p["stats"]["subjects"] == 1 and p["stats"]["quizzes"] == 1
assert p["stats"]["answered"] == len(quiz["questions"]) and p["stats"]["streak"] == 1
assert sum(p["topic_status"].values()) == p["stats"]["topics"] == len(ov["topics"])
assert p["subjects"][0]["quizzes"] == 1 and len(p["activity"]) == 14 and p["activity"][-1]["quizzes"] == 1
assert p["recent"][0]["id"] == quiz["id"] and p["recent"][0]["total"] == len(quiz["questions"])
assert TestClient(app).get("/api/profile").status_code == 401

# Повторный вход не создаёт второй демо-предмет
c.post("/api/logout")
c.post("/api/auth/password", json={"login": "teacher", "password": "test-pass-123"})
assert len(c.get("/api/subjects").json()) == 1

# Дата демо-экзамена не проходит: переносится на 10 дней вперёд, план строится заново
from datetime import date, timedelta  # noqa: E402

from app.db import SessionLocal, Subject  # noqa: E402
from app.demo import refresh_demo_exam  # noqa: E402

sid, today = subjects[0]["id"], date.today()


def set_exam(subject_id, days):
    with SessionLocal() as s:
        s.get(Subject, subject_id).exam_date = today + timedelta(days=days)
        s.commit()


own = c.post("/api/subjects", json={"title": "Свой предмет", "exam_date": str(today + timedelta(days=1))}).json()["id"]
for days in (2, 0, -20):
    set_exam(sid, days)
    if days <= 0:  # та самая ошибка: экзамен уже прошёл, план не пересоставить
        assert c.post(f"/api/subjects/{sid}/plan").status_code == 400
    assert refresh_demo_exam(me["id"]) is True
    ov2 = c.get(f"/api/subjects/{sid}").json()
    assert ov2["days_left"] == 10, ov2["days_left"]
    assert ov2["plan"][-1]["kind"] == "final" and ov2["plan"][-1]["day"] == str(today + timedelta(days=9))
    assert sum(d["kind"] == "final" for d in ov2["plan"]) == 1
    assert len(ov2["topics"]) == len(ov["topics"]) and len(ov2["quizzes"]) == 1, "темы и тесты должны сохраниться"
    assert c.post(f"/api/subjects/{sid}/plan").status_code == 200

set_exam(sid, 3)  # времени достаточно — дата не меняется
assert refresh_demo_exam(me["id"]) is False
assert c.get(f"/api/subjects/{sid}").json()["days_left"] == 3
assert c.get(f"/api/subjects/{own}").json()["days_left"] == 1, "другие предметы не меняются"

set_exam(sid, -1)  # вход преподавателя тоже обновляет дату
c.post("/api/auth/password", json={"login": "teacher", "password": "test-pass-123"})
assert c.get(f"/api/subjects/{sid}").json()["days_left"] == 10

# Фоновая проверка: обновляет дату без входа и продолжает работать после ошибки
import asyncio  # noqa: E402

from app import demo  # noqa: E402

set_exam(sid, 5)
ticks = 0
real_refresh = demo.refresh_demo_exam


class StopLoop(BaseException):
    pass


async def fake_sleep(_):
    global ticks
    ticks += 1
    if ticks == 1:
        demo.refresh_demo_exam = lambda _uid: 1 / 0  # сбой базы в первый час
    elif ticks == 2:
        demo.refresh_demo_exam = real_refresh
        set_exam(sid, -1)
    else:
        raise StopLoop


real_sleep, demo.asyncio.sleep = asyncio.sleep, fake_sleep
demo.log.disabled = True  # ожидаемая ошибка не должна засорять вывод
try:
    asyncio.run(demo.demo_loop())
except StopLoop:
    pass
finally:
    demo.asyncio.sleep = real_sleep
    demo.log.disabled = False
assert ticks == 3 and c.get(f"/api/subjects/{sid}").json()["days_left"] == 10

print(f"Вошёл как: {me['name']}; тем: {len(ov['topics'])}, дней плана: {len(ov['plan'])}")
print("ТЕСТОВЫЙ ВХОД РАБОТАЕТ")
