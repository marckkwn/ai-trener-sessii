"""Настройки приложения. Значения берутся из файла .env (см. .env.example)."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name: str, default: str = "") -> str:
    """Значение из .env; пустая строка (например, `GEMINI_MODEL=`) считается «не задано»."""
    value = (os.getenv(name) or "").strip()
    return value or default


TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
GEMINI_API_KEY = env("GEMINI_API_KEY")

# Модели, которые выполняют работу ИИ.
CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-opus-5-5")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Запасные модели Gemini: у каждой свой бесплатный лимит. Когда у основной лимит исчерпан
# (или она перегружена), запрос уходит к следующей по списку.
GEMINI_FALLBACK_MODELS = [m.strip() for m in env(
    "GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite,gemini-3.5-flash,gemma-4-26b-a4b-it,gemma-4-31b-it"
).split(",") if m.strip()]

# Groq — запасной бесплатный провайдер (console.groq.com): текст и распознавание речи (Whisper).
# Включается, только если задан ключ; используется, когда у всех моделей Gemini лимит исчерпан.
GROQ_API_KEY = env("GROQ_API_KEY")
GROQ_MODEL = env("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_STT_MODEL = env("GROQ_STT_MODEL", "whisper-large-v3")

# Провайдер ИИ: claude | gemini | mock. Если не указан — выбирается по тому,
# какой ключ задан (сначала Claude, потом Gemini), иначе тестовый режим без ИИ.
AI_PROVIDER = env("AI_PROVIDER").lower()
if AI_PROVIDER not in ("claude", "gemini", "mock"):
    AI_PROVIDER = "claude" if ANTHROPIC_API_KEY else "gemini" if GEMINI_API_KEY else "mock"

# База данных: по умолчанию локальный файл SQLite.
# Для общего сервера укажите строку PostgreSQL (например, из Supabase).
DATABASE_URL = env("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'trainer.db').as_posix()}")
# Supabase и Render дают строку вида postgresql://… — указываем драйвер psycopg 3.
for _prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(_prefix):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(_prefix):]

# Адрес веб-приложения: бот вставляет его в ссылки для входа.
# На Render, если WEB_APP_URL не задан, берётся адрес сервиса (RENDER_EXTERNAL_URL).
WEB_APP_URL = env("WEB_APP_URL", env("RENDER_EXTERNAL_URL", "http://localhost:8000")).rstrip("/")
PORT = int(env("PORT", "8000"))

# Ключ для подписи cookie входа. Если не задан, создаётся при каждом запуске
# (тогда после перезапуска сервера нужно войти заново).
SECRET_KEY = env("SECRET_KEY") or secrets.token_hex(32)

# Имя бота без @ — нужно для кнопки «Войти через Telegram» на сайте.
TELEGRAM_BOT_USERNAME = env("TELEGRAM_BOT_USERNAME").lstrip("@")

# DEV_LOGIN=1 включает на сайте вход без Telegram (тестовый пользователь).
# Только для проверки на своём компьютере — на настоящем сервере не включайте.
DEV_LOGIN = env("DEV_LOGIN", "0") == "1"

# Тестовый вход по логину и паролю (для преподавателя, без Telegram).
# Если оба значения заданы, на сайте появляется форма входа; у тестового
# аккаунта автоматически создаётся демо-предмет с загруженной лекцией.
DEMO_LOGIN = env("DEMO_LOGIN")
DEMO_PASSWORD = env("DEMO_PASSWORD")
PASSWORD_LOGIN = bool(DEMO_LOGIN and DEMO_PASSWORD)

# Час (по местному времени сервера), когда бот присылает темы дня.
REMINDER_HOUR = int(env("REMINDER_HOUR", "9"))

# Ограничение размера одного материала (символов текста), чтобы не отправлять
# в модель огромные файлы целиком.
MAX_MATERIAL_CHARS = int(env("MAX_MATERIAL_CHARS", "300000"))

(BASE_DIR / "data").mkdir(exist_ok=True)
