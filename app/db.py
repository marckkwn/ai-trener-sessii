"""Модели базы данных. Бот и веб-приложение работают с одной и той же базой."""
from datetime import date, datetime

from sqlalchemy import (
    JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text,
    create_engine, event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import DATABASE_URL

IS_SQLITE = DATABASE_URL.startswith("sqlite")
engine = create_engine(
    DATABASE_URL,
    # timeout: если база занята другой записью, ждать до 30 с, а не падать сразу
    connect_args={"check_same_thread": False, "timeout": 30} if IS_SQLITE else {},
    pool_pre_ping=True,
)

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):
        # WAL: чтение не блокируется записью — бот и сайт работают одновременно
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    lang: Mapped[str] = mapped_column(String(2), default="ru")  # ru | kk | en
    current_subject_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Меняется при выходе из сайта: старые cookie этого пользователя перестают действовать
    session_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    subjects: Mapped[list["Subject"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    exam_date: Mapped[date] = mapped_column(Date)
    # Формат экзамена: test — тест с вариантами; oral — устный зачёт (открытые вопросы,
    # студент отвечает текстом или голосом, ИИ оценивает ответ по лекциям)
    exam_format: Mapped[str] = mapped_column(String(10), default="test")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    user: Mapped[User] = relationship(back_populates="subjects")
    materials: Mapped[list["Material"]] = relationship(back_populates="subject", cascade="all, delete-orphan")
    topics: Mapped[list["Topic"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan", order_by="Topic.position")
    plan_days: Mapped[list["PlanDay"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan", order_by="PlanDay.day")
    quizzes: Mapped[list["Quiz"]] = relationship(back_populates="subject", cascade="all, delete-orphan")


class Material(Base):
    __tablename__ = "materials"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    subject: Mapped[Subject] = relationship(back_populates="materials")
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="material", cascade="all, delete-orphan", order_by="Chunk.idx")


class Chunk(Base):
    """Фрагмент лекции. ИИ ссылается на фрагменты, когда составляет вопросы и объяснения."""
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), index=True)
    idx: Mapped[int] = mapped_column(Integer)  # номер фрагмента внутри материала, с 1
    text: Mapped[str] = mapped_column(Text)
    material: Mapped[Material] = relationship(back_populates="chunks")


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[int] = mapped_column(Integer, default=2)  # 1 лёгкая, 2 средняя, 3 сложная
    chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    mastery: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0..1, None = ещё не проверяли
    answered: Mapped[int] = mapped_column(Integer, default=0)
    subject: Mapped[Subject] = relationship(back_populates="topics")


class PlanDay(Base):
    __tablename__ = "plan_days"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="study")  # study | final
    topic_ids: Mapped[list] = mapped_column(JSON, default=list)
    review_topic_ids: Mapped[list] = mapped_column(JSON, default=list)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    subject: Mapped[Subject] = relationship(back_populates="plan_days")


class Quiz(Base):
    __tablename__ = "quizzes"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="daily")  # daily | extra | review | final
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    subject: Mapped[Subject] = relationship(back_populates="quizzes")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="quiz", cascade="all, delete-orphan", order_by="Question.position")


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    topic_id: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON)
    correct: Mapped[int] = mapped_column(Integer)
    # Для вопроса с вариантами — пояснение; для открытого — эталонный ответ
    explanation: Mapped[str] = mapped_column(Text, default="")
    source_chunk_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_answer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # choice — вопрос с вариантами; open — открытый вопрос (устный зачёт)
    kind: Mapped[str] = mapped_column(String(10), default="choice")
    user_text: Mapped[str | None] = mapped_column(Text, nullable=True)   # ответ студента (текст или расшифровка голоса)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)    # оценка ИИ открытого ответа, 0..1
    feedback: Mapped[str] = mapped_column(Text, default="")              # комментарий ИИ к открытому ответу
    # Вопрос из викторины студента, присланный на фото: id вопроса викторины, где лежит фото (у вопросов ИИ — нет)
    photo_qid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quiz: Mapped[Quiz] = relationship(back_populates="questions")

    @property
    def has_photo(self) -> bool:
        return self.photo_qid is not None

    @property
    def answered(self) -> bool:
        # открытый ответ считается данным, как только студент его отправил (оценку ИИ ставит в конце теста)
        return self.user_text is not None if self.kind == "open" else self.user_answer is not None

    @property
    def mark(self) -> float:
        """Доля балла за вопрос: 0/1 для вопроса с вариантами, 0..1 для открытого."""
        if self.kind == "open":
            return self.score or 0.0
        return 1.0 if self.user_answer == self.correct else 0.0


class Victorina(Base):
    """Викторина для Quizizz: вопросы, сгенерированные ИИ по выбранным темам и/или присланные пользователем."""
    __tablename__ = "victorinas"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    subject_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    questions: Mapped[list["VQuestion"]] = relationship(
        back_populates="victorina", cascade="all, delete-orphan", order_by="VQuestion.position")


class VQuestion(Base):
    __tablename__ = "victorina_questions"
    id: Mapped[int] = mapped_column(primary_key=True)
    victorina_id: Mapped[int] = mapped_column(ForeignKey("victorinas.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON)
    correct: Mapped[int] = mapped_column(Integer)
    explanation: Mapped[str] = mapped_column(Text, default="")
    topic_title: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(10), default="ai")  # ai | user
    included: Mapped[bool] = mapped_column(Boolean, default=True)
    time_sec: Mapped[int] = mapped_column(Integer, default=30)
    # Фото, на котором студент прислал вопрос (сжатый JPEG). Грузится отдельно, только когда нужно.
    image: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    # Случайный токен для публичной ссылки на фото (её берёт Quizizz из столбца Image Link)
    image_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    victorina: Mapped[Victorina] = relationship(back_populates="questions")


class LoginToken(Base):
    """Одноразовая ссылка входа в веб-приложение, которую выдаёт бот."""
    __tablename__ = "login_tokens"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime)


def _add_missing_columns() -> None:
    """create_all не меняет существующие таблицы — новые столбцы добавляем сами (SQLite и PostgreSQL)."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                ddl_type = col.type.compile(dialect=engine.dialect)
                default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                sql = f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl_type}'
                if isinstance(default, str):
                    sql += " DEFAULT '" + default.replace("'", "''") + "'"
                elif isinstance(default, (int, float)) and not isinstance(default, bool):
                    sql += f" DEFAULT {default}"
                conn.execute(text(sql))


def _strip_option_letters() -> None:
    """Вопросы, сохранённые раньше, могли получить букву в тексте варианта («A) Алматы»), а бот сам ставит буквы.
    Убираем её один раз; повторный запуск ничего не меняет."""
    from sqlalchemy import select, update
    from .quiz_parse import strip_option_letter
    with SessionLocal() as s:
        for model in (VQuestion, Question):
            fixed = []
            for row_id, options in s.execute(select(model.id, model.options)).all():
                if not isinstance(options, list):
                    continue
                cleaned = [strip_option_letter(o) if isinstance(o, str) else o for o in options]
                if cleaned != options:
                    fixed.append((row_id, cleaned))
            for row_id, cleaned in fixed:
                s.execute(update(model).where(model.id == row_id).values(options=cleaned))
        s.commit()


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()
    _strip_option_letters()
