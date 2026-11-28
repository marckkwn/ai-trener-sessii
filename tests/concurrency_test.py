"""Одновременная загрузка 12 файлов (как альбом в Telegram) не должна блокировать базу.
ИИ подменён заглушкой с задержкой 1 с, чтобы запросы пересекались по времени.

Запуск:  .venv\\Scripts\\python tests\\concurrency_test.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'c.db').as_posix()}"
os.environ["AI_PROVIDER"] = "mock"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai, services as svc  # noqa: E402
from app.db import init_db  # noqa: E402

_orig = ai.extract_topics


async def slow_topics(chunks, lang, syllabus_hint=""):
    await asyncio.sleep(1)  # как будто ИИ думает
    return await _orig(chunks, lang)


ai.extract_topics = slow_topics


async def main():
    init_db()
    u = svc.get_or_create_user(7, "Студент")
    s = svc.create_subject(u.id, "Тарих", date.today() + timedelta(days=10))
    svc.build_plan  # план появится после первой загрузки
    text = "\n\n".join(f"Раздел {i}. " + "Текст лекции. " * 60 for i in range(3)).encode()
    results = await asyncio.gather(*[svc.add_material(u.id, s.id, f"Дәріс {i}.txt", text) for i in range(12)],
                                   return_exceptions=True)
    errors = [r for r in results if isinstance(r, Exception)]
    assert not errors, errors
    ov = svc.subject_overview(u.id, s.id)
    assert len(ov["materials"]) == 12 and ov["topics"], (len(ov["materials"]), len(ov["topics"]))
    # провал ИИ не оставляет «пустой» материал
    async def boom(*a, **k):
        raise ai.AIError("тест")
    ai.extract_topics = boom
    try:
        await svc.add_material(u.id, s.id, "bad.txt", text)
    except svc.UserError:
        pass
    assert len(svc.subject_overview(u.id, s.id)["materials"]) == 12
    print("12 ФАЙЛОВ ОДНОВРЕМЕННО — БЕЗ БЛОКИРОВОК")


asyncio.run(main())
