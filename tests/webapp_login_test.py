"""Проверка входа на сайт из Telegram-бота (Mini App) и кнопок бота. Без сети и ключей.

Запуск:  .venv\\Scripts\\python tests\\webapp_login_test.py
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

BOT_TOKEN = "123456:TEST-token-for-tests"
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'w.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["TELEGRAM_BOT_TOKEN"] = BOT_TOKEN
os.environ["WEB_APP_URL"] = "https://example-trener.onrender.com"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.api import app, check_webapp_init_data  # noqa: E402
from app.bot import kb  # noqa: E402
from app.db import init_db  # noqa: E402


def make_init_data(user: dict, token: str = BOT_TOKEN, auth_date: int | None = None) -> str:
    """Подписывает данные так же, как Telegram."""
    fields = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAH-test",
              "user": json.dumps(user, ensure_ascii=False, separators=(",", ":"))}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


init_db()
tg_user = {"id": 555001, "first_name": "Айгерим", "last_name": "Т."}

# Подпись: верная проходит, чужой токен, подделка и старая дата — нет
assert check_webapp_init_data(make_init_data(tg_user), BOT_TOKEN)["id"] == 555001
assert check_webapp_init_data(make_init_data(tg_user, token="1:other"), BOT_TOKEN) is None
assert check_webapp_init_data(make_init_data(tg_user).replace("555001", "555002"), BOT_TOKEN) is None
assert check_webapp_init_data(make_init_data(tg_user, auth_date=int(time.time()) - 2 * 86400), BOT_TOKEN) is None
assert check_webapp_init_data("", BOT_TOKEN) is None

# Вход через API: cookie (SameSite=None; Secure для работы во фрейме Telegram) и запасной заголовок
c = TestClient(app, base_url="https://testserver")
assert c.post("/api/auth/webapp", json={"init_data": "hash=bad"}).status_code == 401
r = c.post("/api/auth/webapp", json={"init_data": make_init_data(tg_user)})
assert r.status_code == 200, r.text
cookie = r.headers["set-cookie"].lower()
assert "samesite=none" in cookie and "secure" in cookie, cookie
assert c.get("/api/me").json()["name"] == "Айгерим Т."

h = TestClient(app)  # без cookie, только заголовок X-Session
assert h.get("/api/me").status_code == 401
assert h.get("/api/me", headers={"X-Session": r.json()["sid"]}).status_code == 200
assert h.get("/api/me", headers={"X-Session": "1.forged"}).status_code == 401

# Тот же Telegram-пользователь, что и в боте: повторный вход — тот же аккаунт
me1 = c.get("/api/me").json()["id"]
c.post("/api/auth/webapp", json={"init_data": make_init_data(tg_user)})
assert c.get("/api/me").json()["id"] == me1

# Кнопка «Открыть веб-приложение» в боте — Mini App с адресом сайта
btn = kb([("Открыть веб-приложение", "web")]).inline_keyboard[0][0]
assert btn.web_app and btn.web_app.url == "https://example-trener.onrender.com/", btn
assert kb([("Тест", "quiz:daily")]).inline_keyboard[0][0].callback_data == "quiz:daily"

print("ВХОД ИЗ TELEGRAM РАБОТАЕТ")
