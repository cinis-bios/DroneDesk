"""Word and Excel files, without a library and without starting Office: a .docx and an .xlsx are zip files of XML.

She creates them in Documents\\DroneDesk, adds a paragraph or a row, reads them out, opens them in whatever program the
user has for them. A file open in Word or Excel is locked by it: she says so and does not touch it.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

from .base import Param, Registry, Result, Tool

log = logging.getLogger("dronedesk.office")

_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _known(key: str, fallback: str) -> Path:
    """Where Windows really keeps it (OneDrive moves Documents and the desktop)."""
    from ..catalog import _known_folder

    found = _known_folder(key)
    return Path(found) if found else Path.home() / fallback


def documents_folder() -> Path:
    return _known("documents", "Documents") / "DroneDesk"


def _paragraph(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def _docx_parts(text: str) -> dict[str, str]:
    body = "".join(_paragraph(line) for line in text.split("\n")) if text else "<w:p/>"
    return {
        "[Content_Types].xml": _HEAD + f'<Types xmlns="{_PKG}/content-types">'
                                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                                       '<Default Extension="xml" ContentType="application/xml"/>'
                                       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                                       'officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": _HEAD + f'<Relationships xmlns="{_PKG}/relationships"><Relationship Id="rId1" '
                               f'Type="{_R_NS}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": _HEAD + f'<w:document xmlns:w="{_W_NS}"><w:body>{body}</w:body></w:document>',
    }


def _cell(ref: str, value: str) -> str:
    try:
        number = float(value.replace(",", "."))
        if value.strip():
            return f'<c r="{ref}"><v>{number:g}</v></c>'
    except ValueError:
        pass
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'


def _column(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _row(number: int, cells: list[str]) -> str:
    return f'<row r="{number}">' + "".join(_cell(f"{_column(i)}{number}", c) for i, c in enumerate(cells)) + "</row>"


def _xlsx_parts(rows: list[list[str]]) -> dict[str, str]:
    data = "".join(_row(i + 1, cells) for i, cells in enumerate(rows))
    return {
        "[Content_Types].xml": _HEAD + f'<Types xmlns="{_PKG}/content-types">'
                                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                                       '<Default Extension="xml" ContentType="application/xml"/>'
                                       '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
                                       'officedocument.spreadsheetml.sheet.main+xml"/>'
                                       '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
                                       'officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": _HEAD + f'<Relationships xmlns="{_PKG}/relationships"><Relationship Id="rId1" '
                               f'Type="{_R_NS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": _HEAD + f'<workbook xmlns="{_S_NS}" xmlns:r="{_R_NS}"><sheets><sheet name="Лист1" sheetId="1" '
                                   'r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": _HEAD + f'<Relationships xmlns="{_PKG}/relationships"><Relationship Id="rId1" '
                                              f'Type="{_R_NS}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": _HEAD + f'<worksheet xmlns="{_S_NS}"><sheetData>{data}</sheetData></worksheet>',
    }


def _write_zip(path: Path, parts: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)


def _replace_part(path: Path, part: str, change: Callable[[str], str]) -> None:
    """Rewrite one part of the archive through a temporary file: a failure leaves the user's file as it was."""
    handle, tmp_name = tempfile.mkstemp(suffix=path.suffix, dir=path.parent)
    os.close(handle)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == part:
                    data = change(data.decode("utf-8")).encode("utf-8")
                target.writestr(item, data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _add_paragraph(xml: str, text: str) -> str:
    addition = "".join(_paragraph(line) for line in text.split("\n"))
    section = xml.rfind("<w:sectPr")  # the page settings stay the last thing in the body
    if section != -1:
        return xml[:section] + addition + xml[section:]
    return xml.replace("</w:body>", addition + "</w:body>", 1)


def _add_row(xml: str, cells: list[str]) -> str:
    numbers = [int(n) for n in re.findall(r'<row\b[^>]*?\br="(\d+)"', xml)]
    row = _row(max(numbers, default=0) + 1, cells)
    if "</sheetData>" in xml:
        return xml.replace("</sheetData>", row + "</sheetData>", 1)
    return re.sub(r"<sheetData\s*/>", f"<sheetData>{row}</sheetData>", xml, count=1)


def read_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    paragraphs = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
    lines = ["".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", p, flags=re.S)) for p in paragraphs]
    return "\n".join(_unescape(line) for line in lines if line)


def _unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def read_xlsx(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = archive.read("xl/sharedStrings.xml").decode("utf-8")
            for item in re.findall(r"<si\b.*?</si>", strings, flags=re.S):
                shared.append(_unescape("".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", item, flags=re.S))))
    rows = []
    for row in re.findall(r"<row\b.*?</row>", xml, flags=re.S):
        cells = []
        for attrs, content in re.findall(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", row, flags=re.S):
            value = re.search(r"<v>(.*?)</v>", content or "", flags=re.S)
            inline = re.search(r"<t(?:\s[^>]*)?>(.*?)</t>", content or "", flags=re.S)
            if 't="s"' in attrs and value and int(value.group(1)) < len(shared):
                cells.append(shared[int(value.group(1))])
            elif inline:
                cells.append(_unescape(inline.group(1)))
            elif value:
                cells.append(_unescape(value.group(1)))
        rows.append(cells)
    return rows


class Office:
    """Remembers the last file she worked with, so that "допиши в документ …" needs no name."""

    def __init__(self, folder: Path | None = None, opener: Callable[[str], None] | None = None,
                 search: list[Path] | None = None) -> None:
        self.folder = folder or documents_folder()
        self.opener = opener or os.startfile  # type: ignore[attr-defined]
        self.search = search if search is not None else [_known("documents", "Documents"), _known("desktop", "Desktop")]
        self.last: dict[str, Path] = {}

    def _path(self, name: str, suffix: str) -> Path | None:
        name = name.strip().strip(".")
        if _BAD_NAME.search(name) or len(name) > 100:
            return None
        if not name:
            name = f"{'Документ' if suffix == '.docx' else 'Таблица'} {dt.datetime.now():%Y-%m-%d %H-%M}"
        return self.folder / f"{name}{suffix}"

    def find(self, name: str, suffix: str) -> Path | None:
        """The last one when no name is said; else by the words of the name: DroneDesk's folder first."""
        if not name.strip():
            last = self.last.get(suffix)
            if last is not None and last.is_file():
                return last
            files = sorted(self.folder.glob(f"*{suffix}"), key=lambda p: p.stat().st_mtime) if self.folder.is_dir() else []
            return files[-1] if files else None
        words = [w[:max(3, len(w) - 2)] for w in name.lower().replace("ё", "е").split()]
        for folder in [self.folder, *self.search]:
            if not folder.is_dir():
                continue
            hits = [p for p in folder.glob(f"*{suffix}")
                    if not p.name.startswith("~$") and all(w in p.stem.lower().replace("ё", "е") for w in words)]
            if hits:
                return max(hits, key=lambda p: p.stat().st_mtime)
        return None

    def _open(self, path: Path) -> None:
        try:
            self.opener(str(path))
        except OSError as error:
            log.warning("could not open the file: %s", type(error).__name__)

    # ---------------------------------------------------------------- word

    def new_doc(self, name: str = "", text: str = "") -> Result:
        path = self._path(name, ".docx")
        if path is None:
            return Result.fail("Такое название файла нельзя использовать.")
        if path.exists():
            return Result.fail(f"Документ «{path.stem}» уже есть.")
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_zip(path, _docx_parts(text))
        self.last[".docx"] = path
        self._open(path)
        return Result.done(f"Создала документ «{path.stem}».", str(path))

    def add_to_doc(self, text: str, name: str = "") -> Result:
        path = self.find(name, ".docx")
        if path is None:
            return Result.fail(f"Не нашла документ «{name}»." if name else "Документов пока нет. Скажи: создай документ.")
        try:
            _replace_part(path, "word/document.xml", lambda xml: _add_paragraph(xml, text))
        except PermissionError:
            return Result.fail(f"Документ «{path.stem}» открыт в другой программе. Закрой его, и я допишу.")
        except (OSError, KeyError, zipfile.BadZipFile) as error:
            return Result.fail(f"Не получилось дописать в «{path.stem}».", type(error).__name__)
        self.last[".docx"] = path
        return Result.done(f"Дописала в «{path.stem}».")

    def read_doc(self, name: str = "") -> Result:
        path = self.find(name, ".docx")
        if path is None:
            return Result.fail(f"Не нашла документ «{name}»." if name else "Документов пока нет.")
        try:
            text = read_docx(path)
        except (OSError, KeyError, zipfile.BadZipFile) as error:
            return Result.fail(f"Не получилось прочитать «{path.stem}».", type(error).__name__)
        self.last[".docx"] = path
        if not text.strip():
            return Result.done(f"Документ «{path.stem}» пустой.")
        spoken = re.sub(r"\s+", " ", text)
        return Result.done(spoken[:400] + (" … Дальше длинно, остальное в файле." if len(spoken) > 400 else ""))

    # --------------------------------------------------------------- excel

    def new_sheet(self, name: str = "") -> Result:
        path = self._path(name, ".xlsx")
        if path is None:
            return Result.fail("Такое название файла нельзя использовать.")
        if path.exists():
            return Result.fail(f"Таблица «{path.stem}» уже есть.")
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_zip(path, _xlsx_parts([]))
        self.last[".xlsx"] = path
        self._open(path)
        return Result.done(f"Создала таблицу «{path.stem}».", str(path))

    def add_row(self, cells: list, name: str = "") -> Result:
        path = self.find(name, ".xlsx")
        if path is None:
            return Result.fail(f"Не нашла таблицу «{name}»." if name else "Таблиц пока нет. Скажи: создай таблицу.")
        values = [str(c) for c in cells]
        try:
            with zipfile.ZipFile(path) as archive:
                if "xl/worksheets/sheet1.xml" not in archive.namelist():
                    return Result.fail(f"Не поняла устройство таблицы «{path.stem}».")
            _replace_part(path, "xl/worksheets/sheet1.xml", lambda xml: _add_row(xml, values))
        except PermissionError:
            return Result.fail(f"Таблица «{path.stem}» открыта в другой программе. Закрой её, и я добавлю строку.")
        except (OSError, zipfile.BadZipFile) as error:
            return Result.fail(f"Не получилось добавить строку в «{path.stem}».", type(error).__name__)
        self.last[".xlsx"] = path
        return Result.done(f"Добавила строку в «{path.stem}».")

    def read_sheet(self, name: str = "") -> Result:
        path = self.find(name, ".xlsx")
        if path is None:
            return Result.fail(f"Не нашла таблицу «{name}»." if name else "Таблиц пока нет.")
        try:
            rows = read_xlsx(path)
        except (OSError, KeyError, zipfile.BadZipFile) as error:
            return Result.fail(f"Не получилось прочитать «{path.stem}».", type(error).__name__)
        self.last[".xlsx"] = path
        filled = [r for r in rows if any(c.strip() for c in r)]
        if not filled:
            return Result.done(f"Таблица «{path.stem}» пустая.")
        lines = "; ".join(", ".join(r) for r in filled[-3:])
        return Result.done(f"Строк: {len(filled)}. Последние: {lines}."[:400])

    def open_file(self, name: str) -> Result:
        for suffix in (".docx", ".xlsx"):
            path = self.find(name, suffix)
            if path is not None:
                self.last[suffix] = path
                self._open(path)
                return Result.done(f"Открываю «{path.stem}».")
        return Result.fail(f"Не нашла файл «{name}».")


def register(registry: Registry, office: Office | None = None) -> None:
    office = office or Office()
    name = Param(str, required=False)
    registry.register(Tool("office.new_doc", "Создать документ Word", office.new_doc, {"name": name, "text": Param(str, required=False)}))
    registry.register(Tool("office.add_to_doc", "Дописать текст в документ Word", office.add_to_doc, {"text": Param(str), "name": name}))
    registry.register(Tool("office.read_doc", "Прочитать документ Word", office.read_doc, {"name": name}))
    registry.register(Tool("office.new_sheet", "Создать таблицу Excel", office.new_sheet, {"name": name}))
    registry.register(Tool("office.add_row", "Добавить строку в таблицу Excel", office.add_row, {"cells": Param(list), "name": name}))
    registry.register(Tool("office.read_sheet", "Прочитать последние строки таблицы Excel", office.read_sheet, {"name": name}))
    registry.register(Tool("office.open_file", "Открыть документ или таблицу по названию", office.open_file, {"name": Param(str)}))


