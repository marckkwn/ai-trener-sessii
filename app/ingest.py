"""Извлечение текста из загруженных файлов и разбивка на фрагменты."""
import hashlib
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
PIC_MIN_PX = 100         # картинки меньше 100 px в одну сторону (значки, линии, маркеры списков) не берём

Progress = Callable[[str], Awaitable[None]] | None

BLIP_TAG = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
R_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


class IngestError(Exception):
    pass


def decode_text(data: bytes) -> str:
    """Текст из файла: UTF-8 (с меткой BOM или без), иначе Windows-1251 — так сохраняют txt и csv в русском Windows."""
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _is_picture(block: dict) -> bool:
    return block["type"] == 1 and block["width"] >= PIC_MIN_PX and block["height"] >= PIC_MIN_PX


def _png(data: bytes) -> bytes | None:
    """Картинка из PDF (JPEG, PNG, JPX, CMYK…) → PNG в RGB. None, если картинку не удалось открыть."""
    import pymupdf
    try:
        pix = pymupdf.Pixmap(data)
        if pix.n - pix.alpha != 3:  # серая или CMYK — переводим в RGB
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        return pix.tobytes("png")
    except Exception:
        return None


async def _pdf_with_images(data: bytes, progress: Progress) -> tuple[str, list[bytes]]:
    """PDF → текст по страницам и картинки.
    Текст идёт сверху вниз; картинка оставляет метку «[картинка N]» на своём месте.
    Страницы без текстового слоя (скан) распознаёт ИИ пачками по SCAN_BATCH страниц; картинки с них не берём.
    Картинка, которая повторяется на нескольких страницах (логотип, шапка), в вопросы не попадает."""
    import pymupdf
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass and not doc.authenticate(""):
            raise ValueError("защищён паролем")
    except Exception:
        raise IngestError("Не удалось открыть PDF. Возможно, он повреждён или защищён паролем.")
    total = doc.page_count
    if not total:
        raise IngestError("В PDF нет страниц.")

    texts = [page.get_text("text").strip() for page in doc]
    scanned = [i for i, t in enumerate(texts) if len(t) < SCAN_MIN_CHARS]
    scanned_set = set(scanned)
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

    recognized: dict[int, str] = {}  # первая страница пачки → распознанный текст пачки
    for batch in batches:
        first, last = batch[0] + 1, batch[-1] + 1
        if progress:
            await progress(f"распознаю отсканированные страницы {first}–{last} из {total}")
        part = pymupdf.open()
        part.insert_pdf(doc, from_page=batch[0], to_page=batch[-1])
        recognized[batch[0]] = await ai.transcribe_pdf(part.tobytes(), first, last)
        part.close()

    # блоки текстовых страниц с координатами: по ним понятно, где картинка стоит относительно текста
    blocks: dict[int, list[dict]] = {}
    pages_of_picture: dict[str, set[int]] = {}  # хэш картинки → на каких страницах она есть
    for i, page in enumerate(doc):
        if i in scanned_set:
            continue
        blocks[i] = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
        for b in blocks[i]:
            if _is_picture(b):
                pages_of_picture.setdefault(hashlib.sha1(b["image"]).hexdigest(), set()).add(i)

    images: list[bytes] = []
    out: list[str] = []
    for i in range(total):
        if i in recognized:
            out.append(recognized[i])
            continue
        if i in scanned_set:
            continue
        parts: list[str] = []
        for b in sorted(blocks[i], key=lambda blk: (blk["bbox"][1], blk["bbox"][0])):
            if b["type"] == 0:
                lines = ["".join(span["text"] for span in line["spans"]) for line in b["lines"]]
                text = "\n".join(line for line in lines if line.strip())
                if text:
                    parts.append(text)
            elif _is_picture(b) and len(pages_of_picture[hashlib.sha1(b["image"]).hexdigest()]) == 1:
                png = _png(b["image"])
                if png:
                    images.append(png)
                    parts.append(f"[картинка {len(images)}]")
        if parts:
            out.append("\n".join(parts))
    return "\n\n".join(out), images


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


def docx_with_images(data: bytes) -> tuple[str, list[bytes]]:
    """DOCX → текст по порядку и картинки из него. Каждая картинка оставляет в тексте строку «[картинка N]»
    на своём месте (после абзаца или таблицы), чтобы вопрос можно было связать с картинкой."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(io.BytesIO(data))
    lines: list[str] = []
    images: list[bytes] = []

    def add_images(element) -> None:
        for blip in element.iter(BLIP_TAG):
            rid = blip.get(R_EMBED)
            if not rid or rid not in d.part.related_parts:
                continue
            images.append(d.part.related_parts[rid].blob)
            lines.append(f"[картинка {len(images)}]")

    for child in d.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            text = Paragraph(child, d).text
            if text.strip():
                lines.append(text)
            add_images(child)
        elif tag == "tbl":
            for row in Table(child, d).rows:
                lines.append(" | ".join(c.text for c in row.cells))
            add_images(child)
    return "\n".join(lines), images


async def extract_with_images(filename: str, data: bytes, progress: Progress = None) -> tuple[str, list[bytes]]:
    """Текст файла и картинки из него. PDF и DOCX отдают картинки с метками «[картинка N]» на их месте;
    остальные форматы — только текст."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise IngestError("Этот формат не поддерживается. Отправьте PDF, DOCX, PPTX, TXT или фото.")
    if ext == ".pdf":
        text, images = await _pdf_with_images(data, progress)
        return _normalize(text), images
    if ext in IMAGE_TYPES:
        return _normalize(await images_text([(data, IMAGE_TYPES[ext])], progress)), []
    if ext == ".docx":
        try:
            text, images = docx_with_images(data)
        except Exception:
            raise IngestError("Не удалось прочитать файл. Возможно, он повреждён или защищён паролем.")
        return _normalize(text), images
    try:
        if ext == ".pptx":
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
            text = decode_text(data)
    except Exception:
        raise IngestError("Не удалось прочитать файл. Возможно, он повреждён или защищён паролем.")
    return _normalize(text), []


async def extract_text(filename: str, data: bytes, progress: Progress = None) -> str:
    text, _ = await extract_with_images(filename, data, progress)
    return text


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
