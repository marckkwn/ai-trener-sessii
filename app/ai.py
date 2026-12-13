"""Вся работа ИИ: распознавание фото, выделение тем, вопросы для тестов.

Провайдер выбирается в .env переменной AI_PROVIDER:
  claude — Claude API (основной вариант проекта);
  gemini — Gemini API с бесплатным лимитом (для разработки, пока нет баланса Claude);
  mock   — без ИИ и без интернета: шаблонные темы и вопросы, чтобы проверить бота и сайт.

Каждый запрос к модели возвращает JSON по заданной схеме (structured outputs),
поэтому ответ всегда можно разобрать и проверить кодом.
"""
import base64
import json
import random
import re
from typing import Any

from pydantic import BaseModel, Field, ValidationError

import logging
import time

from .config import (AI_PROVIDER, ANTHROPIC_API_KEY, CLAUDE_MODEL, GEMINI_API_KEY, GEMINI_FALLBACK_MODELS,
                     GEMINI_MODEL, GROQ_API_KEY, GROQ_MODEL, GROQ_STT_MODEL)
from .quiz_parse import strip_option_letter

log = logging.getLogger(__name__)

LANG_NAMES = {"ru": "русском", "kk": "казахском", "en": "английском"}


class AIError(Exception):
    """Ошибка, текст которой можно показать пользователю."""


class AILimitError(AIError):
    """Лимит запросов исчерпан (или сервис перегружен) — можно попробовать запасной вариант."""


def provider_name() -> str:
    return {"claude": f"Claude ({CLAUDE_MODEL})", "gemini": f"Gemini ({GEMINI_MODEL})",
            "mock": "тестовый режим без ИИ"}[AI_PROVIDER]


# Содержимое запроса описывается одинаково для всех провайдеров:
#   {"type": "text", "text": "..."}  или  {"type": "image", "data": b"...", "mime": "image/png"}

# ---------- Claude ----------

_claude = None


def _strict(schema: dict) -> dict:
    """Добавляет additionalProperties: false во все объекты схемы (нужно для structured outputs)."""
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            schema["additionalProperties"] = False
            schema["required"] = list(schema.get("properties", {}).keys())
        for v in schema.values():
            if isinstance(v, (dict, list)):
                _strict(v)
    elif isinstance(schema, list):
        for v in schema:
            _strict(v)
    return schema


async def _ask_claude(system: str, parts: list[dict], model_cls: type[BaseModel], effort: str) -> str:
    import anthropic
    global _claude
    if not ANTHROPIC_API_KEY:
        raise AIError("Не задан ANTHROPIC_API_KEY в файле .env — ИИ-функции недоступны.")
    if _claude is None:
        _claude = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
    def block(p: dict) -> dict:
        if p["type"] == "text":
            return {"type": "text", "text": p["text"]}
        b64 = base64.standard_b64encode(p["data"]).decode()
        if p["mime"] == "application/pdf":  # PDF Claude читает целиком: и текст, и сканы страниц
            return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}}
        return {"type": "image", "source": {"type": "base64", "media_type": p["mime"], "data": b64}}

    content = [block(p) for p in parts]
    try:
        response = await _claude.beta.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort, "format": {"type": "json_schema",
                                                        "schema": _strict(model_cls.model_json_schema())}},
            # Если модель откажется отвечать по соображениям безопасности,
            # API само повторит запрос на запасной модели.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise AIError("Неверный ANTHROPIC_API_KEY. Проверьте ключ в файле .env.")
    except anthropic.RateLimitError:
        raise AIError("Слишком много запросов к ИИ. Подождите минуту и попробуйте снова.")
    except anthropic.APIStatusError as e:
        if e.status_code == 400 and "credit" in str(e.message).lower():
            raise AIError("На балансе Claude API закончились деньги. Пополните баланс в console.anthropic.com.")
        raise AIError(f"Ошибка ИИ-сервиса ({e.status_code}). Попробуйте позже.")
    except anthropic.APIConnectionError:
        raise AIError("Нет связи с ИИ-сервисом. Проверьте интернет.")
    if response.stop_reason == "refusal":
        raise AIError("ИИ отказался обрабатывать этот материал.")
    if response.stop_reason == "max_tokens":
        raise AIError("Ответ ИИ получился слишком длинным. Попробуйте загрузить материал частями.")
    texts = [b.text for b in response.content if b.type == "text"]
    if not texts:
        raise AIError("ИИ вернул пустой ответ. Попробуйте ещё раз.")
    return texts[-1]


# ---------- Gemini ----------

_gemini = None


LIMIT_MSG = "Исчерпан бесплатный лимит ИИ. Подождите минуту (или до завтра) и попробуйте снова."
_COOLDOWN = 60          # столько секунд не трогаем модель, у которой кончился лимит
_cooling: dict[str, float] = {}   # модель → время, до которого её пропускаем


def _gemini_models(parts: list[dict]) -> list[str]:
    """Основная модель и запасные. Gemma не принимает аудио и PDF — для них её пропускаем."""
    media = any(p["type"] != "text" and p.get("mime", "").split("/")[0] in ("audio", "application") for p in parts)
    chain = [GEMINI_MODEL] + [m for m in GEMINI_FALLBACK_MODELS if m != GEMINI_MODEL]
    return [m for m in chain if not (media and m.startswith("gemma"))]


async def _ask_gemini(system: str, parts: list[dict], model_cls: type[BaseModel], effort: str) -> str:
    """Запрос к Gemini. Если у модели исчерпан лимит, она перегружена или недоступна — пробуем следующую."""
    from google import genai
    from google.genai import errors, types
    global _gemini
    if not GEMINI_API_KEY:
        raise AIError("Не задан GEMINI_API_KEY в файле .env — ИИ-функции недоступны.")
    if _gemini is None:
        # Таймаут 120 с и не больше 2 попыток. Ошибку лимита (429) не повторяем:
        # повтор ничего не даст и только сожжёт квоту — сразу переходим к запасной модели.
        _gemini = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(
            timeout=120_000, retry_options=types.HttpRetryOptions(attempts=2, http_status_codes=[408, 500, 502, 504])))
    contents = [types.Part.from_text(text=p["text"]) if p["type"] == "text"
                else types.Part.from_bytes(data=p["data"], mime_type=p["mime"]) for p in parts]
    now = time.monotonic()
    chain = _gemini_models(parts)
    ready = [m for m in chain if _cooling.get(m, 0) <= now] or chain[:1]
    for model in ready:
        try:
            response = await _gemini.aio.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_json_schema=model_cls.model_json_schema(),
                ),
            )
        except errors.ClientError as e:
            if e.code in (429, 404):  # лимит исчерпан / модель недоступна этому ключу
                _cooling[model] = time.monotonic() + (_COOLDOWN if e.code == 429 else 24 * 3600)
                log.warning("Gemini %s: %s, пробую следующую модель", model, e.code)
                continue
            if e.code in (400, 401, 403) and "key" in str(e).lower():
                raise AIError("Неверный GEMINI_API_KEY. Проверьте ключ в файле .env.")
            raise AIError(f"Ошибка ИИ-сервиса Gemini ({e.code}). Попробуйте позже.")
        except errors.ServerError as e:
            if e.code == 503:  # модель перегружена — следующая
                _cooling[model] = time.monotonic() + 20
                log.warning("Gemini %s перегружена, пробую следующую модель", model)
                continue
            if e.code == 504:
                raise AIError("Gemini не успел ответить. Попробуйте ещё раз или укажите более лёгкую модель в GEMINI_MODEL.")
            raise AIError("Сервис Gemini временно недоступен. Попробуйте позже.")
        except errors.APIError as e:
            raise AIError(f"Ошибка ИИ-сервиса Gemini: {e}")
        except OSError:
            raise AIError("Нет связи с ИИ-сервисом. Проверьте интернет.")
        if not response.text:
            raise AIError("ИИ вернул пустой ответ (возможно, сработал фильтр безопасности). Попробуйте ещё раз.")
        return response.text
    raise AILimitError(LIMIT_MSG)


# ---------- Groq (запасной провайдер) ----------

GROQ_URL = "https://api.groq.com/openai/v1"


async def _ask_groq(system: str, parts: list[dict], model_cls: type[BaseModel]) -> str:
    """Только текст. Groq не поддерживает нашу JSON-схему напрямую — передаём её в инструкции."""
    import httpx
    schema = json.dumps(model_cls.model_json_schema(), ensure_ascii=False)
    body = {
        "model": GROQ_MODEL,
        "messages": [{"role": "system", "content": f"{system}\n\nОтветь ТОЛЬКО JSON-объектом по этой JSON-схеме:\n{schema}"},
                     {"role": "user", "content": "\n\n".join(p["text"] for p in parts)}],
        "response_format": {"type": "json_object"},
        "temperature": 0.4,
    }
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{GROQ_URL}/chat/completions", json=body,
                             headers={"Authorization": f"Bearer {GROQ_API_KEY}"})
    except httpx.HTTPError:
        raise AIError("Нет связи с запасным ИИ-сервисом. Попробуйте позже.")
    if r.status_code == 429:
        raise AILimitError(LIMIT_MSG)
    if r.status_code >= 400:
        raise AIError(f"Ошибка запасного ИИ-сервиса ({r.status_code}). Попробуйте позже.")
    return r.json()["choices"][0]["message"]["content"]


async def _groq_transcribe(data: bytes, mime: str, lang: str, question: str = "") -> str:
    import httpx
    ext = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/wav": "wav",
           "audio/webm": "webm"}.get(mime.split(";")[0], "ogg")
    form = {"model": GROQ_STT_MODEL, "language": lang if lang in LANG_NAMES else "ru"}
    if question:
        form["prompt"] = question[:300]  # Whisper подстраивает написание терминов под подсказку
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{GROQ_URL}/audio/transcriptions",
                             headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                             data=form,
                             files={"file": (f"voice.{ext}", data, mime)})
    except httpx.HTTPError:
        raise AIError("Нет связи с запасным сервисом распознавания речи.")
    if r.status_code == 429:
        raise AILimitError(LIMIT_MSG)
    if r.status_code >= 400:
        raise AIError(f"Не удалось распознать голосовое ({r.status_code}). Напишите ответ текстом.")
    return (r.json().get("text") or "").strip()


async def _ask_json(system: str, parts: list[dict], model_cls: type[BaseModel], effort: str = "medium") -> Any:
    """Один запрос к выбранной модели с ответом строго в виде JSON по схеме model_cls.
    У Gemini кончился лимит на всех моделях — текстовый запрос уходит в Groq (если задан GROQ_API_KEY)."""
    if AI_PROVIDER == "gemini":
        try:
            raw = await _ask_gemini(system, parts, model_cls, effort)
        except AILimitError:
            if not (GROQ_API_KEY and all(p["type"] == "text" for p in parts)):
                raise
            log.warning("Лимит Gemini исчерпан на всех моделях — запрос уходит в Groq")
            raw = await _ask_groq(system, parts, model_cls)
    else:
        raw = await _ask_claude(system, parts, model_cls, effort)
    try:
        return model_cls.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError):
        raise AIError("Не удалось разобрать ответ ИИ. Попробуйте ещё раз.")


def _text(s: str) -> list[dict]:
    return [{"type": "text", "text": s}]


# ---------- 1. Распознавание фото конспекта ----------

class _Transcript(BaseModel):
    text: str = Field(description="Весь текст, по порядку, без пересказа")


OCR_SYSTEM = (
    "Ты точно переписываешь учебные материалы с фотографий и сканов: печатный текст, слайды, "
    "рукописные конспекты, таблицы. Пиши на том же языке, что в оригинале (казахский, русский, английский), "
    "не переводи и не пересказывай. Сохраняй переносы строк и пустые строки между абзацами, "
    "заголовки, определения, списки и формулы; таблицы передавай "
    "строками «ячейка | ячейка». Неразборчивое слово помечай [неразборчиво]. Ничего не добавляй от себя. "
    "Если учебного текста нет, верни пустую строку."
)


def _shrink_image(data: bytes, mime: str) -> tuple[bytes, str]:
    """Большие фото (снимки с телефона по 5–15 МБ) уменьшаем до ~2000 px — ИИ-сервисы ограничивают размер."""
    claude_ok = mime in ("image/jpeg", "image/png", "image/webp", "image/gif")
    if len(data) <= 3_500_000 and (claude_ok or AI_PROVIDER == "gemini"):
        return data, mime
    import io
    from PIL import Image, ImageOps
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception:
        raise AIError("Не удалось открыть изображение. Отправьте фото в формате JPG или PNG.")
    img.thumbnail((2200, 2200))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=88)
    return out.getvalue(), "image/jpeg"


async def transcribe_image(data: bytes, media_type: str) -> str:
    if AI_PROVIDER == "mock":
        raise AIError("В тестовом режиме без ИИ фото не распознаются. Отправьте файл PDF, DOCX, PPTX или TXT.")
    data, media_type = _shrink_image(data, media_type)
    parts = [{"type": "image", "data": data, "mime": media_type},
             {"type": "text", "text": "Перепиши весь учебный текст с этого фото конспекта, страницы или слайда."}]
    result = await _ask_json(OCR_SYSTEM, parts, _Transcript, "low")
    return result.text.strip()


async def transcribe_pdf(data: bytes, first_page: int, last_page: int) -> str:
    """Распознаёт отсканированные страницы PDF (data — PDF только из этих страниц)."""
    if AI_PROVIDER == "mock":
        raise AIError("В тестовом режиме без ИИ сканы PDF не распознаются — нужен ключ Gemini или Claude.")
    parts = [{"type": "file", "data": data, "mime": "application/pdf"},
             {"type": "text", "text": f"Это страницы {first_page}–{last_page} отсканированного учебного документа. "
                                      "Перепиши весь текст по порядку. Перед текстом каждой страницы "
                                      "ставь строку «Страница N» с её номером в документе."}]
    result = await _ask_json(OCR_SYSTEM, parts, _Transcript, "low")
    return result.text.strip()


# ---------- 2. Выделение тем из лекций ----------

class _TopicOut(BaseModel):
    title: str = Field(description="Короткое название темы, до 80 символов")
    summary: str = Field(description="1–2 предложения: что входит в тему")
    difficulty: int = Field(description="Сложность для студента: 1 — лёгкая, 2 — средняя, 3 — сложная")
    chunk_ids: list[int] = Field(description="Номера фрагментов, где объясняется эта тема")


class _TopicsOut(BaseModel):
    topics: list[_TopicOut]


TOPICS_SYSTEM = (
    "Ты методист, который помогает студенту готовиться к экзамену. "
    "Тебе дают материал курса, разбитый на пронумерованные фрагменты. "
    "Выдели темы, которые студент должен выучить к экзамену, в том порядке, в каком они идут в материале. "
    "Тема — это законченный кусок знаний, который можно проверить 3–5 вопросами "
    "(обычно 3–12 тем на одну лекцию). Не выдумывай темы, которых нет в материале. "
    "Для каждой темы укажи номера фрагментов, где она объясняется — только из переданных номеров. "
    "Пропускай служебные части: титульные слайды, списки литературы, организационную информацию."
)


def _mock_topics(chunks: list[tuple[int, str]]) -> list[_TopicOut]:
    """Без ИИ: каждые 2 фрагмента — тема, название — первые слова фрагмента."""
    topics = []
    for i in range(0, len(chunks), 2):
        group = chunks[i:i + 2]
        first_line = group[0][1].strip().split("\n")[0]
        title = " ".join(first_line.split()[:7])[:80] or f"Тема {i // 2 + 1}"
        topics.append(_TopicOut(title=title, summary="(тестовый режим) " + group[0][1][:120].replace("\n", " ") + "…",
                                difficulty=(i // 2) % 3 + 1, chunk_ids=[cid for cid, _ in group]))
    return topics


async def extract_topics(chunks: list[tuple[int, str]], lang: str, syllabus_hint: str = "") -> list[_TopicOut]:
    """chunks: список (id фрагмента, текст)."""
    if AI_PROVIDER == "mock":
        return _mock_topics(chunks)
    numbered = "\n\n".join(f"[фрагмент {cid}]\n{text}" for cid, text in chunks)
    prompt = (f"{syllabus_hint}\n\nМатериал курса:\n\n{numbered}\n\n"
              f"Названия и описания тем пиши на {LANG_NAMES.get(lang, 'русском')} языке.")
    result = await _ask_json(TOPICS_SYSTEM, _text(prompt), _TopicsOut, "medium")
    valid_ids = {cid for cid, _ in chunks}
    topics = []
    for t in result.topics:
        ids = [i for i in t.chunk_ids if i in valid_ids]
        if not ids or not t.title.strip():
            continue  # тема без опоры на материал — отбрасываем
        t.chunk_ids = ids
        t.difficulty = min(3, max(1, t.difficulty))
        topics.append(t)
    if not topics:
        raise AIError("ИИ не нашёл в материале учебных тем. Проверьте, что файл содержит текст лекции.")
    return topics


# ---------- 4. Разбор готовых вопросов пользователя ----------

class _ParsedQ(BaseModel):
    question: str
    options: list[str] = Field(description="Варианты ответа в исходном порядке, 2–5 штук")
    correct_index: int = Field(description="Номер правильного варианта, с 0")
    explanation: str = Field(description="Пояснение, если оно есть в тексте, иначе пустая строка")
    page: int = Field(default=0, description="Номер картинки или страницы для вопроса: N из метки «[картинка N]» "
                                             "в тексте вопроса или из пометки «Страница N»; 0, если их нет")


class _ParsedOut(BaseModel):
    questions: list[_ParsedQ]


PARSE_SYSTEM = (
    "Ты переносишь готовые тестовые вопросы преподавателя в структурированный вид. "
    "Извлеки КАЖДЫЙ вопрос с вариантами ответа и отметь правильный вариант так, как он указан в тексте "
    "(звёздочка, плюс, жирный шрифт, строка «Ответ: …», ключ ответов в конце и т.п.). "
    "Не придумывай вопросы, варианты или правильные ответы и не исправляй формулировки. "
    "Если для вопроса в тексте нет правильного ответа или вариантов, пропусти его. "
    "Если перед частями текста стоят пометки «Страница N», укажи в поле page номер страницы, где напечатан вопрос. "
    "Метки «[картинка N]» обозначают картинки на месте в документе: если картинка относится к вопросу "
    "(стоит рядом с его текстом или в нём упомянута), укажи в поле page её номер N."
)


async def parse_questions(text: str) -> list:
    """Готовые вопросы с ответами в любом формате → список вопросов.
    В режиме mock (или если ИИ ничего не нашёл) работает простой разборщик quiz_parse."""
    from .quiz_parse import MARK_IMG_RE, ParsedQuestion, parse_simple

    def clean(items: list) -> list:
        for q in items:  # метки «[картинка N]» нужны только для связи с картинкой, в тексте вопроса их не показываем
            q.question = MARK_IMG_RE.sub("", q.question).strip()
        return items

    simple = parse_simple(text)
    if AI_PROVIDER == "mock":
        return clean(simple)
    try:
        result = await _ask_json(PARSE_SYSTEM, _text(f"Текст с вопросами:\n\n{text}"), _ParsedOut, "low")
    except AIError:
        if simple:
            return clean(simple)
        raise
    parsed = [ParsedQuestion(q.question.strip(), [strip_option_letter(o) for o in q.options], q.correct_index, q.explanation,
                             page=max(0, q.page))
              for q in result.questions
              if 2 <= len(q.options) <= 5 and 0 <= q.correct_index < len(q.options) and q.question.strip()]
    return clean(parsed if len(parsed) >= len(simple) else simple)


# ---------- 3. Вопросы для теста ----------

class _QuestionOut(BaseModel):
    topic_id: int = Field(description="id темы, к которой относится вопрос")
    question: str
    options: list[str] = Field(description="Ровно 4 варианта ответа")
    correct_index: int = Field(description="Номер правильного варианта: 0, 1, 2 или 3")
    explanation: str = Field(description="Почему этот ответ верный, 1–3 предложения, опираясь на фрагмент")
    source_chunk_id: int = Field(description="Номер фрагмента, из которого взят вопрос")


class _QuizOut(BaseModel):
    questions: list[_QuestionOut]


QUIZ_SYSTEM = (
    "Ты преподаватель, который составляет тест для самопроверки перед экзаменом. "
    "Составляй вопросы ТОЛЬКО по переданным фрагментам лекций: всё, что нужно для ответа, "
    "должно быть в этих фрагментах. Не используй знания вне материала. "
    "Каждый вопрос — с 4 вариантами ответа, ровно один верный, неверные варианты правдоподобны. "
    "Проверяй понимание, а не память на мелкие детали: определения, причины, сравнения, применение. "
    "Не повторяй вопросы и не делай подсказок в формулировке. Распредели вопросы между темами поровну."
)


def _mock_questions(topics: list[dict], chunks: dict[int, str], n: int,
                    topic_chunks: dict[int, list[int]]) -> list[_QuestionOut]:
    """Без ИИ: вопрос «вставьте пропущенное слово» по предложению из лекции."""
    words = sorted({w for txt in chunks.values() for w in re.findall(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]{6,}", txt)})
    rnd = random.Random(n)
    out = []
    for k in range(n):
        tp = topics[k % len(topics)]
        cids = [c for c in topic_chunks.get(tp["id"], []) if c in chunks] or list(chunks)
        cid = cids[k % len(cids)]
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", chunks[cid]) if len(s.split()) >= 5]
        sent = sentences[k % len(sentences)] if sentences else chunks[cid][:200]
        candidates = re.findall(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]{6,}", sent)
        # второй круг по тем же предложениям спрашивает о другом слове, а не повторяет тот же вопрос
        round_no = k // len(sentences) if sentences else 0
        answer = candidates[(k + round_no) % len(candidates)] if candidates else (words[0] if words else "ответ")
        wrong = [w for w in words if w.lower() != answer.lower()]
        rnd.shuffle(wrong)
        options = (wrong[:3] + ["вариант"] * 3)[:3] + [answer]
        rnd.shuffle(options)
        out.append(_QuestionOut(
            topic_id=tp["id"], question="(тестовый режим) Вставьте пропущенное слово: «"
            + sent.replace(answer, "_____", 1)[:300] + "»",
            options=options, correct_index=options.index(answer),
            explanation=f"В лекции: «{sent[:200]}»", source_chunk_id=cid))
    return out


def _avoid_txt(avoid: list[str] | None) -> str:
    if not avoid:
        return ""
    lines = "\n".join(f"- {q[:200]}" for q in avoid[-40:])
    return f"\n\nЭти вопросы студент уже проходил — не повторяй их и не перефразируй, спроси о другом:\n{lines}"


async def _generate_questions_once(topics: list[dict], chunks: dict[int, str], n_questions: int,
                                   lang: str, topic_chunks: dict[int, list[int]] | None = None,
                                   avoid: list[str] | None = None) -> list[_QuestionOut]:
    """Один запрос к ИИ (до BATCH вопросов). topics: [{id, title}], chunks: {id фрагмента: текст}.
    avoid — тексты уже заданных вопросов (для «Пройти ещё»)."""
    if AI_PROVIDER == "mock":
        return _mock_questions(topics, chunks, n_questions + len(avoid or []), topic_chunks or {})[-n_questions:]
    topics_txt = "\n".join(f"- id {t['id']}: {t['title']}" for t in topics)
    chunks_txt = "\n\n".join(f"[фрагмент {cid}]\n{text}" for cid, text in chunks.items())
    prompt = (f"Темы теста:\n{topics_txt}\n\nФрагменты лекций:\n\n{chunks_txt}{_avoid_txt(avoid)}\n\n"
              f"Составь {n_questions} вопросов. Пиши на {LANG_NAMES.get(lang, 'русском')} языке.")
    result = await _ask_json(QUIZ_SYSTEM, _text(prompt), _QuizOut, "medium")
    topic_ids = {t["id"] for t in topics}
    good = []
    for q in result.questions:
        q.options = [strip_option_letter(o) for o in q.options]  # буквы у вариантов ставит бот сам
        if (len(q.options) == 4 and 0 <= q.correct_index < 4 and q.topic_id in topic_ids
                and q.question.strip()):
            if q.source_chunk_id not in chunks:
                q.source_chunk_id = None
            # Модели часто ставят верный ответ первым — перемешиваем варианты.
            right = q.options[q.correct_index]
            random.shuffle(q.options)
            q.correct_index = q.options.index(right)
            good.append(q)
    if not good:
        raise AIError("ИИ не смог составить вопросы по этим темам. Попробуйте ещё раз.")
    return good[:n_questions]


# ---------- 5. Устный зачёт: открытые вопросы, оценка ответа, расшифровка голоса ----------

class _OpenQOut(BaseModel):
    topic_id: int = Field(description="id темы, к которой относится вопрос")
    question: str = Field(description="Открытый вопрос, как его задал бы преподаватель на устном зачёте")
    reference_answer: str = Field(description="Эталонный ответ: ключевые пункты, которые должен назвать студент, "
                                              "2–5 предложений, строго по фрагменту")
    source_chunk_id: int = Field(description="Номер фрагмента, из которого взят вопрос")


class _OpenQuizOut(BaseModel):
    questions: list[_OpenQOut]


OPEN_QUIZ_SYSTEM = (
    "Ты преподаватель, который принимает устный зачёт. Составь открытые вопросы (без вариантов ответа) "
    "ТОЛЬКО по переданным фрагментам лекций: ответ на каждый вопрос должен быть в этих фрагментах. "
    "Спрашивай так, как спрашивают на зачёте: «Объясните…», «Чем отличается…», «Назовите и опишите…», "
    "«Приведите пример…». На вопрос можно ответить устно за 1–2 минуты. "
    "К каждому вопросу дай эталонный ответ — ключевые пункты из лекции. "
    "Не повторяй вопросы. Распредели вопросы между темами поровну."
)


class _GradeOut(BaseModel):
    score: int = Field(description="Оценка ответа от 0 до 100: насколько полно и верно раскрыты ключевые пункты")
    feedback: str = Field(description="2–4 предложения студенту: что сказано верно, что упущено или неверно")


GRADE_SYSTEM = (
    "Ты доброжелательный, но честный преподаватель на устном зачёте. Оцени ответ студента на открытый вопрос, "
    "сверяясь с эталонным ответом и фрагментом лекции. Ответ мог быть надиктован голосом и расшифрован "
    "автоматически: не снижай оценку за оговорки, слова-паразиты, ошибки распознавания и стиль речи — "
    "оценивай только содержание. Свои слова студента засчитывай, если смысл верный. "
    "100 — раскрыты все ключевые пункты без ошибок; 70–90 — основное верно, есть упущения; "
    "40–60 — частично; 1–30 — в основном неверно; 0 — нет ответа по существу. "
    "В отзыве обращайся к студенту на «вы»."
)


def _mock_open_questions(topics: list[dict], chunks: dict[int, str], n: int,
                         topic_chunks: dict[int, list[int]]) -> list[_OpenQOut]:
    out = []
    for k in range(n):
        tp = topics[k % len(topics)]
        cids = [c for c in topic_chunks.get(tp["id"], []) if c in chunks] or list(chunks)
        cid = cids[k % len(cids)]
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", chunks[cid]) if len(s.split()) >= 5]
        sent = sentences[k % len(sentences)] if sentences else chunks[cid][:300]
        out.append(_OpenQOut(topic_id=tp["id"], question=f"(тестовый режим) Расскажите по теме «{tp['title']}»: "
                             f"что говорится в лекции об этом? (вопрос {k + 1})",
                             reference_answer=sent[:400], source_chunk_id=cid))
    return out


async def _generate_open_questions_once(topics: list[dict], chunks: dict[int, str], n_questions: int, lang: str,
                                        topic_chunks: dict[int, list[int]] | None = None,
                                        avoid: list[str] | None = None) -> list[_OpenQOut]:
    if AI_PROVIDER == "mock":
        return _mock_open_questions(topics, chunks, n_questions + len(avoid or []), topic_chunks or {})[-n_questions:]
    topics_txt = "\n".join(f"- id {t['id']}: {t['title']}" for t in topics)
    chunks_txt = "\n\n".join(f"[фрагмент {cid}]\n{text}" for cid, text in chunks.items())
    prompt = (f"Темы зачёта:\n{topics_txt}\n\nФрагменты лекций:\n\n{chunks_txt}{_avoid_txt(avoid)}\n\n"
              f"Составь {n_questions} открытых вопросов. Пиши на {LANG_NAMES.get(lang, 'русском')} языке.")
    result = await _ask_json(OPEN_QUIZ_SYSTEM, _text(prompt), _OpenQuizOut, "medium")
    topic_ids = {t["id"] for t in topics}
    good = []
    for q in result.questions:
        if q.topic_id in topic_ids and q.question.strip() and q.reference_answer.strip():
            if q.source_chunk_id not in chunks:
                q.source_chunk_id = None
            good.append(q)
    if not good:
        raise AIError("ИИ не смог составить вопросы по этим темам. Попробуйте ещё раз.")
    return good[:n_questions]


# Большой тест составляется пачками: в один ответ ИИ надёжно помещается около 20 вопросов.
BATCH = 20


async def _in_batches(once, topics, chunks, n_questions, lang, topic_chunks, avoid):
    """Вызывает генератор пачками по BATCH, передавая уже составленные вопросы в avoid, чтобы не было повторов.
    Если ИИ сломался на второй и следующих пачках — возвращает то, что успели составить."""
    out: list = []
    avoid = list(avoid or [])
    empty_rounds = 0
    rounds_left = -(-n_questions // BATCH) + 2  # если ИИ присылает меньше, чем просили, — не больше 2 лишних запросов
    while len(out) < n_questions and empty_rounds < 2 and rounds_left > 0:
        rounds_left -= 1
        need = min(BATCH, n_questions - len(out))
        try:
            got = await once(topics, chunks, need, lang, topic_chunks=topic_chunks, avoid=avoid)
        except AIError:
            if not out:
                raise
            log.warning("пачка вопросов не составлена — отдаём %s из %s", len(out), n_questions)
            break
        seen = {q.question.strip().lower() for q in out} | {a.strip().lower() for a in avoid}
        fresh = [q for q in got if q.question.strip().lower() not in seen]
        empty_rounds = 0 if fresh else empty_rounds + 1
        out += fresh
        avoid += [q.question for q in fresh]
    return out[:n_questions]


async def generate_questions(topics: list[dict], chunks: dict[int, str], n_questions: int,
                             lang: str, topic_chunks: dict[int, list[int]] | None = None,
                             avoid: list[str] | None = None) -> list[_QuestionOut]:
    """Вопросы с 4 вариантами; больше BATCH — несколькими запросами."""
    return await _in_batches(_generate_questions_once, topics, chunks, n_questions, lang, topic_chunks, avoid)


async def generate_open_questions(topics: list[dict], chunks: dict[int, str], n_questions: int, lang: str,
                                  topic_chunks: dict[int, list[int]] | None = None,
                                  avoid: list[str] | None = None) -> list[_OpenQOut]:
    """Открытые вопросы устного зачёта; больше BATCH — несколькими запросами."""
    return await _in_batches(_generate_open_questions_once, topics, chunks, n_questions, lang, topic_chunks, avoid)


def _mock_grade(reference: str, answer: str) -> _GradeOut:
    """Без ИИ: доля слов эталона (от 5 букв), встретившихся в ответе."""
    norm = lambda s: {w.lower()[:6] for w in re.findall(r"\w{5,}", s)}
    ref, ans = norm(reference), norm(answer)
    score = round(100 * len(ref & ans) / len(ref)) if ref else 0
    return _GradeOut(score=min(100, score), feedback="(тестовый режим) Оценка по совпадению ключевых слов с лекцией.")


class _GradeItem(BaseModel):
    n: int = Field(description="Номер ответа из запроса")
    score: int = Field(description="Оценка ответа от 0 до 100: насколько полно и верно раскрыты ключевые пункты")
    feedback: str = Field(description="2–4 предложения студенту: что сказано верно, что упущено или неверно")


class _BatchGradeOut(BaseModel):
    grades: list[_GradeItem]


async def grade_open_answers(items: list[dict], lang: str) -> list[_GradeOut]:
    """Все ответы устного теста — ОДНИМ запросом к ИИ (экономит бесплатный лимит).
    items: [{question, reference, lecture, answer}]. Возвращает оценки в том же порядке.
    Больше BATCH ответов — несколькими запросами по BATCH, чтобы ответ ИИ не обрезался."""
    if len(items) > BATCH:
        res: list[_GradeOut] = []
        for k in range(0, len(items), BATCH):
            res += await grade_open_answers(items[k:k + BATCH], lang)
        return res
    out: list[_GradeOut | None] = [None] * len(items)
    todo = []
    for i, it in enumerate(items):
        if not (it["answer"] or "").strip():
            out[i] = _GradeOut(score=0, feedback="Ответ пустой.")
        elif AI_PROVIDER == "mock":
            out[i] = _mock_grade(it["reference"], it["answer"])
        else:
            todo.append(i)
    if todo:
        lecture_budget = max(1500, 30000 // len(todo))  # общий объём запроса не раздуваем
        blocks = "\n\n".join(
            f"=== Ответ {i + 1} ===\nВопрос: {items[i]['question']}\n\nЭталонный ответ: {items[i]['reference']}\n\n"
            f"Фрагмент лекции:\n{(items[i]['lecture'] or '')[:lecture_budget]}\n\n"
            f"Ответ студента:\n{items[i]['answer'][:4000]}" for i in todo)
        prompt = (f"Оцени каждый из {len(todo)} ответов отдельно, по своему вопросу. "
                  f"В поле n укажи номер ответа.\n\n{blocks}\n\n"
                  f"Отзывы пиши на {LANG_NAMES.get(lang, 'русском')} языке.")
        result = await _ask_json(GRADE_SYSTEM, _text(prompt), _BatchGradeOut, "low")
        by_n = {g.n: g for g in result.grades}
        for i in todo:
            g = by_n.get(i + 1)
            if g is None:
                raise AIError("ИИ проверил не все ответы. Нажмите «Завершить» ещё раз.")
            out[i] = _GradeOut(score=min(100, max(0, g.score)), feedback=g.feedback)
    return out


TRANSCRIBE_SYSTEM = (
    "Ты точно расшифровываешь голосовые ответы студентов на зачёте. Студенты говорят по-русски, "
    "по-казахски или по-английски, часто смешивая казахский с русскими терминами. "
    "Запиши речь дословно на том языке, на котором говорят: не переводи и не исправляй смысл. "
    "Казахскую речь пиши казахской кириллицей с буквами ә, ғ, қ, ң, ө, ұ, ү, һ, і "
    "(например «қазақ», «ғылым», «өнер», «үй»), а не русскими буквами и не латиницей. "
    "Русские термины внутри казахской речи оставляй по-русски. "
    "Убери только явные слова-паразиты («э-э», «ну», «яғни-и»). Если речи нет, верни пустую строку."
)

# Подсказка о языке, на котором студент скорее всего говорит (по языку в настройках)
TRANSCRIBE_HINT = {
    "ru": "Студент скорее всего говорит по-русски.",
    "kk": "Студент скорее всего говорит по-казахски (возможны русские термины). "
          "Не путай казахскую речь с русской и не переводи её.",
    "en": "Студент скорее всего говорит по-английски.",
}


async def transcribe_audio(data: bytes, mime: str, lang: str = "ru", question: str = "") -> str:
    """Голосовое сообщение → текст. Claude не принимает аудио, поэтому расшифровывает Gemini
    (нужен GEMINI_API_KEY, даже если основной провайдер — Claude).
    question — текст вопроса: по нему ИИ узнаёт термины, которые студент произносит в ответе."""
    if AI_PROVIDER == "mock":
        raise AIError("В тестовом режиме без ИИ голосовые не распознаются — напишите ответ текстом.")
    if not GEMINI_API_KEY and not GROQ_API_KEY:
        raise AIError("Для голосовых ответов нужен GEMINI_API_KEY в файле .env. Пока напишите ответ текстом.")
    if len(data) > 15 * 1024 * 1024:
        raise AIError("Голосовое слишком длинное. Уложитесь в 5 минут.")
    question = (question or "").strip()[:600]
    if not GEMINI_API_KEY:
        return await _groq_transcribe(data, mime, lang, question)
    ctx = (f"Студент отвечает на вопрос: «{question}». Термины и имена из вопроса, если студент их произносит, "
           f"записывай так же, как в вопросе. Но записывай то, что он сказал, а не правильный ответ. ") if question else ""
    parts = [{"type": "audio", "data": data, "mime": mime},
             {"type": "text", "text": f"{TRANSCRIBE_HINT.get(lang, '')} {ctx}Расшифруй это голосовое сообщение.".strip()}]
    try:
        raw = await _ask_gemini(TRANSCRIBE_SYSTEM, parts, _Transcript, "low")
    except AILimitError:
        if not GROQ_API_KEY:
            raise
        log.warning("Лимит Gemini исчерпан — голосовое расшифровывает Groq Whisper")
        return await _groq_transcribe(data, mime, lang, question)
    try:
        return _Transcript.model_validate(json.loads(raw)).text.strip()
    except (json.JSONDecodeError, ValidationError):
        raise AIError("Не удалось распознать голосовое. Попробуйте ещё раз или напишите текстом.")
