"""Telegram-бот ИИ-тренера (aiogram 3)."""
import asyncio
import html
import logging
from datetime import date, datetime

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from . import services as svc
from .config import REMINDER_HOUR, WEB_APP_URL
from .texts import t

log = logging.getLogger("bot")
router = Router()
LETTERS = "ABCD"
STATUS_ICON = {"good": "🟢", "ok": "🟡", "weak": "🔴", "new": "⚪"}


class NewSubject(StatesGroup):
    title = State()
    exam_date = State()


def _user(obj: Message | CallbackQuery):
    u = obj.from_user
    return svc.get_or_create_user(u.id, u.full_name or "")


def esc(s: str) -> str:
    return html.escape(s or "")


# Telegram открывает Mini App только по https — на сервере (Render) это так,
# а при локальном запуске (http://localhost) кнопка присылает ссылку для входа.
WEBAPP_OK = WEB_APP_URL.startswith("https://")


def _button(txt: str, data: str) -> InlineKeyboardButton:
    if data == "web" and WEBAPP_OK:
        return InlineKeyboardButton(text=txt, web_app=WebAppInfo(url=WEB_APP_URL + "/"))
    return InlineKeyboardButton(text=txt, callback_data=data)


def kb(*rows: list[tuple[str, str]]):
    b = InlineKeyboardBuilder()
    for row in rows:
        b.row(*[_button(txt, data) for txt, data in row])
    return b.as_markup()


async def send_error(msg: Message, lang: str, err: Exception):
    await msg.answer(t("error", lang, msg=esc(str(err))))


# ---------- Старт и язык ----------

@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    _user(msg)
    await msg.answer(t("choose_lang", "ru"), reply_markup=kb([("Русский", "lang:ru"), ("Қазақша", "lang:kk")]))


@router.message(Command("lang"))
async def cmd_lang(msg: Message):
    await msg.answer(t("choose_lang", "ru"), reply_markup=kb([("Русский", "lang:ru"), ("Қазақша", "lang:kk")]))


@router.callback_query(F.data.startswith("lang:"))
async def cb_lang(cb: CallbackQuery):
    user = _user(cb)
    lang = cb.data.split(":")[1]
    svc.set_lang(user.id, lang)
    await cb.answer()
    await cb.message.answer(t("welcome", lang), reply_markup=kb([(t("btn_web", lang), "web")]))


# ---------- Предметы ----------

@router.message(Command("new"))
async def cmd_new(msg: Message, state: FSMContext):
    user = _user(msg)
    await state.set_state(NewSubject.title)
    await msg.answer(t("ask_title", user.lang))


@router.message(NewSubject.title, F.text)
async def new_title(msg: Message, state: FSMContext):
    user = _user(msg)
    await state.update_data(title=msg.text.strip())
    await state.set_state(NewSubject.exam_date)
    await msg.answer(t("ask_date", user.lang))


@router.message(NewSubject.exam_date, F.text)
async def new_date(msg: Message, state: FSMContext):
    user = _user(msg)
    try:
        exam = datetime.strptime(msg.text.strip(), "%d.%m.%Y").date()
    except ValueError:
        await msg.answer(t("bad_date", user.lang))
        return
    data = await state.get_data()
    try:
        subj = svc.create_subject(user.id, data["title"], exam)
    except svc.UserError as e:
        await send_error(msg, user.lang, e)
        return
    await state.clear()
    await msg.answer(t("subject_created", user.lang, title=esc(subj.title), date=exam.strftime("%d.%m.%Y")))


@router.message(Command("subjects"))
async def cmd_subjects(msg: Message):
    user = _user(msg)
    subjects = svc.list_subjects(user.id)
    if not subjects:
        await msg.answer(t("subjects_none", user.lang))
        return
    rows = [[(("• " if s.id == user.current_subject_id else "") + f"{s.title} ({s.exam_date:%d.%m})",
              f"subj:{s.id}")] for s in subjects]
    await msg.answer(t("subjects_title", user.lang), reply_markup=kb(*rows))


@router.callback_query(F.data.startswith("subj:"))
async def cb_subject(cb: CallbackQuery):
    user = _user(cb)
    try:
        subj = svc.get_subject(user.id, int(cb.data.split(":")[1]))
    except svc.UserError as e:
        await cb.answer(str(e), show_alert=True)
        return
    svc.set_current_subject(user.id, subj.id)
    await cb.answer()
    await cb.message.answer(t("subject_selected", user.lang, title=esc(subj.title)))


# ---------- Загрузка материалов ----------

# Файлы одного студента обрабатываются по очереди: если прислать сразу 10 лекций,
# они не будут одновременно скачиваться и отправляться в ИИ.
_upload_locks: dict[int, asyncio.Lock] = {}


_albums: dict[str, dict] = {}


def collect_album(msg: Message, handler, *args):
    """Telegram присылает альбом (несколько фото сразу) отдельными сообщениями с общим media_group_id.
    Собираем их ~2 секунды и обрабатываем вместе: handler(список сообщений, *args)."""
    entry = _albums.setdefault(msg.media_group_id, {"msgs": [], "task": None})
    entry["msgs"].append(msg)
    if entry["task"]:
        entry["task"].cancel()

    async def fire(key=msg.media_group_id):
        await asyncio.sleep(2.0)
        done = _albums.pop(key, None)
        if done:
            await handler(sorted(done["msgs"], key=lambda m: m.message_id), *args)

    entry["task"] = asyncio.create_task(fire())


async def download_photos(bot: Bot, msgs: list[Message]) -> list[tuple[bytes, str]]:
    images = []
    for m in msgs:
        if m.photo:
            buf = await bot.download(m.photo[-1].file_id, timeout=120)
            images.append((buf.read(), "image/jpeg"))
    return images


def progress_updater(status: Message, lang: str, filename: str):
    """Сообщения о ходе распознавания в том же сообщении бота."""
    async def update(step: str):
        try:
            await status.edit_text(t("processing_step", lang, file=esc(filename), step=esc(step)))
        except Exception:
            pass
    return update


@router.message(F.document | F.photo)
async def on_file(msg: Message, bot: Bot):
    user = _user(msg)
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    if msg.photo and msg.media_group_id:
        collect_album(msg, process_upload, bot)
        return
    await process_upload([msg], bot)


async def process_upload(msgs: list[Message], bot: Bot):
    """Одна лекция: файл, одно фото или альбом фото (страницы конспекта по порядку)."""
    msg = msgs[0]
    user = _user(msg)
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    photos = [m for m in msgs if m.photo]
    if msg.document:
        filename = msg.document.file_name or "file"
        if (msg.document.file_size or 0) > 20 * 1024 * 1024:
            await msg.answer(t("error", user.lang, msg=t("too_big", user.lang, file=esc(filename))))
            return
    elif len(photos) > 1:
        filename = f"Фото конспекта, {len(photos)} стр. ({datetime.now():%d.%m %H:%M})"
    else:
        filename = f"Фото конспекта ({datetime.now():%d.%m %H:%M})"

    lock = _upload_locks.setdefault(user.id, asyncio.Lock())
    status = await msg.answer(t("queued" if lock.locked() else "processing", user.lang, file=esc(filename)))
    async with lock:
        if status.text and "⏳" in status.text:
            await status.edit_text(t("processing", user.lang, file=esc(filename)))
        await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
        progress = progress_updater(status, user.lang, filename)
        try:
            if msg.document:
                buf = await bot.download(msg.document.file_id, timeout=120)
                topics = await svc.add_material(user.id, subj.id, filename, buf.read(), progress=progress)
            else:
                images = await download_photos(bot, photos)
                topics = await svc.add_material(user.id, subj.id, filename, images=images, progress=progress)
        except svc.UserError as e:
            await status.edit_text(t("error", user.lang, msg=f"«{esc(filename)}»: {esc(str(e))}"))
            return
        except (asyncio.TimeoutError, TimeoutError):
            log.warning("download timeout: %s", filename)
            await status.edit_text(t("error", user.lang, msg=t("download_failed", user.lang, file=esc(filename))))
            return
        except Exception:
            log.exception("upload failed: %s", filename)
            await status.edit_text(t("error", user.lang, msg=t("upload_failed", user.lang, file=esc(filename))))
            return
    lines = [t("topics_found", user.lang, file=esc(filename), n=len(topics)), ""]
    lines += [f"{i}. {esc(tp.title)}" for i, tp in enumerate(topics[:30], 1)]
    lines += ["", t("more_files", user.lang)]
    await status.edit_text("\n".join(lines), reply_markup=kb([(t("btn_plan", user.lang), "plan:build")]))


# ---------- План ----------

def plan_text(user, subj) -> str:
    plan = svc.plan_of(subj.id)
    if not plan:
        return t("no_plan", user.lang)
    titles = {tp.id: tp.title for tp in svc.topics_of(subj.id)}
    lines = [t("plan_title", user.lang, title=esc(subj.title), date=f"{subj.exam_date:%d.%m.%Y}",
               days=(subj.exam_date - date.today()).days), ""]
    upcoming = [d for d in plan if d.day >= date.today()]
    for d in upcoming[:7]:
        mark = "✅" if d.done else "▫️"
        if d.kind == "final":
            body = t("plan_final", user.lang)
        else:
            body = "; ".join(esc(titles.get(i, "?")) for i in d.topic_ids)
            if d.review_topic_ids:
                body += f" + {t('plan_review', user.lang)}: " + "; ".join(
                    esc(titles.get(i, "?")) for i in d.review_topic_ids)
        lines.append(f"{mark} <b>{d.day:%d.%m}</b> — {body}")
    if len(upcoming) > 7:
        lines += ["", t("plan_more", user.lang, n=len(upcoming) - 7)]
    return "\n".join(lines)


@router.callback_query(F.data == "plan:build")
async def cb_plan(cb: CallbackQuery):
    user = _user(cb)
    subj = svc.current_subject(user.id)
    await cb.answer()
    if not subj:
        await cb.message.answer(t("no_subject", user.lang))
        return
    try:
        svc.build_plan(user.id, subj.id)
    except svc.UserError as e:
        await send_error(cb.message, user.lang, e)
        return
    await cb.message.answer(plan_text(user, subj), reply_markup=kb([(t("btn_test", user.lang), "quiz:daily")]))


@router.message(Command("plan"))
async def cmd_plan(msg: Message):
    user = _user(msg)
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    await msg.answer(plan_text(user, subj))


def today_text(user, subj) -> str:
    day = svc.today_day(subj.id)
    if not day:
        return t("today_none", user.lang)
    if day.kind == "final":
        return t("today_final", user.lang)
    topics = {tp.id: tp for tp in svc.topics_of(subj.id)}
    lines = [t("today_title", user.lang, title=esc(subj.title)), ""]
    for i in day.topic_ids:
        if i in topics:
            lines.append(f"• <b>{esc(topics[i].title)}</b>\n  {esc(topics[i].summary)}")
    if day.review_topic_ids:
        lines.append("")
        lines.append(t("plan_review", user.lang).capitalize() + ":")
        lines += [f"• {esc(topics[i].title)}" for i in day.review_topic_ids if i in topics]
    return "\n".join(lines)


@router.message(Command("today"))
async def cmd_today(msg: Message):
    user = _user(msg)
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    await msg.answer(today_text(user, subj), reply_markup=kb([(t("btn_test", user.lang), "quiz:daily")]))


# ---------- Тесты ----------

async def start_quiz(msg: Message, user, kind: str, bot: Bot):
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    status = await msg.answer(t("generating", user.lang))
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
    try:
        quiz = await svc.create_quiz(user.id, subj.id, kind)
    except svc.UserError as e:
        await status.edit_text(t("error", user.lang, msg=esc(str(e))))
        return
    except Exception:
        log.exception("quiz failed")
        await status.edit_text(t("error", user.lang, msg=t("quiz_failed", user.lang)))
        return
    await status.delete()
    await send_question(msg, user, quiz, 0)


async def send_question(msg: Message, user, quiz, index: int):
    q = quiz.questions[index]
    opts = "\n".join(f"{LETTERS[i]}) {esc(o)}" for i, o in enumerate(q.options))
    text = t("question", user.lang, i=index + 1, n=len(quiz.questions), text=esc(q.text)) + "\n\n" + opts
    await msg.answer(text, reply_markup=kb([(LETTERS[i], f"ans:{q.id}:{i}") for i in range(len(q.options))]))


@router.message(Command("test"))
async def cmd_test(msg: Message, bot: Bot):
    await start_quiz(msg, _user(msg), "daily", bot)


@router.message(Command("review"))
async def cmd_review(msg: Message, bot: Bot):
    await start_quiz(msg, _user(msg), "review", bot)


@router.message(Command("final"))
async def cmd_final(msg: Message, bot: Bot):
    await start_quiz(msg, _user(msg), "final", bot)


@router.callback_query(F.data.startswith("quiz:"))
async def cb_quiz(cb: CallbackQuery, bot: Bot):
    await cb.answer()
    await start_quiz(cb.message, _user(cb), cb.data.split(":")[1], bot)


@router.callback_query(F.data.startswith("ans:"))
async def cb_answer(cb: CallbackQuery):
    user = _user(cb)
    _, qid, choice = cb.data.split(":")
    try:
        q = svc.answer_question(user.id, int(qid), int(choice))
        quiz = svc.get_quiz(user.id, q.quiz_id)
    except svc.UserError as e:
        await cb.answer(str(e), show_alert=True)
        return
    await cb.answer()
    verdict = t("right", user.lang) if q.user_answer == q.correct else t(
        "wrong", user.lang, answer=f"{LETTERS[q.correct]}) {esc(q.options[q.correct])}")
    src = svc.chunk_source(q.source_chunk_id)
    extra = f"\n\n{verdict}\n{esc(q.explanation)}" + (f"\n<i>{t('source', user.lang, src=esc(src))}</i>" if src else "")
    try:
        await cb.message.edit_text(cb.message.html_text + extra, reply_markup=None)
    except Exception:
        await cb.message.answer(extra)

    nxt = next((i for i, qq in enumerate(quiz.questions) if qq.user_answer is None), None)
    if nxt is not None:
        await send_question(cb.message, user, quiz, nxt)
        return
    res = svc.finish_quiz(user.id, quiz.id)
    lines = [t("result", user.lang, c=res["correct"], t=res["total"]), ""]
    weak = [x for x in res["topics"] if x["weak"]]
    if weak:
        lines.append(t("weak_list", user.lang))
        lines += [f"🔴 {esc(x['title'])} ({x['correct']}/{x['total']})" for x in weak]
    else:
        lines.append(t("all_good", user.lang))
    buttons = [[(t("btn_web", user.lang), "web")]]
    if weak:
        buttons.insert(0, [(t("btn_review", user.lang), "quiz:review")])
    await cb.message.answer("\n".join(lines), reply_markup=kb(*buttons))


# ---------- Прогресс и веб ----------

@router.message(Command("progress"))
async def cmd_progress(msg: Message):
    user = _user(msg)
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    ov = svc.subject_overview(user.id, subj.id)
    lines = [t("progress_title", user.lang, title=esc(subj.title), r=ov["readiness"]), t("legend", user.lang), ""]
    lines += [f"{STATUS_ICON[tp['status']]} {esc(tp['title'])}" for tp in ov["topics"][:40]]
    await msg.answer("\n".join(lines), reply_markup=kb([(t("btn_web", user.lang), "web")]))


async def send_web_link(msg: Message, user):
    """Кнопка открывает сайт внутри Telegram с входом без пароля; ссылка — для обычного браузера."""
    token = svc.create_login_token(user.id)
    text = t("web_link", user.lang, url=f"{WEB_APP_URL}/login?token={token}")
    markup = kb([(t("btn_web", user.lang), "web")]) if WEBAPP_OK else None
    await msg.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.message(Command("web"))
async def cmd_web(msg: Message):
    await send_web_link(msg, _user(msg))


@router.callback_query(F.data == "web")
async def cb_web(cb: CallbackQuery):
    await cb.answer()
    await send_web_link(cb.message, _user(cb))


@router.message()
async def fallback(msg: Message):
    await msg.answer(t("unknown", _user(msg).lang))


# ---------- Ежедневные напоминания ----------

async def reminder_loop(bot: Bot):
    while True:
        try:
            if datetime.now().hour >= REMINDER_HOUR:
                for tg_id, lang, day, title in svc.due_reminders():
                    user = svc.get_or_create_user(tg_id)
                    subj = svc.get_subject(user.id, day.subject_id)
                    text = t("reminder", lang, title=esc(title)) + "\n\n" + today_text(user, subj)
                    try:
                        await bot.send_message(tg_id, text, reply_markup=kb([(t("btn_test", lang), "quiz:daily")]))
                    except Exception:
                        log.warning("cannot send reminder to %s", tg_id)
                    svc.mark_reminded(day.id)
        except Exception:
            log.exception("reminder loop error")
        await asyncio.sleep(60)


async def setup_commands(bot: Bot):
    """Меню команд в Telegram (кнопка «/» рядом с полем ввода)."""
    from aiogram.types import BotCommand
    cmds = [("new", "Новый предмет"), ("today", "Темы на сегодня"), ("test", "Тест дня"),
            ("plan", "План подготовки"), ("progress", "Готовность к экзамену"),
            ("review", "Повторить слабые темы"), ("final", "Итоговый тест"),
            ("quiz", "Викторина для Quizizz по темам"), ("import", "Свои вопросы в викторину"),
            ("quizzes", "Последняя викторина"), ("subjects", "Мои предметы"),
            ("web", "Открыть веб-приложение"), ("lang", "Язык / Тіл"), ("cancel", "Отмена")]
    try:
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in cmds])
    except Exception:
        log.warning("cannot set bot commands")
    # Кнопка «Сайт» слева от поля ввода: открывает веб-приложение прямо в Telegram
    from aiogram.types import MenuButtonCommands, MenuButtonWebApp
    try:
        if WEBAPP_OK:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                text="Сайт", web_app=WebAppInfo(url=WEB_APP_URL + "/")))
        else:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:
        log.warning("cannot set menu button")


def create_bot(token: str) -> tuple[Bot, Dispatcher]:
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    from .bot_quiz import router as quiz_router
    dp = Dispatcher()
    dp.include_router(quiz_router)  # первым: его состояния (импорт вопросов) важнее общих обработчиков
    dp.include_router(router)
    return bot, dp
