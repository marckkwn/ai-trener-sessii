"""Большие тесты: ИИ составляет вопросы пачками по 20 (1 запрос на пачку), проверка устных — тоже пачками.
Сеть не нужна — работает режим mock и подменённые функции.

Запуск:  .venv\\Scripts\\python tests\\batch_test.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'b.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai, services as svc  # noqa: E402

TOPICS = [{"id": 1, "title": "Оптика"}, {"id": 2, "title": "Механика"}]
CHUNKS = {1: " ".join(f"Опыт номер{k} показывает, что световой луч преломляется под углом{k}." for k in range(80)),
          2: " ".join(f"Задача номер{k} показывает, что тяжёлое тело ускоряется постоянно{k}." for k in range(80))}


async def main():
    assert svc.MAX_N == 100 and ai.BATCH == 20

    # 1. 45 вопросов → 3 запроса (20 + 20 + 5), все разные
    sizes: list[int] = []

    async def fake_once(topics, chunks, need, lang, topic_chunks=None, avoid=None):
        sizes.append(need)
        start = len(avoid or [])
        return [SimpleNamespace(question=f"Вопрос {start + k}") for k in range(need)]

    got = await ai._in_batches(fake_once, TOPICS, CHUNKS, 45, "ru", None, None)
    assert sizes == [20, 20, 5], sizes
    assert len(got) == 45 and len({q.question for q in got}) == 45

    # 2. ИИ повторяется → два пустых раунда подряд и стоп (без бесконечного цикла)
    sizes.clear()

    async def same_once(topics, chunks, need, lang, topic_chunks=None, avoid=None):
        sizes.append(need)
        return [SimpleNamespace(question=f"Одно и то же {k}") for k in range(min(need, 3))]

    got = await ai._in_batches(same_once, TOPICS, CHUNKS, 30, "ru", None, None)
    assert len(got) == 3 and len(sizes) == 3, (len(got), sizes)

    # 2б. ИИ каждый раз присылает по 1 новому вопросу → не больше 5 + 2 запросов на 100 вопросов
    sizes.clear()

    async def stingy_once(topics, chunks, need, lang, topic_chunks=None, avoid=None):
        sizes.append(need)
        return [SimpleNamespace(question=f"Скупой {len(sizes)}")]

    got = await ai._in_batches(stingy_once, TOPICS, CHUNKS, 100, "ru", None, None)
    assert len(sizes) == 7 and len(got) == 7, (len(sizes), len(got))

    # 3. Вторая пачка упала → отдаём то, что успели; первая упала → ошибка наружу
    n_calls = 0

    async def flaky_once(topics, chunks, need, lang, topic_chunks=None, avoid=None):
        nonlocal n_calls
        n_calls += 1
        if n_calls > 1:
            raise ai.AIError("лимит")
        return [SimpleNamespace(question=f"Q{k}") for k in range(need)]

    got = await ai._in_batches(flaky_once, TOPICS, CHUNKS, 50, "ru", None, None)
    assert len(got) == 20
    n_calls = 1
    try:
        await ai._in_batches(flaky_once, TOPICS, CHUNKS, 50, "ru", None, None)
        raise AssertionError("ошибка первой пачки должна дойти до пользователя")
    except ai.AIError:
        pass

    # 4. Режим mock: 45 вопросов с вариантами и 45 открытых — без повторов
    qs = await ai.generate_questions(TOPICS, CHUNKS, 45, "ru", topic_chunks={1: [1], 2: [2]})
    assert len(qs) == 45 and len({q.question for q in qs}) == 45, len(qs)
    oq = await ai.generate_open_questions(TOPICS, CHUNKS, 45, "ru", topic_chunks={1: [1], 2: [2]})
    assert len(oq) == 45 and len({q.question for q in oq}) == 45, len(oq)

    # 5. Проверка 45 устных ответов → 3 пачки, порядок оценок сохраняется
    items = [{"question": f"В{k}", "reference": "Свет распространяется прямолинейно",
              "answer": "Свет распространяется прямолинейно" if k % 2 else "не знаю"} for k in range(45)]
    grades = await ai.grade_open_answers(items, "ru")
    assert len(grades) == 45
    assert all((g.score > 50) == bool(k % 2) for k, g in enumerate(grades)), [g.score for g in grades[:4]]

    print("batch_test: OK")


asyncio.run(main())
