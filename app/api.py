"""API для веб-приложения. Использует те же функции, что и бот (services.py)."""
import asyncio
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl
from datetime import date

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import services as svc
from .config import (BASE_DIR, DEMO_LOGIN, DEMO_PASSWORD, DEV_LOGIN, PASSWORD_LOGIN, SECRET_KEY,
                     TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME, WEB_APP_URL)

app = FastAPI(title="ИИ-тренер к сессии")
WEB_DIR = BASE_DIR / "web"
COOKIE = "sid"


@app.on_event("startup")
def _startup():
    # Создаёт таблицы и добавляет новые столбцы, даже если сайт запущен без main.py
    from .db import init_db
    init_db()


# ---------- Сессия ----------

def _sign(user_id: int, version: int | None = None) -> str:
    """Cookie входа: «id.подпись». Подпись учитывает версию сессии пользователя (меняется при выходе).
    Для версии 0 подпись такая же, как раньше, — сохранённые входы продолжают работать."""
    if version is None:
        user = svc.get_user(user_id)
        version = (user.session_version or 0) if user else 0
    payload = str(user_id) if not version else f"{user_id}:{version}"
    sig = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{user_id}.{sig}"


HTTPS = WEB_APP_URL.startswith("https://")


def _login_response(user_id: int, redirect: bool = True):
    sid = _sign(user_id)
    resp = RedirectResponse("/", status_code=303) if redirect else JSONResponse({"ok": True, "sid": sid})
    # На https cookie SameSite=None: сайт может открываться внутри Telegram (Mini App во фрейме).
    resp.set_cookie(COOKIE, sid, max_age=30 * 24 * 3600, httponly=True,
                    samesite="none" if HTTPS else "lax", secure=HTTPS)
    return resp


def current_user_id(request: Request) -> int:
    # Cookie или заголовок X-Session (если браузер внутри Telegram не сохраняет cookie)
    raw = request.cookies.get(COOKIE, "") or request.headers.get("X-Session", "")
    uid, _, _ = raw.partition(".")
    user = svc.get_user(int(uid)) if uid.isdigit() else None
    if user and hmac.compare_digest(_sign(user.id, user.session_version or 0), raw):
        return user.id
    raise HTTPException(401, "Нужно войти")


@app.exception_handler(svc.UserError)
async def user_error_handler(_: Request, exc: svc.UserError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# ---------- Вход ----------

@app.get("/login")
def login_by_token(token: str):
    """Ссылка из бота (/web): одноразовый токен → cookie."""
    user_id = svc.consume_login_token(token)
    if not user_id:
        return RedirectResponse("/?error=expired", status_code=303)
    return _login_response(user_id)


class TelegramAuth(BaseModel):
    id: int
    auth_date: int
    hash: str
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None


@app.post("/api/auth/telegram")
def login_by_widget(data: TelegramAuth):
    """Проверка подписи Telegram Login Widget (core.telegram.org/widgets/login)."""
    if not TELEGRAM_BOT_TOKEN:
        raise HTTPException(400, "Бот не настроен")
    fields = {k: v for k, v in data.model_dump().items() if v is not None and k != "hash"}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hashlib.sha256(TELEGRAM_BOT_TOKEN.encode()).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, data.hash) or time.time() - data.auth_date > 86400:
        raise HTTPException(401, "Подпись Telegram не прошла проверку")
    name = " ".join(x for x in (data.first_name, data.last_name) if x)
    user = svc.get_or_create_user(data.id, name)
    return _login_response(user.id, redirect=False)


@app.post("/api/auth/dev")
def login_dev():
    if not DEV_LOGIN:
        raise HTTPException(404)
    user = svc.get_or_create_user(1, "Тестовый студент")
    return _login_response(user.id, redirect=False)


class WebAppAuth(BaseModel):
    init_data: str


def check_webapp_init_data(init_data: str, bot_token: str, max_age: int = 86400) -> dict | None:
    """Проверка подписи Telegram Mini App (core.telegram.org/bots/webapps#validating-data).
    Возвращает данные пользователя или None."""
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received = pairs.pop("hash", "")
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(expected, received):
        return None
    if time.time() - int(pairs.get("auth_date", "0") or 0) > max_age:
        return None
    try:
        user = json.loads(pairs.get("user", ""))
        int(user["id"])
    except (ValueError, KeyError, TypeError):
        return None
    return user


@app.post("/api/auth/webapp")
def login_by_webapp(data: WebAppAuth):
    """Вход без пароля, когда сайт открыт кнопкой внутри Telegram-бота."""
    if not TELEGRAM_BOT_TOKEN:
        raise HTTPException(400, "Бот не настроен")
    tg = check_webapp_init_data(data.init_data, TELEGRAM_BOT_TOKEN)
    if not tg:
        raise HTTPException(401, "Подпись Telegram не прошла проверку")
    name = " ".join(x for x in (tg.get("first_name"), tg.get("last_name")) if x)
    user = svc.get_or_create_user(int(tg["id"]), name)
    return _login_response(user.id, redirect=False)


class PasswordAuth(BaseModel):
    login: str
    password: str


@app.post("/api/auth/password")
async def login_by_password(data: PasswordAuth):
    """Тестовый вход для преподавателя (DEMO_LOGIN / DEMO_PASSWORD в настройках)."""
    if not PASSWORD_LOGIN:
        raise HTTPException(404)
    ok_login = hmac.compare_digest(data.login.strip().encode(), DEMO_LOGIN.encode())
    ok_pass = hmac.compare_digest(data.password.encode(), DEMO_PASSWORD.encode())
    if not (ok_login and ok_pass):
        await asyncio.sleep(1)  # замедляем подбор пароля
        raise HTTPException(401, "Неверный логин или пароль")
    from .demo import ensure_demo_user
    return _login_response(await ensure_demo_user(), redirect=False)


@app.post("/api/logout")
def logout(request: Request):
    try:
        svc.end_web_sessions(current_user_id(request))  # старые входы этого аккаунта перестают работать
    except HTTPException:
        pass  # уже не вошли — просто очищаем cookie
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, samesite="none" if HTTPS else "lax", secure=HTTPS)
    return resp


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    """Для мониторинга (UptimeRobot): каждые 5 минут держит сервер бодрствующим,
    а запрос к базе не даёт Supabase усыпить проект за неактивность."""
    from sqlalchemy import text
    from .db import engine
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"ok": False, "db": "error"}, status_code=503)
    return {"ok": True}


@app.get("/api/config")
def public_config():
    return {"bot_username": TELEGRAM_BOT_USERNAME, "dev_login": DEV_LOGIN, "password_login": PASSWORD_LOGIN}


# ---------- Данные ----------

@app.get("/api/me")
def me(uid: int = Depends(current_user_id)):
    u = svc.get_user(uid)
    return {"id": u.id, "name": u.name, "lang": u.lang, "current_subject_id": u.current_subject_id}


@app.get("/api/profile")
def profile(uid: int = Depends(current_user_id)):
    return svc.user_profile(uid)


class LangIn(BaseModel):
    lang: str


@app.post("/api/me/lang")
def set_lang(body: LangIn, uid: int = Depends(current_user_id)):
    svc.set_lang(uid, body.lang)
    return {"ok": True}


@app.get("/api/subjects")
def subjects(uid: int = Depends(current_user_id)):
    return [{"id": s.id, "title": s.title, "exam_date": s.exam_date.isoformat(),
             "exam_format": s.exam_format or "test",
             "days_left": (s.exam_date - date.today()).days} for s in svc.list_subjects(uid)]


class SubjectIn(BaseModel):
    title: str
    exam_date: date
    exam_format: str = "test"  # test | oral (устный зачёт)


@app.post("/api/subjects")
def create_subject(body: SubjectIn, uid: int = Depends(current_user_id)):
    s = svc.create_subject(uid, body.title, body.exam_date, body.exam_format)
    return {"id": s.id}


class FormatIn(BaseModel):
    exam_format: str


@app.post("/api/subjects/{subject_id}/format")
def set_format(subject_id: int, body: FormatIn, uid: int = Depends(current_user_id)):
    svc.set_exam_format(uid, subject_id, body.exam_format)
    return svc.subject_overview(uid, subject_id)


@app.get("/api/subjects/{subject_id}")
def subject(subject_id: int, uid: int = Depends(current_user_id)):
    svc.get_subject(uid, subject_id)
    svc.set_current_subject(uid, subject_id)  # в боте откроется тот же предмет
    return svc.subject_overview(uid, subject_id)


@app.delete("/api/subjects/{subject_id}")
def delete_subject(subject_id: int, uid: int = Depends(current_user_id)):
    svc.delete_subject(uid, subject_id)
    return {"ok": True}


@app.post("/api/subjects/{subject_id}/materials")
async def upload(subject_id: int, file: UploadFile = File(...), uid: int = Depends(current_user_id)):
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "Файл больше 20 МБ")
    topics = await svc.add_material(uid, subject_id, file.filename or "file", data)
    return {"added": [{"id": t.id, "title": t.title} for t in topics]}


@app.post("/api/subjects/{subject_id}/plan")
def build_plan(subject_id: int, uid: int = Depends(current_user_id)):
    svc.build_plan(uid, subject_id)
    return svc.subject_overview(uid, subject_id)


class QuizIn(BaseModel):
    kind: str = "daily"
    n: int | None = None  # количество вопросов (3–100, больше 20 — пачками по 20); по умолчанию 10, итоговый — 15


@app.post("/api/subjects/{subject_id}/quiz")
async def new_quiz(subject_id: int, body: QuizIn, uid: int = Depends(current_user_id)):
    if body.kind not in svc.QUIZ_KINDS:
        raise HTTPException(400, "Неизвестный тип теста")
    quiz = await svc.create_quiz(uid, subject_id, body.kind, body.n)
    titles = {t.id: t.title for t in svc.topics_of(subject_id)}
    return {"id": quiz.id, "kind": quiz.kind,
            "questions": [{"id": q.id, "kind": q.kind, "text": q.text, "options": q.options,
                           "topic": titles.get(q.topic_id, ""), "has_photo": q.has_photo}
                          for q in quiz.questions]}


@app.get("/api/quizzes/{quiz_id}")
def quiz_details(quiz_id: int, uid: int = Depends(current_user_id)):
    quiz = svc.get_quiz(uid, quiz_id)
    done = quiz.finished_at is not None

    def revealed(q) -> bool:
        # правильный ответ и пояснение показываем только после ответа на вопрос или после завершения теста,
        # иначе их можно прочитать через API ещё до ответа
        return done or (q.user_text is not None if q.kind == "open" else q.user_answer is not None)

    return {"id": quiz.id, "kind": quiz.kind, "score": quiz.score,
            "questions": [{"id": q.id, "kind": q.kind, "text": q.text, "options": q.options,
                           "correct": q.correct if revealed(q) else None,
                           "user_answer": q.user_answer, "user_text": q.user_text, "score": q.score,
                           "feedback": q.feedback,
                           "explanation": q.explanation if revealed(q) else "",
                           "has_photo": q.has_photo,
                           "source": svc.chunk_source(q.source_chunk_id) if revealed(q) else ""}
                          for q in quiz.questions]}


@app.get("/api/questions/{question_id}/image")
def test_question_image(question_id: int, uid: int = Depends(current_user_id)):
    """Фото вопроса теста — только для владельца теста."""
    data = svc.question_photo(uid, question_id)
    if data is None:
        raise HTTPException(404, "Фото не найдено")
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


class AnswerIn(BaseModel):
    answer: int


@app.post("/api/questions/{question_id}/answer")
def answer(question_id: int, body: AnswerIn, uid: int = Depends(current_user_id)):
    q = svc.answer_question(uid, question_id, body.answer)
    return {"correct": q.user_answer == q.correct, "correct_index": q.correct,
            "explanation": q.explanation, "source": svc.chunk_source(q.source_chunk_id)}


def _open_result(q, transcript: str | None = None) -> dict:
    return {"score": q.score, "feedback": q.feedback, "reference": q.explanation, "user_text": q.user_text,
            "transcript": transcript, "source": svc.chunk_source(q.source_chunk_id)}


class OpenAnswerIn(BaseModel):
    text: str


@app.post("/api/questions/{question_id}/open")
async def answer_open(question_id: int, body: OpenAnswerIn, uid: int = Depends(current_user_id)):
    """Открытый вопрос (устный зачёт): ответ текстом."""
    return _open_result(await svc.answer_open(uid, question_id, body.text, replace=True))


@app.post("/api/questions/{question_id}/voice")
async def answer_voice(question_id: int, file: UploadFile = File(...), uid: int = Depends(current_user_id)):
    """Открытый вопрос: голосовой ответ (запись с микрофона) → расшифровка → оценка."""
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "Запись слишком длинная — уложитесь в 5 минут")
    q, transcript = await svc.answer_voice(uid, question_id, data, file.content_type or "audio/wav")
    return _open_result(q, transcript)


@app.post("/api/quizzes/{quiz_id}/finish")
async def finish(quiz_id: int, uid: int = Depends(current_user_id)):
    await svc.grade_pending(uid, quiz_id)  # устные ответы — одной проверкой ИИ на весь тест
    before = svc.game_stats(uid)
    res = svc.finish_quiz(uid, quiz_id)
    after = svc.game_stats(uid)
    res["game"] = after
    res["earned"] = max(0, after["points"] - before["points"])
    res["level_up"] = after["level"] > before["level"]
    if res["open"]:  # разбор устных ответов: оценка, отзыв ИИ, эталон
        quiz = svc.get_quiz(uid, quiz_id)
        res["answers"] = [{"text": q.text, "user_text": q.user_text, "score": q.score, "feedback": q.feedback,
                           "reference": q.explanation, "source": svc.chunk_source(q.source_chunk_id)}
                          for q in quiz.questions if q.kind == "open"]
    return res


@app.get("/api/game")
def game(uid: int = Depends(current_user_id)):
    return svc.game_stats(uid)


@app.get("/api/images/{token}")
def question_image(token: str):
    """Фото вопроса по случайной ссылке без входа: так его открывает Quizizz при импорте файла."""
    data = svc.photo_by_token(token)
    if data is None:
        raise HTTPException(404, "Фото не найдено")
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


# ---------- Статика ----------

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")
