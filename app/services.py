"""Общая логика ИИ-тренера. Её вызывают и Telegram-бот, и веб-приложение,
поэтому данные в обоих интерфейсах всегда одинаковые."""
import random
import secrets
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select

from . import ai
from .config import MAX_MATERIAL_CHARS, WEB_APP_URL
from .db import (Chunk, LoginToken, Material, PlanDay, Question, Quiz, SessionLocal, Subject, Topic, User,
                 VQuestion, Victorina)
from .ingest import IngestError, _normalize, decode_text, extract_text, extract_with_images, images_text, split_chunks
from .quiz_parse import strip_option_letter

WEAK = 0.7          # ниже этого доля верных ответов — тема слабая
MASTERED = 0.85     # выше — тема выучена, в новый план её не ставим


class UserError(Exception):
    """Ошибка, которую можно показать пользователю как есть."""


# ---------- Пользователи и предметы ----------

def get_or_create_user(tg_id: int, name: str = "") -> User:
    with SessionLocal() as s:
        user = s.scalar(select(User).where(User.tg_id == tg_id))
        if not user:
            user = User(tg_id=tg_id, name=name)
            s.add(user)
            s.commit()
        elif name and user.name != name:
            user.name = name
            s.commit()
        return user


LANGS = ("ru", "kk", "en")


def get_user(user_id: int) -> User | None:
    with SessionLocal() as s:
        return s.get(User, user_id)


def end_web_sessions(user_id: int) -> None:
    """Выход из сайта: все cookie, выданные этому пользователю раньше, перестают действовать."""
    with SessionLocal() as s:
        user = s.get(User, user_id)
        user.session_version = (user.session_version or 0) + 1
        s.commit()


def set_lang(user_id: int, lang: str) -> None:
    with SessionLocal() as s:
        s.get(User, user_id).lang = lang if lang in LANGS else "ru"
        s.commit()


def set_current_subject(user_id: int, subject_id: int) -> None:
    with SessionLocal() as s:
        s.get(User, user_id).current_subject_id = subject_id
        s.commit()


EXAM_FORMATS = ("test", "oral")


def create_subject(user_id: int, title: str, exam_date: date, exam_format: str = "test") -> Subject:
    title = title.strip()[:200]
    if not title:
        raise UserError("Название предмета не может быть пустым.")
    if exam_date <= date.today():
        raise UserError("Дата экзамена должна быть в будущем.")
    if exam_format not in EXAM_FORMATS:
        raise UserError("Неизвестный формат экзамена.")
    with SessionLocal() as s:
        subj = Subject(user_id=user_id, title=title, exam_date=exam_date, exam_format=exam_format)
        s.add(subj)
        s.flush()
        s.get(User, user_id).current_subject_id = subj.id
        s.commit()
        return subj


def set_exam_format(user_id: int, subject_id: int, exam_format: str) -> None:
    get_subject(user_id, subject_id)
    if exam_format not in EXAM_FORMATS:
        raise UserError("Неизвестный формат экзамена.")
    with SessionLocal() as s:
        s.get(Subject, subject_id).exam_format = exam_format
        s.commit()


def rename_subject(user_id: int, subject_id: int, title: str) -> Subject:
    get_subject(user_id, subject_id)
    title = (title or "").strip()[:200]
    if not title:
        raise UserError("Название предмета не может быть пустым.")
    with SessionLocal() as s:
        subj = s.get(Subject, subject_id)
        subj.title = title
        s.commit()
        return subj


def set_exam_date(user_id: int, subject_id: int, exam_date: date) -> Subject:
    """Меняет дату экзамена; если план уже был, пересобирает его под новую дату."""
    get_subject(user_id, subject_id)
    if exam_date <= date.today():
        raise UserError("Дата экзамена должна быть в будущем.")
    with SessionLocal() as s:
        subj = s.get(Subject, subject_id)
        subj.exam_date = exam_date
        # дни плана, которые теперь после экзамена, больше не нужны
        for d in s.scalars(select(PlanDay).where(PlanDay.subject_id == subject_id, PlanDay.day >= exam_date)):
            s.delete(d)
        s.commit()
    if has_plan(subject_id):
        try:
            build_plan(user_id, subject_id)
        except UserError:
            pass  # например, все темы уже выучены — старый план просто остаётся
    return get_subject(user_id, subject_id)


def list_subjects(user_id: int) -> list[Subject]:
    with SessionLocal() as s:
        return list(s.scalars(select(Subject).where(Subject.user_id == user_id).order_by(Subject.exam_date)))


def get_subject(user_id: int, subject_id: int) -> Subject:
    with SessionLocal() as s:
        subj = s.get(Subject, subject_id)
        if not subj or subj.user_id != user_id:
            raise UserError("Предмет не найден.")
        return subj


def current_subject(user_id: int) -> Subject | None:
    with SessionLocal() as s:
        user = s.get(User, user_id)
        if user.current_subject_id:
            subj = s.get(Subject, user.current_subject_id)
            if subj and subj.user_id == user_id:
                return subj
        return None


def delete_subject(user_id: int, subject_id: int) -> None:
    get_subject(user_id, subject_id)
    with SessionLocal() as s:
        # викторины предмета остаются (вопросы не теряются), но без привязки к удалённому предмету
        for v in s.scalars(select(Victorina).where(Victorina.subject_id == subject_id)):
            v.subject_id = None
        s.delete(s.get(Subject, subject_id))
        user = s.get(User, user_id)
        if user.current_subject_id == subject_id:
            user.current_subject_id = None
        s.commit()


# ---------- Материалы и темы ----------

async def add_material(user_id: int, subject_id: int, filename: str, data: bytes | None = None,
                       images: list[tuple[bytes, str]] | None = None, progress=None) -> list[Topic]:
    """Загружает материал: файл (data) или несколько фото (images, например альбом из Telegram)
    → текст (сканы и фото распознаёт ИИ) → фрагменты → ИИ выделяет темы. Возвращает новые темы.
    progress — необязательная async-функция для сообщений о ходе («распознаю страницы 1–8…»)."""
    subj = get_subject(user_id, subject_id)
    user = get_user(user_id)
    try:
        if images:
            text = _normalize(await images_text(images, progress))
        else:
            text = await extract_text(filename, data, progress)
    except (IngestError, ai.AIError) as e:
        raise UserError(str(e))
    if progress:
        await progress("выделяю темы")
    if len(text) > MAX_MATERIAL_CHARS:
        raise UserError(f"Файл слишком большой ({len(text)} символов текста, максимум {MAX_MATERIAL_CHARS}). "
                        "Разделите его на несколько файлов.")

    # 1) Быстро сохраняем материал и фрагменты и сразу закрываем запись в базе,
    #    чтобы во время запроса к ИИ (несколько секунд) база не была заблокирована.
    with SessionLocal() as s:
        material = Material(subject_id=subj.id, filename=filename[:300])
        s.add(material)
        s.flush()
        chunks = [Chunk(material_id=material.id, idx=i, text=t) for i, t in enumerate(split_chunks(text), 1)]
        s.add_all(chunks)
        s.commit()
        material_id = material.id
        pairs = [(c.id, c.text) for c in chunks]

    # 2) Запрос к ИИ — без открытой транзакции.
    try:
        found = await ai.extract_topics(pairs, user.lang)
    except ai.AIError as e:
        with SessionLocal() as s:
            s.delete(s.get(Material, material_id))
            s.commit()
        raise UserError(str(e))

    # 3) Сохраняем темы короткой транзакцией.
    with SessionLocal() as s:
        start = len(s.scalars(select(Topic.id).where(Topic.subject_id == subj.id)).all())
        new_topics = [Topic(subject_id=subj.id, position=start + i, title=t.title[:300], summary=t.summary,
                            difficulty=t.difficulty, chunk_ids=t.chunk_ids) for i, t in enumerate(found)]
        s.add_all(new_topics)
        s.commit()
    if has_plan(subject_id):
        try:
            build_plan(user_id, subject_id)
        except UserError:
            pass  # материал и темы уже сохранены; например, экзамен уже прошёл — план просто не меняется
    return new_topics


def has_plan(subject_id: int) -> bool:
    with SessionLocal() as s:
        return s.scalar(select(PlanDay.id).where(PlanDay.subject_id == subject_id).limit(1)) is not None


def topics_of(subject_id: int) -> list[Topic]:
    with SessionLocal() as s:
        return list(s.scalars(select(Topic).where(Topic.subject_id == subject_id).order_by(Topic.position)))


def chunk_source(chunk_id: int | None) -> str:
    if not chunk_id:
        return ""
    with SessionLocal() as s:
        c = s.get(Chunk, chunk_id)
        if not c:
            return ""
        return f"«{c.material.filename}», фрагмент {c.idx}"


def chunk_text(chunk_id: int) -> str:
    with SessionLocal() as s:
        c = s.get(Chunk, chunk_id)
        return c.text if c else ""


# ---------- План подготовки ----------

def build_plan(user_id: int, subject_id: int) -> list[PlanDay]:
    """Раскладывает невыученные темы по дням до экзамена с учётом сложности,
    которую оценил ИИ. Последний день перед экзаменом — итоговый тест."""
    subj = get_subject(user_id, subject_id)
    today = date.today()
    days_left = (subj.exam_date - today).days
    if days_left <= 0:
        raise UserError("Дата экзамена уже прошла. Измените дату или создайте новый предмет.")
    topics = [t for t in topics_of(subject_id) if t.mastery is None or t.mastery < MASTERED]
    if not topics:
        raise UserError("Сначала загрузите материалы курса — темы для плана берутся из них.")

    study_days = max(1, days_left - 1)
    dates = [today + timedelta(days=i) for i in range(study_days)]
    final_day = subj.exam_date - timedelta(days=1) if days_left >= 2 else None

    # Вся сложность тем — это шкала от 0 до total. Тема попадает в тот день, на который приходится середина её
    # отрезка шкалы: так трудные темы занимают больше места, а дни распределяются равномерно.
    total = sum(t.difficulty for t in topics)
    buckets: list[list[int]] = [[] for _ in dates]
    acc = 0
    for t in topics:
        buckets[min(len(dates) - 1, int((acc + t.difficulty / 2) * len(dates) / total))].append(t.id)
        acc += t.difficulty

    weak = [t.id for t in topics if t.mastery is not None and t.mastery < WEAK]
    with SessionLocal() as s:
        for d in s.scalars(select(PlanDay).where(PlanDay.subject_id == subject_id, PlanDay.day >= today)):
            s.delete(d)
        days = []
        for d, ids in zip(dates, buckets):
            if not ids:
                continue  # пустых дней в плане не бывает: если тем меньше, чем дней, лишние дни просто не создаются
            days.append(PlanDay(subject_id=subject_id, day=d, kind="study", topic_ids=ids,
                                review_topic_ids=weak if not days else []))
        if final_day:
            days.append(PlanDay(subject_id=subject_id, day=final_day, kind="final", topic_ids=[]))
        s.add_all(days)
        s.commit()
        return days


def plan_of(subject_id: int) -> list[PlanDay]:
    with SessionLocal() as s:
        return list(s.scalars(select(PlanDay).where(PlanDay.subject_id == subject_id).order_by(PlanDay.day)))


def today_day(subject_id: int) -> PlanDay | None:
    with SessionLocal() as s:
        return s.scalar(select(PlanDay).where(PlanDay.subject_id == subject_id, PlanDay.day == date.today()))


# ---------- Тесты ----------

def _gather_chunks(topics: list[Topic], budget: int = 60000) -> dict[int, str]:
    """Фрагменты лекций для выбранных тем: по очереди от каждой темы, всего до ~budget символов."""
    chunks: dict[int, str] = {}
    queues = [list(t.chunk_ids) for t in topics]
    while budget > 0 and any(queues):
        for q in queues:
            if q and budget > 0:
                cid = q.pop(0)
                if cid not in chunks:
                    txt = chunk_text(cid)
                    chunks[cid] = txt
                    budget -= len(txt)
    return chunks


QUIZ_KINDS = ("daily", "extra", "review", "final")
# Служебный «тест»-хранилище: вопросы, сгенерированные с запасом. Никогда не завершается и не показывается.
POOL_KIND = "pool"  # запас вопросов; у каждого языка свой: pool_ru, pool_kk, pool_en


def pool_kind(lang: str) -> str:
    return f"{POOL_KIND}_{lang if lang in LANGS else 'ru'}"


def is_pool(kind: str) -> bool:
    return (kind or "").startswith(POOL_KIND)
DEFAULT_N = {"daily": 10, "extra": 10, "review": 10, "final": 15}
MIN_N, MAX_N = 3, 100  # больше 20 вопросов ИИ составляет пачками по 20 (1 запрос на пачку)
PER_TOPIC = 8  # примерно столько разных вопросов разумно составить по одной теме в одном тесте


def _own_photo_questions(user_id: int, subject_id: int) -> list[dict]:
    """Вопросы студента с фото из его викторин по этому предмету (только включённые в викторину)."""
    with SessionLocal() as s:
        rows = s.scalars(select(VQuestion).join(Victorina, VQuestion.victorina_id == Victorina.id).where(
            Victorina.user_id == user_id, Victorina.subject_id == subject_id,
            VQuestion.image_token.is_not(None), VQuestion.included.is_(True)).order_by(VQuestion.id)).all()
        return [{"id": q.id, "text": q.text, "options": list(q.options), "correct": q.correct,
                 "explanation": q.explanation} for q in rows if 2 <= len(q.options) <= 5]


def question_photo(user_id: int, question_id: int) -> bytes | None:
    """Фото вопроса теста (только для владельца теста)."""
    with SessionLocal() as s:
        q = s.get(Question, question_id)
        if not q or q.photo_qid is None or q.quiz.subject.user_id != user_id:
            return None
        vq = s.get(VQuestion, q.photo_qid)
        return vq.image if vq else None


def _asked_before(subject_id: int, topic_ids: set[int]) -> list[str]:
    """Тексты вопросов, которые уже задавались по этим темам (чтобы «Пройти ещё» не повторял их)."""
    with SessionLocal() as s:
        rows = s.execute(select(Question.text, Question.topic_id).join(Quiz, Question.quiz_id == Quiz.id)
                         .where(Quiz.subject_id == subject_id).order_by(Question.id.desc()).limit(300)).all()
    return [txt for txt, tid in rows if tid in topic_ids][:40][::-1]


async def create_quiz(user_id: int, subject_id: int, kind: str = "daily", n: int | None = None) -> Quiz:
    """kind: daily — темы дня и повторение; extra — «Пройти ещё»: новые вопросы по темам дня и слабым темам;
    review — только слабые темы; final — весь курс. n — сколько вопросов (по умолчанию 10, итоговый — 15).
    Если у предмета устный зачёт, все вопросы открытые."""
    if kind not in QUIZ_KINDS:
        raise UserError("Неизвестный тип теста.")
    subj = get_subject(user_id, subject_id)
    user = get_user(user_id)
    all_topics = topics_of(subject_id)
    if not all_topics:
        raise UserError("Сначала загрузите материалы курса.")
    by_id = {t.id: t for t in all_topics}
    n = max(MIN_N, min(MAX_N, int(n or DEFAULT_N[kind])))
    day = today_day(subject_id)
    avoid: list[str] = []

    if kind == "final" or (kind == "daily" and day and day.kind == "final"):
        kind = "final"
        ordered = sorted(all_topics, key=lambda t: (t.mastery if t.mastery is not None else -1))
        chosen = ordered[:max(10, n // 2)]
    elif kind == "review":
        chosen = [t for t in all_topics if t.mastery is not None and t.mastery < WEAK]
        if not chosen:
            raise UserError("Слабых тем пока нет — пройдите тест по темам дня.")
    else:
        ids = (day.topic_ids + day.review_topic_ids) if day else []
        chosen = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
        if kind == "extra":
            # Темы дня + слабые и ещё не проверенные, чтобы было из чего составить новые вопросы
            extra = [t for t in all_topics if t not in chosen and (t.mastery is None or t.mastery < MASTERED)]
            chosen = (chosen + extra)[:max(3, len(chosen), n // 2)] or all_topics[:max(3, n // 2)]
            avoid = _asked_before(subject_id, {t.id for t in chosen})
        if not chosen:  # плана нет или на сегодня пусто — берём ещё не проверенные темы
            chosen = [t for t in all_topics if t.mastery is None][:3] or all_topics[:3]
        if len(chosen) * PER_TOPIC < n:
            # Большой тест: по 2–3 темам дня столько разных вопросов не составить — добавляем
            # другие темы, сначала не проверенные и слабые
            rest = sorted((t for t in all_topics if t not in chosen),
                          key=lambda t: (t.mastery is not None, t.mastery or 0))
            chosen = chosen + rest[:max(0, -(-n // PER_TOPIC) - len(chosen))]

    oral = subj.exam_format == "oral"
    qkind = "open" if oral else "choice"
    chosen_ids = {t.id for t in chosen}
    # Вопросы студента, присланные на фото, попадают в тесты с вариантами (кроме повторения слабых тем):
    # их не больше трети теста, выбираются случайно
    own = [] if oral or kind == "review" else _own_photo_questions(user_id, subject_id)
    own = random.sample(own, min(len(own), max(1, n // 3))) if own else []
    # Сначала берём готовые вопросы из запаса предмета (сгенерированы раньше «на вырост»)
    with SessionLocal() as s:
        stock = list(s.scalars(select(Question).join(Quiz, Question.quiz_id == Quiz.id).where(
            Quiz.subject_id == subject_id, Quiz.kind == pool_kind(user.lang), Question.kind == qkind,
            Question.topic_id.in_(chosen_ids)).order_by(Question.id)))
    taken = stock[:n - len(own)]
    need = n - len(own) - len(taken)

    generated = []
    if need > 0:
        # Генерируем с запасом: лишние вопросы лягут в запас и пойдут в следующий тест без обращения к ИИ
        # Добираем последнюю пачку до полной: лишние вопросы лягут в запас без дополнительных запросов к ИИ
        ask_n = need + (-need) % ai.BATCH
        avoid = avoid + [q.text for q in stock]
        chunks = _gather_chunks(chosen)
        topics_arg = [{"id": t.id, "title": t.title} for t in chosen]
        topic_chunks = {t.id: list(t.chunk_ids) for t in chosen}
        try:
            if oral:
                generated = await ai.generate_open_questions(topics_arg, chunks, ask_n, user.lang,
                                                             topic_chunks=topic_chunks, avoid=avoid)
            else:
                generated = await ai.generate_questions(topics_arg, chunks, ask_n, user.lang,
                                                        topic_chunks=topic_chunks, avoid=avoid)
        except ai.AIError as e:
            if not taken and not own:
                raise UserError(str(e))
            generated = []  # ИИ недоступен, но в запасе или среди фото-вопросов что-то есть — тест будет короче

    def new_question(q, quiz_id: int) -> Question:
        if oral:
            return Question(quiz_id=quiz_id, position=0, topic_id=q.topic_id, text=q.question, kind="open",
                            options=[], correct=-1, explanation=q.reference_answer, source_chunk_id=q.source_chunk_id)
        return Question(quiz_id=quiz_id, position=0, topic_id=q.topic_id, text=q.question, options=q.options,
                        correct=q.correct_index, explanation=q.explanation, source_chunk_id=q.source_chunk_id)

    with SessionLocal() as s:
        quiz = Quiz(subject_id=subject_id, kind=kind)
        s.add(quiz)
        s.flush()
        own_rows = [Question(quiz_id=quiz.id, position=0, topic_id=0, text=q["text"], options=q["options"],
                             correct=q["correct"], explanation=q["explanation"], kind="choice", photo_qid=q["id"])
                    for q in own]
        rows = own_rows + [s.get(Question, q.id) for q in taken] + [new_question(q, quiz.id)
                                                                    for q in generated[:need]]
        random.shuffle(rows)
        for i, row in enumerate(rows):
            row.quiz_id, row.position = quiz.id, i
        s.add_all(rows)
        surplus = generated[need:]
        if surplus:
            pool = s.scalar(select(Quiz).where(Quiz.subject_id == subject_id, Quiz.kind == pool_kind(user.lang)))
            if pool is None:
                pool = Quiz(subject_id=subject_id, kind=pool_kind(user.lang))
                s.add(pool)
                s.flush()
            s.add_all(new_question(q, pool.id) for q in surplus)
        s.commit()
        quiz_id = quiz.id
    return get_quiz(user_id, quiz_id)  # с загруженными вопросами


def get_quiz(user_id: int, quiz_id: int) -> Quiz:
    with SessionLocal() as s:
        quiz = s.get(Quiz, quiz_id)
        if not quiz or quiz.subject.user_id != user_id or is_pool(quiz.kind):
            raise UserError("Тест не найден.")
        quiz.questions  # загрузить вопросы
        return quiz


def answer_question(user_id: int, question_id: int, answer: int) -> Question:
    with SessionLocal() as s:
        q = s.get(Question, question_id)
        if not q or q.quiz.subject.user_id != user_id or is_pool(q.quiz.kind):
            raise UserError("Вопрос не найден.")
        if q.quiz.finished_at:
            raise UserError("Этот тест уже завершён.")
        if q.kind == "open":
            raise UserError("На этот вопрос нужно ответить своими словами.")
        if not 0 <= int(answer) < len(q.options or []):
            raise UserError("Такого варианта ответа нет.")
        q.just_answered = q.user_answer is None  # False — повторное нажатие на уже отвеченный вопрос
        if q.just_answered:
            q.user_answer = int(answer)
            s.commit()
        return q


def _open_question(user_id: int, question_id: int) -> tuple[Question, str]:
    """Открытый вопрос и текст лекции для его проверки."""
    with SessionLocal() as s:
        q = s.get(Question, question_id)
        if not q or q.quiz.subject.user_id != user_id or is_pool(q.quiz.kind):
            raise UserError("Вопрос не найден.")
        if q.kind != "open":
            raise UserError("Это вопрос с вариантами ответа.")
        if q.quiz.finished_at:
            raise UserError("Этот тест уже завершён.")
    return q, chunk_text(q.source_chunk_id) if q.source_chunk_id else ""


async def answer_open(user_id: int, question_id: int, text: str, replace: bool = False) -> Question:
    """Ответ своими словами (или расшифровка голосового) сохраняется без обращения к ИИ.
    Все ответы теста ИИ проверяет одним запросом при завершении (grade_pending) — так экономится лимит.
    replace=True — студент исправляет свой ответ (например, голос распознан неверно): пока ответ
    не оценён, засчитывается последний вариант."""
    text = (text or "").strip()[:8000]
    if not text:
        raise UserError("Ответ пустой. Напишите ответ или запишите голосовое.")
    _open_question(user_id, question_id)
    with SessionLocal() as s:
        q = s.get(Question, question_id)
        q.replaced = q.user_text is not None and replace and q.score is None
        q.just_answered = q.user_text is None or q.replaced  # False — повторная отправка, ответ уже принят
        if q.just_answered:
            q.user_text = text
            s.commit()
        return q


async def grade_pending(user_id: int, quiz_id: int) -> int:
    """Проверяет ИИ все ещё не оценённые открытые ответы теста (1 запрос на 20 ответов). Возвращает их число."""
    quiz = get_quiz(user_id, quiz_id)
    pending = [q for q in quiz.questions if q.kind == "open" and q.user_text is not None and q.score is None]
    if not pending or quiz.finished_at:
        return 0
    user = get_user(user_id)
    # Пачками по ai.BATCH; оценки каждой пачки сохраняются сразу — если лимит ИИ кончится посреди
    # большого теста, при повторном «Завершить» проверяются только оставшиеся ответы.
    for k in range(0, len(pending), ai.BATCH):
        part = pending[k:k + ai.BATCH]
        items = [{"question": q.text, "reference": q.explanation, "answer": q.user_text,
                  "lecture": chunk_text(q.source_chunk_id) if q.source_chunk_id else ""} for q in part]
        try:
            grades = await ai.grade_open_answers(items, user.lang)
        except ai.AIError as e:
            raise UserError(f"{e} Ответы сохранены — нажмите «Завершить» ещё раз чуть позже.")
        with SessionLocal() as s:
            for q, g in zip(part, grades):
                row = s.get(Question, q.id)
                if row.score is None:
                    row.score = round(g.score / 100, 3)
                    row.feedback = g.feedback
            s.commit()
    return len(pending)


async def answer_voice(user_id: int, question_id: int, data: bytes, mime: str,
                       replace: bool = True) -> tuple[Question, str]:
    """Голосовой ответ: расшифровка (с подсказкой — текстом вопроса) → сохранение.
    Повторное голосовое на тот же вопрос заменяет ответ, пока он не оценён. Возвращает (вопрос, расшифровка)."""
    q, _ = _open_question(user_id, question_id)
    if not data:
        raise UserError("Голосовое пустое — запишите ещё раз.")
    try:
        user = get_user(user_id)
        transcript = await ai.transcribe_audio(data, mime or "audio/ogg", user.lang if user else "ru", q.text)
    except ai.AIError as e:
        raise UserError(str(e))
    if not transcript:
        raise UserError("Не расслышал ответ — запишите голосовое ещё раз или напишите текстом.")
    return await answer_open(user_id, question_id, transcript, replace=replace), transcript


def finish_quiz(user_id: int, quiz_id: int) -> dict:
    """Подводит итог: обновляет освоение тем и ставит слабые темы на повторение."""
    with SessionLocal() as s:
        quiz = s.get(Quiz, quiz_id)
        if not quiz or quiz.subject.user_id != user_id or is_pool(quiz.kind):
            raise UserError("Тест не найден.")
        if not quiz.finished_at and any(q.kind == "open" and q.user_text is not None and q.score is None
                                         for q in quiz.questions):
            raise UserError("Ответы ещё не проверены ИИ. Нажмите «Завершить» ещё раз.")
        answered = [q for q in quiz.questions if q.answered]
        per_topic: dict[int, list[float]] = {}
        for q in answered:
            per_topic.setdefault(q.topic_id, []).append(q.mark)

        if not quiz.finished_at:
            for topic_id, marks in per_topic.items():
                t = s.get(Topic, topic_id)
                if not t:
                    continue
                ratio = sum(marks) / len(marks)
                t.mastery = ratio if t.mastery is None else round(0.5 * t.mastery + 0.5 * ratio, 3)
                t.answered += len(marks)
            quiz.finished_at = datetime.now()
            quiz.score = (sum(sum(m) for m in per_topic.values()) / len(answered)) if answered else 0.0

            today = date.today()
            day = s.scalar(select(PlanDay).where(PlanDay.subject_id == quiz.subject_id, PlanDay.day == today))
            if day and answered and quiz.kind in ("daily", "final"):
                day.done = True
            weak_ids = [tid for tid, m in per_topic.items() if tid and sum(m) / len(m) < WEAK]
            if weak_ids:
                nxt = s.scalar(select(PlanDay).where(PlanDay.subject_id == quiz.subject_id, PlanDay.day > today)
                               .order_by(PlanDay.day).limit(1))
                if nxt:
                    nxt.review_topic_ids = list(dict.fromkeys(list(nxt.review_topic_ids) + weak_ids))
            s.commit()

        topics = {t.id: t for t in s.scalars(select(Topic).where(Topic.id.in_(per_topic.keys())))}
        return {
            "score": quiz.score,
            "kind": quiz.kind,
            "open": any(q.kind == "open" for q in quiz.questions),
            "correct": _num(sum(sum(m) for m in per_topic.values())),
            "total": len(answered),
            "topics": [{"id": tid, "title": topics[tid].title if tid in topics else "?",
                        "correct": _num(sum(m)), "total": len(m), "weak": sum(m) / len(m) < WEAK}
                       for tid, m in per_topic.items() if tid],  # topic_id 0 — вопросы студента, без темы
        }


def _num(x: float) -> float | int:
    """7.0 → 7, 6.55 → 6.6 (баллы за открытые ответы бывают дробными)."""
    x = round(x, 1)
    return int(x) if x == int(x) else x


# ---------- Прогресс ----------

def topic_status(t: Topic) -> str:
    if t.mastery is None:
        return "new"
    if t.mastery >= MASTERED:
        return "good"
    if t.mastery >= WEAK:
        return "ok"
    return "weak"


def subject_overview(user_id: int, subject_id: int) -> dict:
    subj = get_subject(user_id, subject_id)
    topics = topics_of(subject_id)
    by_id = {t.id: t for t in topics}
    with SessionLocal() as s:
        materials = list(s.scalars(select(Material).where(Material.subject_id == subject_id)))
        quizzes = list(s.scalars(select(Quiz).where(Quiz.subject_id == subject_id, Quiz.finished_at.is_not(None))
                                 .order_by(Quiz.finished_at.desc())))
        mat_list = [{"id": m.id, "filename": m.filename, "chunks": len(m.chunks),
                     "created_at": m.created_at.isoformat()} for m in materials]
    tested = [t for t in topics if t.mastery is not None]
    readiness = round(100 * sum(t.mastery for t in tested) / len(topics)) if topics else 0
    return {
        "id": subj.id, "title": subj.title, "exam_date": subj.exam_date.isoformat(),
        "exam_format": subj.exam_format or "test",
        "days_left": (subj.exam_date - date.today()).days,
        "readiness": readiness,
        "topics": [{"id": t.id, "title": t.title, "summary": t.summary, "difficulty": t.difficulty,
                    "mastery": t.mastery, "answered": t.answered, "status": topic_status(t)} for t in topics],
        "plan": [{"id": d.id, "day": d.day.isoformat(), "kind": d.kind, "done": d.done,
                  "topics": [{"id": i, "title": by_id[i].title} for i in d.topic_ids if i in by_id],
                  "review": [{"id": i, "title": by_id[i].title} for i in d.review_topic_ids if i in by_id]}
                 for d in plan_of(subject_id)],
        "materials": mat_list,
        "quizzes": [{"id": q.id, "kind": q.kind, "score": q.score,
                     "finished_at": q.finished_at.isoformat()} for q in quizzes],
    }


# ---------- Игровой прогресс: серия дней, очки, уровни ----------

POINTS_PER_CORRECT = 10   # за каждый верный ответ (открытый ответ — пропорционально оценке ИИ)
POINTS_PER_QUIZ = 20      # за каждый законченный тест
POINTS_PER_PLAN_DAY = 15  # за каждый выполненный день плана


def _level(points: int) -> dict:
    """Уровень n требует 100 + 50·(n−1) очков: 1-й — 100, 2-й — 150, 3-й — 200…"""
    level, need, left = 1, 100, points
    while left >= need:
        left -= need
        level += 1
        need = 100 + 50 * (level - 1)
    return {"level": level, "level_points": left, "level_size": need}


def _streak(days: set[date], today: date) -> int:
    """Сколько дней подряд (до сегодня или вчера) пройден хотя бы один тест."""
    streak, d = 0, today if today in days else today - timedelta(days=1)
    while d in days:
        streak, d = streak + 1, d - timedelta(days=1)
    return streak


def game_stats(user_id: int) -> dict:
    today = date.today()
    with SessionLocal() as s:
        subj_ids = list(s.scalars(select(Subject.id).where(Subject.user_id == user_id)))
        if not subj_ids:
            return {"points": 0, "streak": 0, "today_done": False, **_level(0)}
        quizzes = list(s.scalars(select(Quiz).where(Quiz.subject_id.in_(subj_ids), Quiz.finished_at.is_not(None))))
        questions = list(s.scalars(select(Question).where(
            Question.quiz_id.in_([q.id for q in quizzes]),
            or_(Question.user_answer.is_not(None), Question.score.is_not(None))))) if quizzes else []
        plan_done = len(s.scalars(select(PlanDay.id).where(PlanDay.subject_id.in_(subj_ids), PlanDay.done)).all())
    # тест без единого ответа (закрыли сразу) не даёт ни очков, ни дня серии
    with_answers = {q.quiz_id for q in questions}
    quizzes = [q for q in quizzes if q.id in with_answers]
    points = round(POINTS_PER_CORRECT * sum(q.mark for q in questions)
                   + POINTS_PER_QUIZ * len(quizzes) + POINTS_PER_PLAN_DAY * plan_done)
    days = {q.finished_at.date() for q in quizzes}
    return {"points": points, "streak": _streak(days, today), "today_done": today in days, **_level(points)}


def user_profile(user_id: int) -> dict:
    """Профиль: данные пользователя и прогресс по всем предметам для страницы «Профиль»."""
    today = date.today()
    with SessionLocal() as s:
        user = s.get(User, user_id)
        subjects = list(s.scalars(select(Subject).where(Subject.user_id == user_id).order_by(Subject.exam_date)))
        subj_ids = [x.id for x in subjects]
        topics = list(s.scalars(select(Topic).where(Topic.subject_id.in_(subj_ids)))) if subj_ids else []
        quizzes = list(s.scalars(select(Quiz).where(Quiz.subject_id.in_(subj_ids), Quiz.finished_at.is_not(None))
                                 .order_by(Quiz.finished_at.desc()))) if subj_ids else []
        questions = list(s.scalars(select(Question).where(
            Question.quiz_id.in_([q.id for q in quizzes]),
            or_(Question.user_answer.is_not(None), Question.score.is_not(None))))) if quizzes else []
        plan_days = list(s.scalars(select(PlanDay).where(PlanDay.subject_id.in_(subj_ids)))) if subj_ids else []
        n_materials = len(s.scalars(select(Material.id).where(Material.subject_id.in_(subj_ids))).all()) \
            if subj_ids else 0

    titles = {x.id: x.title for x in subjects}
    per_quiz: dict[int, list[float]] = {}
    for q in questions:
        per_quiz.setdefault(q.quiz_id, []).append(q.mark)
    correct = _num(sum(sum(v) for v in per_quiz.values()))
    answered = len(questions)

    days_with_tests = {q.finished_at.date() for q in quizzes if q.id in per_quiz}
    streak = _streak(days_with_tests, today)

    status_counts = {"good": 0, "ok": 0, "weak": 0, "new": 0}
    for t in topics:
        status_counts[topic_status(t)] += 1

    subj_list = []
    for x in subjects:
        st = [t for t in topics if t.subject_id == x.id]
        sq = [q for q in quizzes if q.subject_id == x.id]
        sp = [p for p in plan_days if p.subject_id == x.id]
        subj_list.append({
            "id": x.id, "title": x.title, "exam_date": x.exam_date.isoformat(),
            "days_left": (x.exam_date - today).days,
            "readiness": round(100 * sum(t.mastery or 0 for t in st) / len(st)) if st else 0,
            "topics": len(st),
            "good": sum(topic_status(t) == "good" for t in st),
            "weak": sum(topic_status(t) == "weak" for t in st),
            "quizzes": len(sq),
            "last_score": sq[0].score if sq else None,
            "plan_done": sum(p.done for p in sp), "plan_total": len(sp),
        })

    weak = sorted((t for t in topics if t.mastery is not None and topic_status(t) in ("weak", "ok")),
                  key=lambda t: t.mastery)[:8]
    return {
        "user": {"name": user.name, "lang": user.lang,
                 "account": "test" if user.tg_id < 0 else "telegram",
                 "since": user.created_at.date().isoformat()},
        "stats": {
            "subjects": len(subjects), "topics": len(topics), "materials": n_materials,
            "quizzes": len(quizzes), "answered": answered, "correct": correct,
            "accuracy": round(100 * correct / answered) if answered else None,
            "readiness": round(sum(x["readiness"] for x in subj_list) / len(subj_list)) if subj_list else 0,
            "streak": streak, "active_days": len(days_with_tests),
            "plan_done": sum(p.done for p in plan_days), "plan_total": len(plan_days),
        },
        "game": game_stats(user_id),
        "topic_status": status_counts,
        "subjects": subj_list,
        "activity": [{"day": (today - timedelta(days=i)).isoformat(),
                      "quizzes": sum(1 for q in quizzes if q.finished_at.date() == today - timedelta(days=i))}
                     for i in range(13, -1, -1)],
        "weak_topics": [{"title": t.title, "subject": titles.get(t.subject_id, ""),
                         "mastery": t.mastery} for t in weak],
        "recent": [{"id": q.id, "kind": q.kind, "subject": titles.get(q.subject_id, ""), "score": q.score,
                    "correct": _num(sum(per_quiz.get(q.id, []))), "total": len(per_quiz.get(q.id, [])),
                    "finished_at": q.finished_at.isoformat()} for q in quizzes[:10]],
    }


# ---------- Викторины для Quizizz ----------

def create_victorina(user_id: int, title: str, subject_id: int | None = None) -> Victorina:
    with SessionLocal() as s:
        v = Victorina(user_id=user_id, title=title.strip()[:200] or "Викторина", subject_id=subject_id)
        s.add(v)
        s.commit()
        return v


def get_victorina(user_id: int, victorina_id: int) -> Victorina:
    with SessionLocal() as s:
        v = s.get(Victorina, victorina_id)
        if not v or v.user_id != user_id:
            raise UserError("Викторина не найдена.")
        v.questions  # загрузить вопросы
        return v


def last_victorina(user_id: int) -> Victorina | None:
    with SessionLocal() as s:
        v = s.scalar(select(Victorina).where(Victorina.user_id == user_id).order_by(Victorina.id.desc()).limit(1))
        if v:
            v.questions
        return v


def _append_vquestions(victorina_id: int, items: list[dict]) -> int:
    with SessionLocal() as s:
        start = len(s.scalars(select(VQuestion.id).where(VQuestion.victorina_id == victorina_id)).all())
        s.add_all(VQuestion(victorina_id=victorina_id, position=start + i, **item) for i, item in enumerate(items))
        s.commit()
    return len(items)


async def generate_victorina(user_id: int, victorina_id: int, topic_ids: list[int], n: int) -> int:
    """ИИ составляет n вопросов только по выбранным темам текущего предмета."""
    v = get_victorina(user_id, victorina_id)
    if not v.subject_id:
        raise UserError("У этой викторины нет предмета — темы выбрать нельзя.")
    chosen = [t for t in topics_of(v.subject_id) if t.id in set(topic_ids)]
    if not chosen:
        raise UserError("Выберите хотя бы одну тему.")
    n = max(MIN_N, min(MAX_N, int(n)))
    user = get_user(user_id)
    try:
        generated = await ai.generate_questions([{"id": t.id, "title": t.title} for t in chosen],
                                                _gather_chunks(chosen), n, user.lang,
                                                topic_chunks={t.id: list(t.chunk_ids) for t in chosen})
    except ai.AIError as e:
        raise UserError(str(e))
    titles = {t.id: t.title for t in chosen}
    return _append_vquestions(victorina_id, [
        {"text": q.question, "options": q.options, "correct": q.correct_index, "explanation": q.explanation,
         "topic_title": titles.get(q.topic_id, ""), "source": "ai"} for q in generated])


def _compact_photo(data: bytes) -> bytes:
    """Фото вопроса → JPEG до 1280 px: в базе и в Telegram не нужны полноразмерные снимки с телефона."""
    import io
    from PIL import Image, ImageOps
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception:
        return data  # не открылось как картинка — сохраняем как есть
    img.thumbnail((1280, 1280))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


def _question_photo(page: int, photos: list[bytes] | None) -> dict:
    """Фото прикрепляется только к вопросу, которому оно привязано: номер картинки или страницы N (1-based)
    из метки в тексте. Вопрос без метки (page=0) или с неверным номером — без фото."""
    if not photos or not 1 <= page <= len(photos):
        return {}
    return {"image": _compact_photo(photos[page - 1]), "image_token": secrets.token_urlsafe(18)}


async def import_questions(user_id: int, victorina_id: int, text: str,
                           photos: list[bytes] | None = None) -> int:
    """Готовые вопросы пользователя (любой формат) → вопросы викторины.
    photos — фото (или картинки из документа), с которых распознан текст: вопрос получает фото,
    только если к нему привязана метка картинки (см. _question_photo)."""
    get_victorina(user_id, victorina_id)
    if len(text.strip()) < 10:
        raise UserError("Не нашёл вопросов в сообщении.")
    try:
        parsed = await ai.parse_questions(text[:100000])
    except ai.AIError as e:
        raise UserError(str(e))
    if not parsed:
        raise UserError("Не удалось распознать вопросы. Отметьте правильный вариант звёздочкой (*) "
                        "или строкой «Ответ: B» — пример есть в подсказке /import.")
    return _append_vquestions(victorina_id, [
        {"text": q.question, "options": [strip_option_letter(o) for o in q.options[:5]], "correct": q.correct_index,
         "explanation": q.explanation, "source": "user", **_question_photo(q.page, photos)} for q in parsed])


def vquestion_photo(user_id: int, question_id: int) -> bytes | None:
    """Фото вопроса викторины (только для владельца викторины)."""
    with SessionLocal() as s:
        q = s.get(VQuestion, question_id)
        if not q or q.victorina.user_id != user_id:
            return None
        return q.image


def photo_by_token(token: str) -> bytes | None:
    """Фото по публичной ссылке. Токен случайный и длинный, поэтому угадать ссылку нельзя."""
    if not token or len(token) > 64:
        return None
    with SessionLocal() as s:
        q = s.scalar(select(VQuestion).where(VQuestion.image_token == token))
        return q.image if q else None


def photo_url(token: str | None) -> str:
    """Публичная ссылка на фото для столбца Image Link в файле Quizizz (пусто, если фото нет)."""
    return f"{WEB_APP_URL}/api/images/{token}" if token else ""


async def text_from_images(images: list[tuple[bytes, str]], progress=None) -> str:
    """Текст с фото (например, сфотографированные вопросы для /import)."""
    try:
        return _normalize(await images_text(images, progress))
    except (IngestError, ai.AIError) as e:
        raise UserError(str(e))


async def text_and_images_from_upload(filename: str, data: bytes, progress=None) -> tuple[str, list[bytes]]:
    """Текст и картинки из файла с вопросами. Картинки есть в PDF и DOCX: в тексте они стоят как
    «[картинка N]» на своём месте. Для остальных форматов картинок нет."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("pdf", "docx"):
        try:
            return await extract_with_images(filename, data, progress)
        except (IngestError, ai.AIError) as e:
            raise UserError(str(e))
    return await text_from_upload(filename, data, progress), []


async def text_from_upload(filename: str, data: bytes, progress=None) -> str:
    """Текст из файла с готовыми вопросами: txt, docx, pdf (в т.ч. скан), фото, xlsx, csv."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("xlsx", "xlsm"):
        import io
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise UserError("Не удалось открыть таблицу Excel.")
        rows = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if cells:
                    rows.append(" | ".join(cells))
        return "Таблица (столбцы разделены «|»):\n" + "\n".join(rows)
    if ext == "csv":
        return "Таблица CSV:\n" + decode_text(data)
    try:
        return await extract_text(filename, data, progress)
    except (IngestError, ai.AIError) as e:
        raise UserError(str(e))


def toggle_vquestion(user_id: int, question_id: int) -> int:
    """Включает/исключает вопрос из викторины. Возвращает id викторины."""
    with SessionLocal() as s:
        q = s.get(VQuestion, question_id)
        if not q or q.victorina.user_id != user_id:
            raise UserError("Вопрос не найден.")
        q.included = not q.included
        s.commit()
        return q.victorina_id


def set_all_vquestions(user_id: int, victorina_id: int, included: bool) -> None:
    get_victorina(user_id, victorina_id)
    with SessionLocal() as s:
        for q in s.scalars(select(VQuestion).where(VQuestion.victorina_id == victorina_id)):
            q.included = included
        s.commit()


# Столбцы шаблона импорта из таблицы Quizizz / Wayground.
QUIZIZZ_HEADERS = ["Question Text", "Question Type", "Option 1", "Option 2", "Option 3", "Option 4",
                   "Option 5", "Correct Answer", "Time in seconds", "Image Link", "Answer explanation"]


def export_quizizz(user_id: int, victorina_id: int) -> tuple[str, bytes, int]:
    """Excel-файл в формате импорта Quizizz: (имя файла, содержимое, число вопросов)."""
    import io
    import re as _re
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    v = get_victorina(user_id, victorina_id)
    included = [q for q in v.questions if q.included]
    if not included:
        raise UserError("В викторине нет выбранных вопросов.")
    wb = Workbook()
    ws = wb.active
    ws.title = "Quizizz"
    ws.append(QUIZIZZ_HEADERS)
    for q in included:
        opts = (list(q.options) + [""] * 5)[:5]
        ws.append([q.text, "Multiple Choice", *opts, str(q.correct + 1), q.time_sec, photo_url(q.image_token),
                   q.explanation])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    widths = [60, 16, 28, 28, 28, 28, 28, 15, 15, 14, 50]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    safe = _re.sub(r"[^\w\- ]+", "", v.title, flags=_re.UNICODE).strip().replace(" ", "_")[:60] or "victorina"
    return f"Quizizz_{safe}.xlsx", buf.getvalue(), len(included)


# ---------- Вход в веб-приложение ----------

def create_login_token(user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    with SessionLocal() as s:
        s.add(LoginToken(token=token, user_id=user_id, expires_at=datetime.now() + timedelta(minutes=15)))
        s.commit()
    return token


def consume_login_token(token: str) -> int | None:
    with SessionLocal() as s:
        lt = s.get(LoginToken, token)
        if not lt:
            return None
        user_id = lt.user_id if lt.expires_at > datetime.now() else None
        s.delete(lt)
        s.commit()
        return user_id


# ---------- Напоминания ----------

def due_reminders() -> list[tuple[int, str, PlanDay, str]]:
    """Сегодняшние дни плана, о которых ещё не напомнили: (tg_id, язык, день, предмет)."""
    with SessionLocal() as s:
        rows = s.execute(
            select(PlanDay, Subject, User).join(Subject, PlanDay.subject_id == Subject.id)
            .join(User, Subject.user_id == User.id)
            .where(PlanDay.day == date.today(), PlanDay.reminded.is_(False), PlanDay.done.is_(False))
        ).all()
        return [(u.tg_id, u.lang, d, subj.title) for d, subj, u in rows]


def mark_reminded(day_id: int) -> None:
    with SessionLocal() as s:
        d = s.get(PlanDay, day_id)
        if d:
            d.reminded = True
            s.commit()
