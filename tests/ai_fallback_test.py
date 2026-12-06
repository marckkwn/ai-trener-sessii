"""Экономия лимита ИИ: запасные модели Gemini, переход в Groq, без повторов при ошибке лимита,
пакетная проверка устных ответов. Сеть не нужна — клиент Gemini и Groq подменяются.

Запуск:  .venv\\Scripts\\python tests\\ai_fallback_test.py
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'f.db').as_posix()}"
os.environ["AI_PROVIDER"] = "gemini"
os.environ["GEMINI_API_KEY"] = "test-key"
os.environ["GEMINI_MODEL"] = "main-model"
os.environ["GEMINI_FALLBACK_MODELS"] = "backup-model,gemma-x"
os.environ["GROQ_API_KEY"] = "groq-test"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.genai import errors  # noqa: E402

from app import ai  # noqa: E402

calls: list[str] = []
LIMITED: set[str] = set()


class FakeResp:
    def __init__(self, text):
        self.text = text


class FakeModels:
    async def generate_content(self, model, contents, config):
        calls.append(model)
        if model in LIMITED:
            raise errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
        schema = json.dumps(config.response_json_schema)
        if "grades" in schema:
            return FakeResp(json.dumps({"grades": [{"n": 1, "score": 90, "feedback": "Хорошо"},
                                                   {"n": 2, "score": 150, "feedback": "Слишком"}]}))
        return FakeResp(json.dumps({"text": f"ответ от {model}"}))


class FakeClient:
    class aio:
        models = FakeModels()


ai._gemini = FakeClient()


async def main():
    # 1. Основная модель отвечает
    r = await ai._ask_json("s", ai._text("q"), ai._Transcript)
    assert r.text == "ответ от main-model" and calls == ["main-model"], calls

    # 2. У основной лимит → запасная; основная остывает и следующий запрос её не трогает
    calls.clear()
    LIMITED.add("main-model")
    r = await ai._ask_json("s", ai._text("q"), ai._Transcript)
    assert r.text == "ответ от backup-model" and calls == ["main-model", "backup-model"], calls
    calls.clear()
    await ai._ask_json("s", ai._text("q"), ai._Transcript)
    assert calls == ["backup-model"], calls

    # 3. Аудио не отправляется в Gemma; всё исчерпано → AILimitError (Groq для аудио — отдельный путь)
    calls.clear()
    LIMITED.update({"backup-model", "gemma-x"})
    ai._cooling.clear()
    audio = [{"type": "audio", "data": b"x", "mime": "audio/ogg"}, {"type": "text", "text": "q"}]
    try:
        await ai._ask_gemini("s", audio, ai._Transcript, "low")
        raise AssertionError("должен быть AILimitError")
    except ai.AILimitError:
        pass
    assert "gemma-x" not in calls, calls

    # 4. Текст: все модели Gemini исчерпаны → Groq
    async def fake_groq(system, parts, model_cls):
        return json.dumps({"text": "ответ от groq"})
    ai._ask_groq = fake_groq
    ai._cooling.clear()
    r = await ai._ask_json("s", ai._text("q"), ai._Transcript)
    assert r.text == "ответ от groq", r

    # 5. Голос: Gemini исчерпан → Groq Whisper
    seen = {}

    async def fake_whisper(data, mime, lang, question=""):
        seen["question"] = question
        return "Қазақстан тәуелсіз"
    ai._groq_transcribe = fake_whisper
    ai._cooling.clear()
    assert await ai.transcribe_audio(b"OggS", "audio/ogg", "kk", "Когда Казахстан стал независимым?") == "Қазақстан тәуелсіз"
    assert seen["question"] == "Когда Казахстан стал независимым?", seen  # вопрос — подсказка для терминов

    # 6. Пакетная проверка: один запрос на все ответы, оценка обрезается до 0..100, пустой ответ без ИИ
    LIMITED.clear()
    ai._cooling.clear()
    calls.clear()
    items = [{"question": "Q1", "reference": "R1", "lecture": "L", "answer": "A1"},
             {"question": "Q2", "reference": "R2", "lecture": "L", "answer": "A2"},
             {"question": "Q3", "reference": "R3", "lecture": "L", "answer": "  "}]
    grades = await ai.grade_open_answers(items, "ru")
    assert len(calls) == 1, calls
    assert [g.score for g in grades] == [90, 100, 0], grades

    # 7. Ошибку лимита (429) клиент не повторяет
    ai._gemini = None
    captured = {}
    import google.genai as genai_mod
    orig = genai_mod.Client

    class SpyClient:
        def __init__(self, api_key, http_options):
            captured["codes"] = http_options.retry_options.http_status_codes
            self.aio = FakeClient.aio
    genai_mod.Client = SpyClient
    try:
        await ai._ask_gemini("s", ai._text("q"), ai._Transcript, "low")
    finally:
        genai_mod.Client = orig
    assert 429 not in captured["codes"], captured

    print("OK: запасные модели, Groq, без повтора 429, пакетная проверка за 1 запрос")


asyncio.run(main())
