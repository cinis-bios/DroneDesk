"""Reading and writing Office documents, PDFs and text files.

Uses python-docx, openpyxl, python-pptx and pypdf. Rules that hold for every change:
- A change to an existing file goes into a copy ("… (изменено).docx") unless the caller passes `in_place=True`, which
  the tools allow only after the user confirmed it. The source of a summary or an extract is never written to.
- What the library cannot keep (Word: content controls, tracked changes; Excel: charts made in Excel, pivot tables,
  macros; PowerPoint: anything beyond text and pictures) makes the operation refuse, not damage the file.
- A PDF without a text layer (a scan) says so; there is no OCR here.

Converting to PDF uses Word or PowerPoint through COM when they are installed; otherwise it says it cannot.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("dronedesk.documents")

TEXT_TYPES = {".txt", ".md", ".csv", ".log", ".json"}
MAX_READ = 2_000_000  # characters read from one document at most


class Unsupported(ValueError):
    """The file cannot be handled safely; the message is said to the user."""


@dataclass
class Edited:
    path: Path
    changes: int


def copy_name(path: Path, tag: str = "изменено") -> Path:
    candidate = path.with_name(f"{path.stem} ({tag}){path.suffix}")
    n = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({tag} {n}){path.suffix}")
        n += 1
    return candidate


def _target(path: Path, in_place: bool) -> Path:
    if in_place:
        return path
    target = copy_name(path)
    shutil.copy2(path, target)
    return target


# ======================================================================== reading

def extract_text(path: Path, max_chars: int = MAX_READ) -> str:
    """The readable text of a supported file. Raises Unsupported with a sentence for the user."""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        text = _docx_text(path)
    elif suffix == ".xlsx":
        text = "\n".join("\t".join(row) for _sheet, rows in read_workbook(path, max_rows=2000).items() for row in rows)
    elif suffix == ".pptx":
        text = "\n\n".join("\n".join(lines) for lines in read_slides(path))
    elif suffix == ".pdf":
        text = pdf_text(path, max_chars=max_chars)
    elif suffix in TEXT_TYPES:
        text = _read_plain(path, max_chars)
    else:
        raise Unsupported(f"Файлы {suffix or 'без расширения'} я читать не умею.")
    return text[:max_chars]


def _read_plain(path: Path, max_chars: int) -> str:
    raw = path.read_bytes()[: max_chars * 4]
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _docx_text(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(p for p in parts if p is not None)


def docx_outline(path: Path) -> list[tuple[int, str]]:
    """(level, text) of the headings."""
    import docx

    out = []
    for p in docx.Document(str(path)).paragraphs:
        style = (p.style.name or "") if p.style is not None else ""
        m = re.match(r"(?:Heading|Заголовок)\s*(\d)", style)
        if m and p.text.strip():
            out.append((int(m.group(1)), p.text.strip()))
    return out


def read_workbook(path: Path, max_rows: int = 200, sheet: str | None = None) -> dict[str, list[list[str]]]:
    """Values as shown (the cached results of formulas), sheet by sheet."""
    import openpyxl

    book = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        out: dict[str, list[list[str]]] = {}
        for ws in book.worksheets:
            if sheet and ws.title != sheet:
                continue
            rows = []
            for row in ws.iter_rows(values_only=True):
                if len(rows) >= max_rows:
                    break
                cells = ["" if v is None else str(v) for v in row]
                while cells and cells[-1] == "":
                    cells.pop()
                if cells:
                    rows.append(cells)
            out[ws.title] = rows
        return out
    finally:
        book.close()


def read_slides(path: Path) -> list[list[str]]:
    from pptx import Presentation

    slides = []
    for slide in Presentation(str(path)).slides:
        lines = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                lines += [p.text for p in shape.text_frame.paragraphs if p.text.strip()]
        slides.append(lines)
    return slides


def pdf_text(path: Path, pages: list[int] | None = None, max_chars: int = MAX_READ) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:  # noqa: BLE001
            raise Unsupported("Этот PDF защищён паролем.") from None
    chosen = pages or list(range(1, len(reader.pages) + 1))
    parts, total = [], 0
    for number in chosen:
        if not 1 <= number <= len(reader.pages):
            continue
        text = reader.pages[number - 1].extract_text() or ""
        parts.append(text)
        total += len(text)
        if total >= max_chars:
            break
    joined = "\n".join(parts).strip()
    if not joined and len(reader.pages):
        raise Unsupported("В этом PDF нет текстового слоя: похоже, это скан. Распознавания текста у меня нет.")
    return joined


def search_text(path: Path, phrase: str, context: int = 80, limit: int = 10) -> list[str]:
    text = extract_text(path)
    lowered, wanted = text.lower().replace("ё", "е"), phrase.lower().replace("ё", "е").strip()
    if not wanted:
        return []
    found, start = [], 0
    while len(found) < limit:
        at = lowered.find(wanted, start)
        if at < 0:
            break
        found.append(" ".join(text[max(0, at - context):at + len(wanted) + context].split()))
        start = at + len(wanted)
    return found


# ======================================================================== Word

def new_docx(path: Path, title: str = "", sections: list[tuple[str, list[str]]] | None = None,
             table: list[list[str]] | None = None) -> Path:
    """A new document: a title (Heading 1), sections (Heading 2 + paragraphs; a line starting with "- " is a bullet),
    an optional table. Refuses to overwrite."""
    import docx

    if path.exists():
        raise FileExistsError(path.name)
    document = docx.Document()
    if title:
        document.add_heading(title, level=1)
    for heading, lines in sections or []:
        if heading:
            document.add_heading(heading, level=2)
        for line in lines:
            if line.startswith("- "):
                document.add_paragraph(line[2:], style="List Bullet")
            else:
                document.add_paragraph(line)
    if table:
        width = max(len(r) for r in table)
        grid = document.add_table(rows=len(table), cols=width)
        grid.style = "Table Grid"
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                grid.cell(r, c).text = str(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
    return path


def _docx_guard(path: Path) -> None:
    """What python-docx would lose on saving: refuse rather than drop it."""
    with zipfile.ZipFile(path) as z:
        body = z.read("word/document.xml").decode("utf-8", "replace")
    if "<w:ins " in body or "<w:del " in body:
        raise Unsupported("В документе есть исправления в режиме рецензирования: менять его я не буду.")
    if "<w:sdt>" in body or "<w:sdt " in body:
        raise Unsupported("В документе есть поля форм (элементы управления содержимым): менять его безопасно не получится.")


def docx_append(path: Path, paragraphs: list[str], heading: str = "", in_place: bool = False) -> Edited:
    import docx

    _docx_guard(path)
    target = _target(path, in_place)
    document = docx.Document(str(target))
    if heading:
        document.add_heading(heading, level=2)
    for line in paragraphs:
        document.add_paragraph(line)
    document.save(str(target))
    return Edited(target, len(paragraphs) + bool(heading))


def docx_replace(path: Path, old: str, new: str, in_place: bool = False) -> Edited:
    """Replaces text inside runs, so that bold, italics and fonts stay. Text split across runs with different formatting
    is replaced in the first run of the match, and the run formatting of the first run is kept."""
    import docx

    if not old:
        raise Unsupported("Нечего заменять.")
    _docx_guard(path)
    document = docx.Document(str(path))
    count = 0
    for paragraph in _all_paragraphs(document):
        if old not in paragraph.text:
            continue
        for run in paragraph.runs:
            if old in run.text:
                count += run.text.count(old)
                run.text = run.text.replace(old, new)
        if old in paragraph.text and paragraph.runs:  # split across runs
            text = paragraph.text
            count += text.count(old)
            paragraph.runs[0].text = text.replace(old, new)
            for run in paragraph.runs[1:]:
                run.text = ""
    if not count:
        return Edited(path, 0)
    target = path if in_place else copy_name(path)
    document.save(str(target))
    return Edited(target, count)


def _all_paragraphs(document):
    yield from document.paragraphs
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def docx_table(path: Path, rows: list[list[str]], in_place: bool = False) -> Edited:
    import docx

    _docx_guard(path)
    target = _target(path, in_place)
    document = docx.Document(str(target))
    width = max(len(r) for r in rows)
    grid = document.add_table(rows=len(rows), cols=width)
    grid.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            grid.cell(r, c).text = str(value)
    document.save(str(target))
    return Edited(target, len(rows))


# ======================================================================== Excel

def _xlsx_guard(path: Path) -> None:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    if any(n.startswith("xl/pivotTables/") for n in names):
        raise Unsupported("В книге есть сводные таблицы: openpyxl их не сохраняет, поэтому менять её я не буду.")
    if any(n.startswith("xl/charts/") for n in names):
        raise Unsupported("В книге есть диаграммы Excel: при сохранении они бы пропали, поэтому менять её я не буду.")
    if path.suffix.lower() == ".xlsm" or "xl/vbaProject.bin" in names:
        raise Unsupported("Книга с макросами: менять её я не буду.")


def new_xlsx(path: Path, rows: list[list] | None = None, sheet: str = "Лист1") -> Path:
    import openpyxl

    if path.exists():
        raise FileExistsError(path.name)
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = sheet[:31]
    for row in rows or []:
        ws.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(str(path))
    return path


def _open_book(path: Path):
    import openpyxl

    _xlsx_guard(path)
    return openpyxl.load_workbook(str(path))  # formulas stay formulas (no data_only)


def _sheet(book, name: str | None):
    if not name:
        return book.active
    if name not in book.sheetnames:
        raise Unsupported(f"Листа «{name}» в книге нет.")
    return book[name]


_CELL = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")


def xlsx_set(path: Path, cells: dict[str, object], sheet: str | None = None, in_place: bool = False) -> Edited:
    """Sets single cells ("B3" -> 42, "C3" -> "=SUM(A1:A3)"). Only the named cells change."""
    for ref in cells:
        if not _CELL.match(ref):
            raise Unsupported(f"«{ref}» — не адрес ячейки.")
    book = _open_book(path)
    ws = _sheet(book, sheet)
    for ref, value in cells.items():
        ws[ref] = value
    target = path if in_place else copy_name(path)
    book.save(str(target))
    return Edited(target, len(cells))


def xlsx_append(path: Path, rows: list[list], sheet: str | None = None, in_place: bool = False) -> Edited:
    book = _open_book(path)
    ws = _sheet(book, sheet)
    for row in rows:
        ws.append(row)
    target = path if in_place else copy_name(path)
    book.save(str(target))
    return Edited(target, len(rows))


def xlsx_add_sheet(path: Path, name: str, in_place: bool = False) -> Edited:
    book = _open_book(path)
    if name in book.sheetnames:
        raise Unsupported(f"Лист «{name}» уже есть.")
    book.create_sheet(name[:31])
    target = path if in_place else copy_name(path)
    book.save(str(target))
    return Edited(target, 1)


def xlsx_find(path: Path, value: str) -> list[tuple[str, str, str]]:
    """(sheet, cell, shown value) of cells containing `value`."""
    import openpyxl

    wanted = value.lower()
    book = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        hits = []
        for ws in book.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value is not None and wanted in str(cell.value).lower():
                        hits.append((ws.title, cell.coordinate, str(cell.value)))
                        if len(hits) >= 50:
                            return hits
        return hits
    finally:
        book.close()


def xlsx_count(path: Path, column_header: str, value: str, sheet: str | None = None) -> tuple[int, int]:
    """How many rows have `value` in the column whose first-row header contains `column_header` (and of how many)."""
    rows = next(iter(read_workbook(path, max_rows=100_000, sheet=sheet).values()), [])
    if not rows:
        return 0, 0
    header = [h.lower() for h in rows[0]]
    column = next((i for i, h in enumerate(header) if column_header.lower() in h), None)
    if column is None:
        raise Unsupported(f"Столбца «{column_header}» в таблице нет.")
    body = rows[1:]
    wanted = value.lower()
    hits = sum(1 for r in body if column < len(r) and wanted in r[column].lower())
    return hits, len(body)


def xlsx_chart(path: Path, data_range: str, title: str = "", sheet: str | None = None, kind: str = "bar",
               in_place: bool = False) -> Edited:
    """A basic bar or line chart from a block like "A1:B10" (first column = categories, first row = series names)."""
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.utils.cell import range_boundaries

    book = _open_book(path)
    ws = _sheet(book, sheet)
    min_col, min_row, max_col, max_row = range_boundaries(data_range)
    if max_col <= min_col or max_row <= min_row:
        raise Unsupported("Для диаграммы нужен столбец подписей и хотя бы один столбец чисел.")
    chart = LineChart() if kind == "line" else BarChart()
    chart.title = title or None
    chart.add_data(Reference(ws, min_col=min_col + 1, min_row=min_row, max_col=max_col, max_row=max_row), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=min_col, min_row=min_row + 1, max_row=max_row))
    ws.add_chart(chart, f"{_column_letter(max_col + 2)}{min_row}")
    target = path if in_place else copy_name(path)
    book.save(str(target))
    return Edited(target, 1)


def _column_letter(index: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(index)


def xlsx_to_csv(path: Path, target: Path, sheet: str | None = None) -> Path:
    if target.exists():
        raise FileExistsError(target.name)
    rows = next(iter(read_workbook(path, max_rows=1_000_000, sheet=sheet).values()), [])
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=";").writerows(rows)
    target.write_text(buffer.getvalue(), encoding="utf-8-sig")  # Excel opens UTF-8 with a BOM correctly
    return target


# ======================================================================== PowerPoint

def new_pptx(path: Path, slides: list[tuple[str, list[str]]]) -> Path:
    """A plain deck: each slide a title and bullet lines."""
    from pptx import Presentation

    if path.exists():
        raise FileExistsError(path.name)
    deck = Presentation()
    for index, (title, lines) in enumerate(slides):
        layout = deck.slide_layouts[0 if index == 0 and not lines else 1]
        slide = deck.slides.add_slide(layout)
        slide.shapes.title.text = title
        if lines and len(slide.placeholders) > 1:
            body = slide.placeholders[1].text_frame
            body.text = lines[0]
            for line in lines[1:]:
                body.add_paragraph().text = line
    path.parent.mkdir(parents=True, exist_ok=True)
    deck.save(str(path))
    return path


def pptx_add_slide(path: Path, title: str, lines: list[str], image: Path | None = None, in_place: bool = False) -> Edited:
    from pptx import Presentation
    from pptx.util import Inches

    target = _target(path, in_place)
    deck = Presentation(str(target))
    layout = deck.slide_layouts[1] if len(deck.slide_layouts) > 1 else deck.slide_layouts[0]
    slide = deck.slides.add_slide(layout)
    if slide.shapes.title is not None:
        slide.shapes.title.text = title
    if lines and len(slide.placeholders) > 1:
        body = slide.placeholders[1].text_frame
        body.text = lines[0]
        for line in lines[1:]:
            body.add_paragraph().text = line
    if image is not None:
        slide.shapes.add_picture(str(image), Inches(5.5), Inches(2), width=Inches(4))
    deck.save(str(target))
    return Edited(target, 1)


def pptx_move_slide(path: Path, number: int, to: int, in_place: bool = False) -> Edited:
    from pptx import Presentation

    target = _target(path, in_place)
    deck = Presentation(str(target))
    order = deck.slides._sldIdLst  # noqa: SLF001 - python-pptx has no public reorder; this list is the order
    items = list(order)
    if not (1 <= number <= len(items) and 1 <= to <= len(items)):
        raise Unsupported(f"В презентации {len(items)} слайдов.")
    item = items[number - 1]
    order.remove(item)
    order.insert(to - 1, item)
    deck.save(str(target))
    return Edited(target, 1)


# ======================================================================== PDF

def pdf_merge(paths: list[Path], target: Path) -> Path:
    from pypdf import PdfWriter

    if target.exists():
        raise FileExistsError(target.name)
    writer = PdfWriter()
    for path in paths:
        writer.append(str(path))
    with open(target, "wb") as handle:
        writer.write(handle)
    return target


def pdf_pages(path: Path, pages: list[int], target: Path) -> Path:
    """A new PDF with only these pages (1-based), in this order. Used for split and extract."""
    from pypdf import PdfReader, PdfWriter

    if target.exists():
        raise FileExistsError(target.name)
    reader = PdfReader(str(path))
    writer = PdfWriter()
    for number in pages:
        if not 1 <= number <= len(reader.pages):
            raise Unsupported(f"В файле {len(reader.pages)} страниц.")
        writer.add_page(reader.pages[number - 1])
    with open(target, "wb") as handle:
        writer.write(handle)
    return target


def pdf_page_count(path: Path) -> int:
    from pypdf import PdfReader

    return len(PdfReader(str(path)).pages)


def to_pdf(path: Path, target: Path | None = None) -> Path:
    """DOCX or PPTX to PDF through the installed Word or PowerPoint (COM). Raises Unsupported without them."""
    target = target or path.with_suffix(".pdf")
    if target.exists():
        target = copy_name(target, "копия")
    suffix = path.suffix.lower()
    try:
        from ..media.sessions import com_ready  # noqa: PLC0415

        com_ready()
        import comtypes.client  # noqa: PLC0415 - Windows only, already a dependency (pycaw)
    except ImportError:
        raise Unsupported("Для PDF нужен установленный Microsoft Office.") from None
    try:
        if suffix in (".docx", ".doc", ".rtf"):
            word = comtypes.client.CreateObject("Word.Application")
            word.Visible = False
            try:
                doc = word.Documents.Open(str(path), ReadOnly=True)
                doc.SaveAs(str(target), FileFormat=17)  # wdFormatPDF
                doc.Close(False)
            finally:
                word.Quit()
        elif suffix in (".pptx", ".ppt"):
            app = comtypes.client.CreateObject("PowerPoint.Application")
            try:
                deck = app.Presentations.Open(str(path), ReadOnly=True, WithWindow=False)
                deck.SaveAs(str(target), 32)  # ppSaveAsPDF
                deck.Close()
            finally:
                app.Quit()
        else:
            raise Unsupported("В PDF я умею превращать документы Word и презентации.")
    except Unsupported:
        raise
    except Exception as error:  # noqa: BLE001 - no Office, or Office refused
        log.warning("PDF export failed: %s", type(error).__name__)
        raise Unsupported("Не получилось сделать PDF: нужен установленный Microsoft Word или PowerPoint.") from None
    return target
