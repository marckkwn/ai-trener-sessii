"""Разбор готовых вопросов с ответами, которые присылает пользователь.

Простой формат (работает и без ИИ):

    1. Что такое инфляция?
    A) Рост общего уровня цен *
    B) Снижение цен
    C) Рост зарплат
    D) Рост ВВП

Правильный вариант отмечается звёздочкой `*`, плюсом `+`, галочкой ✅
или отдельной строкой «Ответ: A» (можно «Жауап: A»). Вопросы разделяются пустой строкой
или номером. С ИИ (Claude или Gemini) формат может быть любым.
"""
import re
from dataclasses import dataclass, field

OPTION_RE = re.compile(r"^\s*(?:([A-Ea-eАБВГДабвгд]|[1-5])\s*[\).:]|[-•–])\s*(.+?)\s*$")
ANSWER_RE = re.compile(r"^\s*(?:правильный\s+)?(?:ответ|жауап|answer|дұрыс\s+жауап)\s*[:\-–]\s*(.+?)\s*$", re.I)
QNUM_RE = re.compile(r"^\s*(?:\d{1,3}\s*[\.\)]|вопрос\s*\d+[:.]?|сұрақ\s*\d+[:.]?)\s*", re.I)
NEW_Q_RE = re.compile(r"^\s*(?:вопрос|сұрақ)\s*\d+", re.I)  # «Вопрос 2. …» всегда начинает новый вопрос
MARK_IMG_RE = re.compile(r"\[картинка\s*(\d+)\]", re.I)  # метка картинки из DOCX: номер картинки в документе
MARK_RE = re.compile(r"\s*(?:\*|\(\+\)|\+|✅|✔|\(верно\)|\(правильно\)|\(дұрыс\))\s*$", re.I)
LETTERS = {c: i for i, c in enumerate("abcde")} | {c: i for i, c in enumerate("абвгд")}
# Буква варианта в начале текста: «A) …», «B. …», «в: …» — бот сам ставит буквы, поэтому её убираем
# Латиница и кириллица (А–Д, а также «С» и «Е», которые часто набирают вместо латинских C и E)
OPTION_LETTER_RE = re.compile(r"^\s*([A-Ea-eА-Да-дЕСсе])\s*([\)\.:])\s*(.*?)\s*$", re.DOTALL)
# «В. И. Ленин»: после точки одна заглавная буква с точкой — это инициалы, а не буква варианта
INITIALS_RE = re.compile(r"^[A-ZА-ЯЁ]\.")


def strip_option_letter(text: str) -> str:
    """«A) Алматы» → «Алматы». Текст без буквы (и инициалы вроде «В. И. Ленин») не меняется."""
    text = (text or "").strip()
    m = OPTION_LETTER_RE.match(text)
    if not m or not m.group(3):
        return text
    if m.group(2) == "." and INITIALS_RE.match(m.group(3)):
        return text
    return m.group(3)


@dataclass
class ParsedQuestion:
    question: str
    options: list[str] = field(default_factory=list)
    correct_index: int = -1
    explanation: str = ""
    page: int = 0  # номер фото/страницы, на которой напечатан вопрос (0 — неизвестно)


def _letter_index(token: str, options: list[str]) -> int:
    token = token.strip().rstrip(").:").lower()
    if token in LETTERS and LETTERS[token] < len(options):
        return LETTERS[token]
    if token.isdigit() and 1 <= int(token) <= len(options):
        return int(token) - 1
    for i, o in enumerate(options):  # ответ написан текстом варианта
        if o.lower().strip() == token:
            return i
    return -1


def parse_simple(text: str) -> list[ParsedQuestion]:
    questions: list[ParsedQuestion] = []
    cur: ParsedQuestion | None = None
    pending_page = 0  # метка картинки стоит до начала вопроса — она относится к следующему вопросу

    def flush():
        nonlocal cur
        if cur and len(cur.options) >= 2 and 0 <= cur.correct_index < len(cur.options) and cur.question.strip():
            questions.append(cur)
        cur = None

    letter_style = False  # варианты текущего вопроса помечены буквами (A, B…), а не цифрами

    for raw in text.splitlines():
        line = raw.strip()
        marker = MARK_IMG_RE.search(line)
        if marker:  # картинка стоит перед текстом вопроса: она относится к текущему вопросу, если его варианты ещё
            # не начались, иначе — к следующему (картинка после вариантов уже принадлежит новому вопросу)
            if cur is not None and cur.options:
                flush()
            if cur is not None:
                cur.page = int(marker.group(1))
            else:
                pending_page = int(marker.group(1))
            line = MARK_IMG_RE.sub("", line).strip()
            if not line:
                continue
        if not line:
            if cur and cur.options:
                flush()
            continue
        if cur is not None and NEW_Q_RE.match(line):
            flush()  # предыдущий вопрос без вариантов (например, заголовок) отбрасываем
        if cur is None:
            cur, letter_style = ParsedQuestion(question=QNUM_RE.sub("", line), page=pending_page), False
            pending_page = 0
            continue
        ans = ANSWER_RE.match(line)
        if ans:
            idx = _letter_index(ans.group(1), cur.options)
            if idx >= 0:
                cur.correct_index = idx
            continue
        if line.startswith(("+", "*")):  # «+ правильный вариант»
            cur.correct_index = len(cur.options)
            cur.options.append(MARK_RE.sub("", line.lstrip("+* ")).strip())
            continue
        opt = OPTION_RE.match(line)
        is_digit = bool(opt and opt.group(1) and opt.group(1).isdigit())
        # «2. Следующий вопрос?» после вариантов-букв — это новый вопрос, а не вариант
        new_question = opt and is_digit and cur.options and (letter_style or line.rstrip().endswith("?"))
        if opt and not new_question:
            if not cur.options:
                letter_style = not is_digit
            body = opt.group(2)
            if MARK_RE.search(body):
                cur.correct_index = len(cur.options)
            cur.options.append(MARK_RE.sub("", body).strip())
            continue
        if cur.options:  # строка без пометки варианта после вариантов — новый вопрос
            flush()
            cur, letter_style = ParsedQuestion(question=QNUM_RE.sub("", line)), False
        else:
            cur.question += " " + line
    flush()
    return questions
