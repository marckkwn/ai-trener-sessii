"""Тест языков: у каждого текста есть ru/kk/en с одинаковыми подстановками, английский сохраняется,
а при расшифровке голосового в Gemini уходит подсказка о языке пользователя.

Запуск:  .venv\\Scripts\\python tests\\lang_test.py
"""
import asyncio
import os
import string
import sys
import tempfile
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp, 'test.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
os.environ["SECRET_KEY"] = "test"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai  # noqa: E402
from app import services as svc  # noqa: E402
from app.db import init_db  # noqa: E402
from app.texts import TEXTS, t  # noqa: E402


def fields(s: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(s) if f}


for key, entry in TEXTS.items():
    for lang in ("ru", "kk", "en"):
        assert lang in entry, (key, lang)
    assert fields(entry["en"]) == fields(entry["ru"]), (key, fields(entry["en"]), fields(entry["ru"]))
assert t("right", "en") == "✅ Correct!"

init_db()
user = svc.get_or_create_user(tg_id=777, name="Test")
svc.set_lang(user.id, "en")
assert svc.get_user(user.id).lang == "en"
svc.set_lang(user.id, "xx")
assert svc.get_user(user.id).lang == "ru"

# Подсказка о языке доходит до Gemini
sent = {}


async def fake_gemini(system, parts, schema, effort):
    sent["system"], sent["parts"] = system, parts
    return '{"text": "Қазақстан — тәуелсіз мемлекет"}'

ai.AI_PROVIDER, ai.GEMINI_API_KEY, ai._ask_gemini = "gemini", "x", fake_gemini
text = asyncio.run(ai.transcribe_audio(b"ogg", "audio/ogg", "kk"))
assert text == "Қазақстан — тәуелсіз мемлекет"
assert "по-казахски" in sent["parts"][1]["text"], sent["parts"]
assert "ә, ғ, қ, ң, ө, ұ, ү, һ, і" in sent["system"]
print("OK: ru/kk/en texts, set_lang en, kk voice hint")
