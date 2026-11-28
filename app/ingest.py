"""Извлечение текста из загруженных файлов и разбивка на фрагменты."""
import io
import re
from pathlib import Path
from typing import Awaitable, Callable

from . import ai

IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
               ".heic": "image/heic", ".heif": "image/heif"}
SUPPORTED = {".pdf", ".docx", ".pptx", ".txt", ".md", *IMAGE_TYPES}

SCAN_MIN_CHARS = 40      # меньше символов в текстовом слое — страница считается сканом
SCAN_BATCH = 8           # сколько отсканированных страниц отправлять в ИИ за один запрос
MAX_SCANNED_PAGES = 60   # больше — просим разделить файл (долго и дорого)

Progress = Callable[[str], Awaitable[None]] | None


class IngestError(Exception):
    pass


async def _pdf_text(data: bytes, progress: Progress) -> str:
    """Текст PDF по страницам. Страницы с текстовым слоем читаются сразу,
    отсканированные (картинки) распознаёт ИИ пачками по SCAN_BATCH страниц."""
    from pypdf import PdfReader, PdfWriter
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
    except Exception:
        raise IngestError("Не удалось открыть PDF. Возможно, он повреждён или защищён паролем.")
    if not pages:
        raise IngestError("В PDF нет страниц.")
    scanned = [i for i, t in enumerate(pages) if len(t) < SCAN_MIN_CHARS]
    if len(scanned) > MAX_SCANNED_PAGES:
        raise IngestError(f"В PDF {len(scanned)} отсканированных страниц — это слишком много за раз "
                          f"(максимум {MAX_SCANNED_PAGES}). Разделите файл на части.")

    # подряд идущие сканы → пачки до SCAN_BATCH страниц
    batches, cur = [], []
    for i in scanned:
        if cur and (i != cur[-1] + 1 or len(cur) >= SCAN_BATCH):
            batches.append(cur)
            cur = []
        cur.append(i)
    if cur:
        batches.append(cur)

    recognized: dict[int, str] = {}
    for n, batch in enumerate(batches, 1):
        first, last = batch[0] + 1, batch[-1] + 1
        if progress:
            await progress(f"распознаю отсканированные страницы {first}–{last} из {len(pages)}")
        writer = PdfWriter()
        for i in batch:
            writer.add_page(reader.pages[i])
        buf = io.BytesIO()
        writer.write(buf)
        recognized[batch[0]] = await ai.transcribe_pdf(buf.getvalue(), first, last)

    out = []
    for i, t in enumerate(pages):
        if i in recognized:
            out.append(recognized[i])
        elif len(t) >= SCAN_MIN_CHARS:
            out.append(f"Страница {i + 1}\n{t}")
    return "\n\n".join(out)


async def images_text(images: list[tuple[bytes, str]], progress: Progress = None) -> str:
    """Несколько фото (альбом) → один текст, страница за страницей."""
    out = []
    for n, (data, mime) in enumerate(images, 1):
        if progress and len(images) > 1:
            await progress(f"распознаю фото {n} из {len(images)}")
        text = await ai.transcribe_image(data, mime)
        if text:
            out.append(f"Страница {n}\n{text}" if len(images) > 1 else text)
    return "\n\n".join(out)


def _normalize(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 50:
        raise IngestError("В файле почти нет текста — распознать не удалось. Проверьте, что на фото "
                          "или скане хорошо видна страница целиком.")
    return text


async def extract_text(filename: str, data: bytes, progress: Progress = None) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise IngestError("Этот формат не поддерживается. Отправьте PDF, DOCX, PPTX, TXT или фото.")
    if ext == ".pdf":
        return _normalize(await _pdf_text(data, progress))
    if ext in IMAGE_TYPES:
        return _normalize(await images_text([(data, IMAGE_TYPES[ext])], progress))
    try:
        if ext == ".docx":
            import docx
            d = docx.Document(io.BytesIO(data))
            parts = [p.text for p in d.paragraphs]
            for table in d.tables:
                for row in table.rows:
                    parts.append(" | ".join(c.text for c in row.cells))
            text = "\n".join(parts)
        elif ext == ".pptx":
            from pptx import Presentation
            prs = Presentation(io.BytesIO(data))
            slides = []
            for i, slide in enumerate(prs.slides, 1):
                lines = [f"Слайд {i}"]
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        lines.append(shape.text_frame.text)
                slides.append("\n".join(lines))
            text = "\n\n".join(slides)
        else:
            text = data.decode("utf-8", errors="replace")
    except Exception:
        raise IngestError("Не удалось прочитать файл. Возможно, он повреждён или защищён паролем.")
    return _normalize(text)


def split_chunks(text: str, target: int = 1200) -> list[str]:
    """Разбивает текст на фрагменты примерно по target символов, по границам абзацев."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n(?=Слайд \d+)", text) if p.strip()]
    chunks, current = [], ""
    for p in paragraphs:
        while len(p) > target * 2:  # очень длинный абзац режем по предложениям
            cut = p.rfind(". ", 0, target * 2)
            cut = cut + 1 if cut > target // 2 else target * 2
            pieces = p[:cut].strip()
            p = p[cut:].strip()
            if current:
                chunks.append(current)
                current = ""
            chunks.append(pieces)
        if len(current) + len(p) + 2 > target and current:
            chunks.append(current)
            current = p
        else:
            current = f"{current}\n\n{p}" if current else p
    if current:
        chunks.append(current)
    return chunks
