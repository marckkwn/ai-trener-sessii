"""Команды викторин для Quizizz:
  /quiz    — выбрать темы → ИИ составляет вопросы → выбрать вопросы → Excel-файл для Quizizz;
  /import  — прислать готовые вопросы с ответами (текст или файл) → в викторину → Excel для Quizizz;
  /quizzes — открыть последнюю викторину.
"""
import asyncio
import logging
from datetime import date

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from . import services as svc
from .bot import _user, collect_album, download_photos, esc, kb, progress_updater
from .texts import t

log = logging.getLogger("bot.quiz")
router = Router()
MAX_BUTTONS = 80


class VicStates(StatesGroup):
    pick_topics = State()
    import_wait = State()


def _short(s: str, n: int = 34) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------- /quiz: выбор тем ----------

def topics_keyboard(topics, selected: set[int], lang: str):
    rows = [[(("✅ " if tp.id in selected else "⬜ ") + _short(tp.title, 40), f"vt:{tp.id}")]
            for tp in topics[:MAX_BUTTONS]]
    rows.append([(t("vic_all", lang), "vtall:1"), (t("vic_none", lang), "vtall:0")])
    rows.append([(t("vic_next", lang), "vtnext")])
    return kb(*rows)


async def open_topic_picker(msg: Message, user, state: FSMContext, victorina_id: int | None = None):
    subj = svc.current_subject(user.id)
    if not subj:
        await msg.answer(t("no_subject", user.lang))
        return
    topics = svc.topics_of(subj.id)
    if not topics:
        await msg.answer(t("vic_no_topics", user.lang))
        return
    await state.set_state(VicStates.pick_topics)
    await state.update_data(sel=[], subject_id=subj.id, victorina_id=victorina_id)
    await msg.answer(t("vic_pick", user.lang, title=esc(subj.title)),
                     reply_markup=topics_keyboard(topics, set(), user.lang))


@router.message(Command("quiz"))
async def cmd_quiz(msg: Message, state: FSMContext):
    await open_topic_picker(msg, _user(msg), state)


@router.callback_query(F.data.startswith("vt:") | F.data.startswith("vtall:"))
async def cb_toggle_topic(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    data = await state.get_data()
    if "subject_id" not in data:
        await cb.answer()
        return
    topics = svc.topics_of(data["subject_id"])
    sel = set(data.get("sel", []))
    if cb.data.startswith("vtall:"):
        sel = {tp.id for tp in topics} if cb.data.endswith(":1") else set()
    else:
        tid = int(cb.data.split(":")[1])
        sel.symmetric_difference_update({tid})
    await state.update_data(sel=list(sel))
    await cb.answer()
    try:
        await cb.message.edit_reply_markup(reply_markup=topics_keyboard(topics, sel, user.lang))
    except Exception:
        pass  # разметка не изменилась


@router.callback_query(F.data == "vtnext")
async def cb_topics_next(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    data = await state.get_data()
    if not data.get("sel"):
        await cb.answer(t("vic_pick_one", user.lang), show_alert=True)
        return
    await cb.answer()
    await cb.message.answer(t("vic_count", user.lang, n=len(data["sel"]), max=svc.MAX_N),
                            reply_markup=kb([(str(n), f"vn:{n}") for n in (5, 10, 15, 20)],
                                            [(str(n), f"vn:{n}") for n in (30, 50)]
                                            + [(t("btn_custom_n", user.lang), "qcustom:vic")]))


@router.callback_query(F.data.startswith("vn:"))
async def cb_count(cb: CallbackQuery, state: FSMContext, bot: Bot):
    user = _user(cb)
    data = await state.get_data()
    if not data.get("sel"):
        await cb.answer(t("vic_pick_one", user.lang), show_alert=True)
        return
    await cb.answer()
    await generate_with_count(cb.message, user, state, bot, int(cb.data.split(":")[1]))


async def generate_with_count(msg: Message, user, state: FSMContext, bot: Bot, n: int):
    """Составляет викторину на n вопросов по темам из состояния (sel, subject_id, victorina_id)."""
    data = await state.get_data()
    await state.clear()
    if not data.get("sel"):
        await msg.answer(t("vic_pick_one", user.lang))
        return
    try:
        subj = svc.get_subject(user.id, data["subject_id"])
    except svc.UserError as e:  # предмет удалили, пока выбирали темы
        await msg.answer(t("error", user.lang, msg=esc(str(e))))
        return
    vid = data.get("victorina_id") or svc.create_victorina(
        user.id, f"{subj.title} — {date.today():%d.%m.%Y}", subject_id=subj.id).id
    status = await msg.answer(t("vic_generating", user.lang, n=n))
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
    try:
        await svc.generate_victorina(user.id, vid, data["sel"], n)
    except svc.UserError as e:
        await status.edit_text(t("error", user.lang, msg=esc(str(e))))
        return
    except Exception:
        log.exception("victorina generation failed")
        await status.edit_text(t("error", user.lang, msg=t("quiz_failed", user.lang)))
        return
    await status.delete()
    await show_victorina(msg, user, vid)


# ---------- Просмотр и выбор вопросов ----------

def questions_keyboard(v, lang: str):
    rows = [[(("✅ " if q.included else "⬜ ") + f"{i}. " + _short(q.text), f"vq:{q.id}")]
            for i, q in enumerate(v.questions[:MAX_BUTTONS], 1)]
    rows.append([(t("vic_on", lang), f"vall:{v.id}:1"), (t("vic_off", lang), f"vall:{v.id}:0")])
    extra = [(t("vic_add", lang), f"vimp:{v.id}")]
    if v.subject_id:
        extra.append((t("vic_more", lang), f"vgen:{v.id}"))
    rows.append(extra)
    rows.append([(t("vic_export", lang), f"vexp:{v.id}")])
    return kb(*rows)


async def show_victorina(msg: Message, user, victorina_id: int):
    v = svc.get_victorina(user.id, victorina_id)
    inc = sum(q.included for q in v.questions)
    # Полный текст вопросов с правильными ответами — частями, чтобы не превысить лимит Telegram.
    blocks, cur = [], t("vic_list", user.lang, title=esc(v.title), total=len(v.questions), inc=inc)
    with_photo = []  # (номер, вопрос) — вопросы, к которым студент прислал фото
    for i, q in enumerate(v.questions, 1):
        mark = "✅" if q.included else "⬜"
        src = " ✍️" if q.source == "user" else ""
        pic = " 🖼" if q.image_token else ""
        if q.image_token:
            with_photo.append((i, q))
        opts = "\n".join(("   ✔ " if j == q.correct else "   · ") + esc(o) for j, o in enumerate(q.options))
        block = f"\n\n{mark} <b>{i}.</b>{src}{pic} {esc(q.text)}\n{opts}"
        if len(cur) + len(block) > 3800:
            blocks.append(cur)
            cur = ""
        cur += block
    blocks.append(cur)
    for b in blocks:
        await msg.answer(b)
    # Фото вопросов отдельными сообщениями: подпись — номер и текст вопроса (лимит подписи Telegram — 1024 символа)
    for i, q in with_photo:
        data = svc.vquestion_photo(user.id, q.id)
        if data:
            await msg.answer_photo(BufferedInputFile(data, filename=f"question_{i}.jpg"),
                                   caption=f"<b>{i}.</b> {esc(q.text[:900])}")
    note = t("vic_buttons", user.lang)
    if len(v.questions) > MAX_BUTTONS:
        note += "\n" + t("vic_too_many", user.lang, n=MAX_BUTTONS)
    await msg.answer(note, reply_markup=questions_keyboard(v, user.lang))


@router.callback_query(F.data.startswith("vq:"))
async def cb_toggle_question(cb: CallbackQuery):
    user = _user(cb)
    await cb.answer()  # отвечаем Telegram сразу: иначе запрос устареет, пока идёт работа с базой
    try:
        vid = svc.toggle_vquestion(user.id, int(cb.data.split(":")[1]))
        v = svc.get_victorina(user.id, vid)
    except svc.UserError as e:
        await cb.message.answer(str(e))
        return
    await cb.message.edit_reply_markup(reply_markup=questions_keyboard(v, user.lang))


@router.callback_query(F.data.startswith("vall:"))
async def cb_all(cb: CallbackQuery):
    user = _user(cb)
    _, vid, on = cb.data.split(":")
    await cb.answer()  # отвечаем Telegram сразу: иначе запрос устареет, пока идёт работа с базой
    try:
        svc.set_all_vquestions(user.id, int(vid), on == "1")
        v = svc.get_victorina(user.id, int(vid))
    except svc.UserError as e:
        await cb.message.answer(str(e))
        return
    try:
        await cb.message.edit_reply_markup(reply_markup=questions_keyboard(v, user.lang))
    except Exception:
        pass


@router.callback_query(F.data.startswith("vgen:"))
async def cb_more(cb: CallbackQuery, state: FSMContext):
    user = _user(cb)
    await cb.answer()
    await open_topic_picker(cb.message, user, state, victorina_id=int(cb.data.split(":")[1]))


@router.callback_query(F.data.startswith("vexp:"))
async def cb_export(cb: CallbackQuery):
    user = _user(cb)
    await cb.answer()  # сначала ответ Telegram: сборка файла может идти дольше, чем живёт запрос
    try:
        filename, data, n = svc.export_quizizz(user.id, int(cb.data.split(":")[1]))
        v = svc.get_victorina(user.id, int(cb.data.split(":")[1]))
    except svc.UserError as e:
        await cb.message.answer(str(e))
        return
    await cb.message.answer_document(BufferedInputFile(data, filename=filename),
                                     caption=t("export_caption", user.lang, title=esc(v.title), n=n))


@router.message(Command("quizzes"))
async def cmd_quizzes(msg: Message):
    user = _user(msg)
    v = svc.last_victorina(user.id)
    if not v:
        await msg.answer(t("vic_none_yet", user.lang))
        return
    await show_victorina(msg, user, v.id)


# ---------- /import: готовые вопросы пользователя ----------

async def start_import(msg: Message, user, state: FSMContext, victorina_id: int | None):
    if victorina_id is None:
        subj = svc.current_subject(user.id)
        v = svc.create_victorina(user.id, f"Мои вопросы — {date.today():%d.%m.%Y}",
                                 subject_id=subj.id if subj else None)
    else:
        v = svc.get_victorina(user.id, victorina_id)
    await state.set_state(VicStates.import_wait)
    await state.update_data(import_victorina_id=v.id)
    await msg.answer(t("imp_prompt", user.lang, title=esc(v.title)))


@router.message(Command("import"))
async def cmd_import(msg: Message, state: FSMContext):
    await start_import(msg, _user(msg), state, None)


@router.callback_query(F.data.startswith("vimp:"))
async def cb_import(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await start_import(cb.message, _user(cb), state, int(cb.data.split(":")[1]))


@router.message(Command("cancel"), StateFilter("*"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer(t("cancelled", _user(msg).lang))


@router.message(VicStates.import_wait, F.document | F.photo | (F.text & ~F.text.startswith("/")))
async def on_import(msg: Message, state: FSMContext, bot: Bot):
    vid = (await state.get_data()).get("import_victorina_id")
    if msg.photo and msg.media_group_id:  # несколько фото с вопросами — собираем альбом
        collect_album(msg, process_import, state, bot, vid)
        return
    await process_import([msg], state, bot, vid)


async def process_import(msgs: list[Message], state: FSMContext, bot: Bot, vid: int):
    msg = msgs[0]
    user = _user(msg)
    status = await msg.answer(t("imp_reading", user.lang))
    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
    progress = progress_updater(status, user.lang, t("imp_questions", user.lang))
    photos: list[bytes] | None = None  # фото и картинки из документа: вопрос получает фото по метке в тексте
    try:
        if msg.document:
            if (msg.document.file_size or 0) > 20 * 1024 * 1024:
                raise svc.UserError(t("too_big", user.lang, file=esc(msg.document.file_name or "file")))
            buf = await bot.download(msg.document.file_id, timeout=120)
            text, doc_images = await svc.text_and_images_from_upload(msg.document.file_name or "file.txt",
                                                                     buf.read(), progress)
            if doc_images:
                photos = doc_images
        elif msg.photo:
            downloaded = await download_photos(bot, msgs)
            photos = [data for data, _ in downloaded]
            text = await svc.text_from_images(downloaded, progress)
        else:
            text = msg.text
        if progress:
            await progress("распознаю вопросы и ответы")
        n = await svc.import_questions(user.id, vid, text, photos)
    except svc.UserError as e:
        await status.edit_text(t("error", user.lang, msg=esc(str(e))))
        return  # остаёмся в режиме импорта — можно прислать исправленный текст
    except (asyncio.TimeoutError, TimeoutError):
        await status.edit_text(t("error", user.lang, msg=t("download_failed", user.lang,
                                                           file=esc(msg.document.file_name if msg.document else ""))))
        return
    except Exception:
        log.exception("import failed")
        await status.edit_text(t("error", user.lang, msg=t("upload_failed", user.lang, file="")))
        return
    await state.clear()
    await status.edit_text(t("imp_done", user.lang, n=n))
    await show_victorina(msg, user, vid)
