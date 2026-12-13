"""Telegram-бот ИИ-тренера (aiogram 3)."""
import asyncio
import html
import logging
import time
from datetime import date, datetime
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatAction, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, Message, TelegramObject, WebAppInfo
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
    exam_format = State()


class EditSubject(StatesGroup):
    """Ждём новое название или новую дату экзамена для выбранного предмета."""
    title = State()
    exam_date = State()


class OpenAnswer(StatesGroup):
    """Ждём ответ на открытый вопрос устного зачёта — текстом или голосовым."""
    wait = State()


# Через сколько секунд без ответа вопрос устного зачёта считается брошенным (текст не запишется как ответ)
OPEN_ANSWER_TTL = 2 * 3600


class ClearWaitingOnCommand(BaseMiddleware):
    """Любая команда (/plan, /test…) отменяет ожидание ответа или ввода, начатое раньше.
    Иначе обычный текст после команды мог бы сохраниться как ответ на старый вопрос или как новое название."""

    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        text = getattr(event, "text", None) or ""
        state: FSMContext | None = data.get("state")
        if state and text.startswith("/") and not text.startswith("/cancel") and await state.get_state():
            await state.clear()
        return await handler(event, data)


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
    await msg.answer(t("choose_lang", "ru"), reply_markup=lang_kb())


def lang_kb():
    return kb([("Русский", "lang:ru"), ("Қазақша", "lang:kk"), ("English", "lang:en")])


@router.message(Command("lang"))
async def cmd_lang(msg: Message):
    await msg.answer(t("choose_lang", "ru"), reply_markup=lang_kb())


@router.callback_query(F.data.startswith("lang:"))
async def cb_lang(cb: CallbackQuery):
    user = _user(cb)
    lang = cb.data.split(":")[1]
    if lang not in svc.LANGS:
        lang = "ru"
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
    if exam <= date.today():
        await send_error(msg, user.lang, svc.UserError(t("date_past", user.lang)))
        return
    await state.update_data(exam_date=exam.isoformat())
    await state.set_state(NewSubject.exam_format)
    await msg.answer(t("ask_format", user.lang), reply_markup=format_kb(user.lang, "nf"))


def format_kb(lang: str, prefix: str):
    return kb([(t("fmt_test", lang), f"{prefix}:test")], [(t("fmt_oral", lang), f"{prefix}:oral")])


@router.callback_query(NewSubject.exam_format, F.data.startswith("nf:"))
async def new_format(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    fmt = cb.data.split(":")[1]
    data = await state.get_data()
    try:
        exam = date.fromisoformat(data["exam_date"])
        subj = svc.create_subject(user.id, data["title"], exam, fmt)
    except (svc.UserError, KeyError) as e:
        await cb.answer()
        await send_error(cb.message, user.lang, e)
        return
    await state.clear()
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(t("subject_created", user.lang, title=esc(subj.title), date=exam.strftime("%d.%m.%Y"))
                            + "\n\n" + t("format_is", user.lang, fmt=t(f"fmt_{fmt}", user.lang)))


@router.message(Command("format"))
async def cmd_format(msg: Message):
    await show_format_menu(msg, _user(msg))


@router.callback_query(F.data == "fmtmenu")
async def cb_format_menu(cb: CallbackQuery):
    await cb.answer()
    await show_format_menu(cb.message, _user(cb))


async def show_format_menu(msg: Message, user):
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    await msg.answer(t("format_current", user.lang, title=esc(subj.title),
                       fmt=t(f"fmt_{subj.exam_format or 'test'}", user.lang)),
                     reply_markup=format_kb(user.lang, "sf"))


@router.callback_query(F.data.startswith("sf:"))
async def cb_set_format(cb: CallbackQuery):
    user = _user(cb)
    subj = svc.current_subject(user.id)
    fmt = cb.data.split(":")[1]
    await cb.answer()
    if not subj:
        await cb.message.answer(t("no_subject", user.lang))
        return
    try:
        svc.set_exam_format(user.id, subj.id, fmt)
    except svc.UserError as e:
        await send_error(cb.message, user.lang, e)
        return
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(t("format_is", user.lang, fmt=t(f"fmt_{fmt}", user.lang)))


async def show_subjects(msg: Message, user):
    subjects = svc.list_subjects(user.id)
    if not subjects:
        await msg.answer(t("subjects_none", user.lang),
                         reply_markup=kb([(t("btn_new_subject", user.lang), "snew")]))
        return
    rows = [[(("• " if s.id == user.current_subject_id else "") + f"{s.title} ({s.exam_date:%d.%m})",
              f"subj:{s.id}")] for s in subjects]
    rows.append([(t("btn_new_subject", user.lang), "snew")])
    await msg.answer(t("subjects_title", user.lang) + "\n" + t("subjects_manage", user.lang), reply_markup=kb(*rows))


@router.message(Command("subjects"))
async def cmd_subjects(msg: Message):
    await show_subjects(msg, _user(msg))


@router.callback_query(F.data == "slist")
async def cb_subjects(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer()
    await show_subjects(cb.message, _user(cb))


@router.callback_query(F.data == "snew")
async def cb_new_subject(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    await cb.answer()
    await state.set_state(NewSubject.title)
    await cb.message.answer(t("ask_title", user.lang))


def subject_card(user, subj) -> tuple[str, object]:
    """Карточка предмета: сведения и кнопки управления."""
    ov = svc.subject_overview(user.id, subj.id)
    text = t("subject_card", user.lang, title=esc(subj.title), date=f"{subj.exam_date:%d.%m.%Y}",
             days=(subj.exam_date - date.today()).days,
             fmt=t(f"fmt_{subj.exam_format or 'test'}", user.lang),
             topics=len(ov.get("topics", [])), materials=len(ov.get("materials", [])))
    sid = subj.id
    markup = kb([(t("btn_test", user.lang), "quiz:daily")],
                [(t("btn_rename", user.lang), f"sren:{sid}"), (t("btn_edit_date", user.lang), f"sdate:{sid}")],
                [(t("btn_format", user.lang), "fmtmenu")],
                [(t("btn_delete", user.lang), f"sdel:{sid}"), (t("btn_back_subjects", user.lang), "slist")])
    return text, markup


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
    text, markup = subject_card(user, subj)
    await cb.message.answer(t("subject_selected", user.lang, title=esc(subj.title)) + "\n\n" + text,
                            reply_markup=markup)


@router.message(Command("edit"))
async def cmd_edit(msg: Message):
    """Карточка текущего предмета с кнопками редактирования."""
    user = _user(msg)
    subj = svc.current_subject(user.id)
    if not subj:
        await show_subjects(msg, user)
        return
    text, markup = subject_card(user, subj)
    await msg.answer(text, reply_markup=markup)


async def _subject_from_cb(cb: CallbackQuery, user):
    try:
        return svc.get_subject(user.id, int(cb.data.split(":")[1]))
    except (svc.UserError, ValueError, IndexError):
        await cb.answer(t("subjects_none", user.lang), show_alert=True)
        return None


@router.callback_query(F.data.startswith("sren:"))
async def cb_rename(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    subj = await _subject_from_cb(cb, user)
    if not subj:
        return
    await cb.answer()
    await state.set_state(EditSubject.title)
    await state.update_data(edit_subject_id=subj.id)
    await cb.message.answer(t("ask_new_title", user.lang, title=esc(subj.title)))


@router.message(EditSubject.title, F.text & ~F.text.startswith("/"))
async def edit_title(msg: Message, state: FSMContext):
    user = _user(msg)
    sid = (await state.get_data()).get("edit_subject_id")
    try:
        subj = svc.rename_subject(user.id, sid, msg.text)
    except svc.UserError as e:
        await send_error(msg, user.lang, e)
        return  # ждём название ещё раз
    await state.clear()
    text, markup = subject_card(user, subj)
    await msg.answer(t("renamed", user.lang, title=esc(subj.title)) + "\n\n" + text, reply_markup=markup)


@router.callback_query(F.data.startswith("sdate:"))
async def cb_edit_date(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    subj = await _subject_from_cb(cb, user)
    if not subj:
        return
    await cb.answer()
    await state.set_state(EditSubject.exam_date)
    await state.update_data(edit_subject_id=subj.id)
    await cb.message.answer(t("ask_new_date", user.lang, date=f"{subj.exam_date:%d.%m.%Y}"))


@router.message(EditSubject.exam_date, F.text & ~F.text.startswith("/"))
async def edit_date(msg: Message, state: FSMContext):
    user = _user(msg)
    sid = (await state.get_data()).get("edit_subject_id")
    try:
        exam = datetime.strptime(msg.text.strip(), "%d.%m.%Y").date()
    except ValueError:
        await msg.answer(t("bad_date", user.lang))
        return
    if exam <= date.today():
        await send_error(msg, user.lang, svc.UserError(t("date_past", user.lang)))
        return
    try:
        subj = svc.set_exam_date(user.id, sid, exam)
    except svc.UserError as e:
        await send_error(msg, user.lang, e)
        return
    await state.clear()
    text, markup = subject_card(user, subj)
    await msg.answer(t("date_changed", user.lang, title=esc(subj.title), date=f"{exam:%d.%m.%Y}") + "\n\n" + text,
                     reply_markup=markup)


@router.callback_query(F.data.startswith("sdel:"))
async def cb_delete(cb: CallbackQuery):
    user = _user(cb)
    subj = await _subject_from_cb(cb, user)
    if not subj:
        return
    await cb.answer()
    await cb.message.answer(t("confirm_delete", user.lang, title=esc(subj.title)),
                            reply_markup=kb([(t("btn_yes_delete", user.lang), f"sdelok:{subj.id}"),
                                             (t("btn_no", user.lang), f"subj:{subj.id}")]))


@router.callback_query(F.data.startswith("sdelok:"))
async def cb_delete_ok(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    subj = await _subject_from_cb(cb, user)
    if not subj:
        return
    svc.delete_subject(user.id, subj.id)
    await state.clear()
    await cb.answer()
    try:
        await cb.message.edit_text(t("deleted", user.lang, title=esc(subj.title)), reply_markup=None)
    except Exception:
        await cb.message.answer(t("deleted", user.lang, title=esc(subj.title)))
    await show_subjects(cb.message, svc.get_user(user.id))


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

async def ask_count(msg: Message, user, kind: str):
    """Перед тестом — выбор количества вопросов."""
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    default = svc.DEFAULT_N.get(kind, 10)
    counts = sorted({5, 10, 15, 20, 30, 50, default})
    key = "count_oral" if subj.exam_format == "oral" else "count_test"
    btns = [((f"• {n} •" if n == default else str(n)), f"qn:{kind}:{n}") for n in counts]
    await msg.answer(t(key, user.lang, kind=t(f"kind_{kind}", user.lang), d=default, max=svc.MAX_N),
                     reply_markup=kb(btns[:4], btns[4:] + [(t("btn_custom_n", user.lang), f"qcustom:{kind}")],
                                     [(t("btn_format", user.lang), "fmtmenu")]))


class CustomCount(StatesGroup):
    """Своё число вопросов: для теста (kind) или для викторины Quizizz (kind = "vic")."""
    wait = State()


@router.callback_query(F.data.startswith("qcustom:"))
async def cb_custom_count(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    await cb.answer()
    await state.update_data(count_kind=cb.data.split(":", 1)[1])
    await state.set_state(CustomCount.wait)
    await cb.message.answer(t("ask_custom_n", user.lang, min=svc.MIN_N, max=svc.MAX_N))


@router.message(CustomCount.wait, F.text & ~F.text.startswith("/"))
async def on_custom_count(msg: Message, state: FSMContext, bot: Bot):
    user = _user(msg)
    txt = msg.text.strip()
    if not (txt.isascii() and txt.isdecimal()) or not (svc.MIN_N <= int(txt) <= svc.MAX_N):
        await msg.answer(t("bad_custom_n", user.lang, min=svc.MIN_N, max=svc.MAX_N))
        return
    kind = (await state.get_data()).get("count_kind", "daily")
    n = int(txt)
    if kind == "vic":
        from .bot_quiz import generate_with_count
        await generate_with_count(msg, user, state, bot, n)  # сама очищает состояние
        return
    await state.clear()
    await start_quiz(msg, user, kind, bot, state, n)


async def start_quiz(msg: Message, user, kind: str, bot: Bot, state: FSMContext, n: int | None = None):
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    await state.clear()
    status = await msg.answer(t("generating", user.lang))
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
    try:
        quiz = await svc.create_quiz(user.id, subj.id, kind, n)
    except svc.UserError as e:
        await status.edit_text(t("error", user.lang, msg=esc(str(e))))
        return
    except Exception:
        log.exception("quiz failed")
        await status.edit_text(t("error", user.lang, msg=t("quiz_failed", user.lang)))
        return
    await status.delete()
    if n and len(quiz.questions) < n:
        await msg.answer(t("fewer_q", user.lang, got=len(quiz.questions), n=n))
    await send_question(msg, user, quiz, 0, state)


async def send_question(msg: Message, user, quiz, index: int, state: FSMContext):
    q = quiz.questions[index]
    head = t("question", user.lang, i=index + 1, n=len(quiz.questions), text=esc(q.text))
    if q.kind == "open":
        await state.set_state(OpenAnswer.wait)
        await state.update_data(open_qid=q.id, open_at=time.time())
        await msg.answer(head + "\n\n" + t("open_hint", user.lang))
        return
    if q.has_photo:  # вопрос студента с фото: картинка идёт перед текстом вопроса
        data = svc.question_photo(user.id, q.id)
        if data:
            await msg.answer_photo(BufferedInputFile(data, filename="question.jpg"))
    opts = "\n".join(f"{LETTERS[i]}) {esc(o)}" for i, o in enumerate(q.options))
    await msg.answer(head + "\n\n" + opts,
                     reply_markup=kb([(LETTERS[i], f"ans:{q.id}:{i}") for i in range(len(q.options))]))


@router.message(Command("test"))
async def cmd_test(msg: Message):
    await ask_count(msg, _user(msg), "daily")


@router.message(Command("more"))
async def cmd_more(msg: Message):
    await ask_count(msg, _user(msg), "extra")


@router.message(Command("review"))
async def cmd_review(msg: Message):
    await ask_count(msg, _user(msg), "review")


@router.message(Command("final"))
async def cmd_final(msg: Message):
    await ask_count(msg, _user(msg), "final")


@router.callback_query(F.data.startswith("quiz:"))
async def cb_quiz(cb: CallbackQuery):
    await cb.answer()
    await ask_count(cb.message, _user(cb), cb.data.split(":")[1])


@router.callback_query(F.data.startswith("qn:"))
async def cb_quiz_count(cb: CallbackQuery, bot: Bot, state: FSMContext):
    _, kind, n = cb.data.split(":")
    await cb.answer()
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await start_quiz(cb.message, _user(cb), kind, bot, state, int(n))


async def finish_and_report(msg: Message, user, quiz_id: int, state: FSMContext):
    quiz = svc.get_quiz(user.id, quiz_id)
    oral = any(q.kind == "open" for q in quiz.questions)
    if oral and not quiz.finished_at:
        status = await msg.answer(t("grading", user.lang))
        try:
            await svc.grade_pending(user.id, quiz_id)  # все устные ответы — одним запросом к ИИ
        except svc.UserError as e:
            await status.edit_text(t("error", user.lang, msg=esc(str(e))),
                                   reply_markup=kb([(t("btn_finish_retry", user.lang), f"qfin:{quiz_id}")]))
            return
        await status.delete()
    await state.clear()
    res = svc.finish_quiz(user.id, quiz_id)
    if oral:
        await send_open_review(msg, user, quiz_id)
    lines = [t("result", user.lang, c=res["correct"], t=res["total"])]
    if res["open"]:
        lines.append(t("result_open", user.lang, p=round(100 * (res["score"] or 0))))
    lines.append("")
    weak = [x for x in res["topics"] if x["weak"]]
    if weak:
        lines.append(t("weak_list", user.lang))
        lines += [f"🔴 {esc(x['title'])} ({x['correct']}/{x['total']})" for x in weak]
    else:
        lines.append(t("all_good", user.lang))
    buttons = [[(t("btn_more", user.lang), "quiz:extra")], [(t("btn_web", user.lang), "web")]]
    if weak:
        buttons.insert(1, [(t("btn_review", user.lang), "quiz:review")])
    await msg.answer("\n".join(lines), reply_markup=kb(*buttons))


async def send_open_review(msg: Message, user, quiz_id: int):
    """Разбор устного теста: по каждому вопросу оценка, отзыв ИИ и эталон (сообщениями до ~3500 символов)."""
    quiz = svc.get_quiz(user.id, quiz_id)
    blocks = []
    for i, q in enumerate([q for q in quiz.questions if q.kind == "open"], 1):
        if q.user_text is None:
            continue
        pct = round(100 * (q.score or 0))
        icon = "🟢" if pct >= 85 else "🟡" if pct >= 60 else "🔴"
        blocks.append(f"<b>{i}. {esc(q.text[:300])}</b>\n{icon} <b>{t('open_score', user.lang, p=pct)}</b> "
                      f"{esc((q.feedback or '')[:700])}\n{t('open_reference', user.lang, text=esc(q.explanation[:700]))}")
    msg_text = t("open_review_title", user.lang)
    for b in blocks:
        if len(msg_text) + len(b) > 3500:
            await msg.answer(msg_text)
            msg_text = ""
        msg_text += ("\n\n" if msg_text else "") + b
    if msg_text:
        await msg.answer(msg_text)


@router.callback_query(F.data.startswith("qfin:"))
async def cb_finish_retry(cb: CallbackQuery, state: FSMContext):
    """Повторная проверка ответов, если в прошлый раз ИИ был недоступен."""
    user = _user(cb)
    await cb.answer()
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    try:
        await finish_and_report(cb.message, user, int(cb.data.split(":")[1]), state)
    except svc.UserError as e:
        await cb.message.answer(t("error", user.lang, msg=esc(str(e))))


async def next_or_finish(msg: Message, user, quiz_id: int, state: FSMContext):
    quiz = svc.get_quiz(user.id, quiz_id)
    nxt = next((i for i, qq in enumerate(quiz.questions) if not qq.answered), None)
    if nxt is not None:
        await send_question(msg, user, quiz, nxt, state)
    else:
        await finish_and_report(msg, user, quiz_id, state)


@router.message(OpenAnswer.wait, F.voice | F.audio | (F.text & ~F.text.startswith("/")))
async def on_open_answer(msg: Message, state: FSMContext, bot: Bot):
    """Ответ на открытый вопрос: текст или голосовое → ИИ оценивает по лекции."""
    user = _user(msg)
    data = await state.get_data()
    qid = data.get("open_qid")
    if not qid:
        await state.clear()
        return
    if time.time() - data.get("open_at", 0) > OPEN_ANSWER_TTL:
        # вопрос давно задан, а студент уже ушёл: не записываем текст как ответ
        await state.clear()
        await msg.answer(t("open_stale", user.lang))
        return
    # После голосового студент проверяет расшифровку: новое голосовое или текст заменяют ответ
    checking = data.get("voice_check") == qid
    status = await msg.answer(t("open_checking_voice" if (msg.voice or msg.audio) else "open_saving", user.lang))
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
    transcript = None
    try:
        if msg.voice or msg.audio:
            media = msg.voice or msg.audio
            if (media.duration or 0) > 300:
                raise svc.UserError(t("voice_too_long", user.lang))
            buf = await bot.download(media.file_id, timeout=120)
            q, transcript = await svc.answer_voice(user.id, qid, buf.read(), media.mime_type or "audio/ogg")
        else:
            q = await svc.answer_open(user.id, qid, msg.text, replace=checking)
    except svc.UserError as e:
        await status.edit_text(t("error", user.lang, msg=esc(str(e))))
        return  # ждём ответ ещё раз
    except (asyncio.TimeoutError, TimeoutError):
        await status.edit_text(t("error", user.lang, msg=t("voice_failed", user.lang)))
        return
    except Exception:
        log.exception("open answer failed")
        await status.edit_text(t("error", user.lang, msg=t("voice_failed", user.lang)))
        return
    if not getattr(q, "just_answered", True):
        await status.delete()  # ответ на этот вопрос уже принят (повторная отправка)
        return
    if transcript:
        # Голос мог распознаться неверно: показываем расшифровку и ждём «Дальше» или исправленный ответ
        await state.update_data(voice_check=qid)
        text = t("open_transcript", user.lang, text=esc(transcript[:1500])) + "\n\n" + t("open_voice_check", user.lang)
        await status.edit_text(text, reply_markup=kb([(t("btn_next", user.lang), f"qnext:{qid}:{q.quiz_id}")]))
        return
    await state.update_data(voice_check=None)
    await status.edit_text(t("open_saved", user.lang))
    await next_or_finish(msg, user, q.quiz_id, state)


@router.callback_query(F.data.startswith("qnext:"))
async def cb_open_next(cb: CallbackQuery, state: FSMContext):
    """«Дальше» после проверки расшифровки голосового ответа."""
    user = _user(cb)
    _, qid, quiz_id = cb.data.split(":")
    qid, quiz_id = int(qid), int(quiz_id)
    data = await state.get_data()
    await cb.answer()
    if data.get("open_qid") != qid or data.get("voice_check") != qid:
        return  # повторное нажатие или старая кнопка: следующий вопрос уже отправлен
    await state.update_data(voice_check=None)
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await next_or_finish(cb.message, user, quiz_id, state)


@router.callback_query(F.data.startswith("ans:"))
async def cb_answer(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    _, qid, choice = cb.data.split(":")
    try:
        q = svc.answer_question(user.id, int(qid), int(choice))
        quiz = svc.get_quiz(user.id, q.quiz_id)
    except svc.UserError as e:
        await cb.answer(str(e), show_alert=True)
        return
    await cb.answer()
    if not getattr(q, "just_answered", True):
        return  # двойное нажатие: вопрос уже отвечен, следующий уже отправлен
    verdict = t("right", user.lang) if q.user_answer == q.correct else t(
        "wrong", user.lang, answer=f"{LETTERS[q.correct]}) {esc(q.options[q.correct])}")
    src = svc.chunk_source(q.source_chunk_id)
    extra = f"\n\n{verdict}\n{esc(q.explanation)}" + (f"\n<i>{t('source', user.lang, src=esc(src))}</i>" if src else "")
    try:
        await cb.message.edit_text(cb.message.html_text + extra, reply_markup=None)
    except Exception:
        await cb.message.answer(extra)
    if quiz.finished_at:
        return
    await next_or_finish(cb.message, user, quiz.id, state)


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
            ("more", "Пройти ещё тест"), ("format", "Формат экзамена: тест или устный зачёт"),
            ("plan", "План подготовки"), ("progress", "Готовность к экзамену"),
            ("review", "Повторить слабые темы"), ("final", "Итоговый тест"),
            ("quiz", "Викторина для Quizizz по темам"), ("import", "Свои вопросы в викторину"),
            ("quizzes", "Последняя викторина"), ("subjects", "Мои предметы"),
            ("edit", "Изменить или удалить предмет"),
            ("web", "Открыть веб-приложение"), ("lang", "Язык / Тіл / Language"), ("cancel", "Отмена")]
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
    dp.message.middleware(ClearWaitingOnCommand())
    dp.include_router(quiz_router)  # первым: его состояния (импорт вопросов) важнее общих обработчиков
    dp.include_router(router)
    return bot, dp
