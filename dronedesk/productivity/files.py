"""Local files: search, open, create, rename, copy, move, delete (to the Recycle Bin), always inside approved folders.

Approved folders are the user's own: Desktop, Documents, Downloads, Pictures, Music, Videos, the folders of registered
projects, and any folder added in the settings (`productivity.folders`). Every path is resolved (symbolic links and
"..") and must stay inside one of them. Windows and Program Files are refused even when an approved folder lies inside
them. Nothing is ever deleted for good: "удали" moves to the Recycle Bin (SHFileOperation with FOF_ALLOWUNDO), and only
after the user says yes.

Search walks the approved folders with a depth and count limit, skips hidden and system folders and the usual heavy
ones (node_modules, .git, .venv), and remembers the listing for a short while: a second question costs nothing.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

log = logging.getLogger("dronedesk.files")

DOCUMENT_TYPES = {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf", ".txt", ".csv", ".rtf", ".odt", ".md"}
KIND_WORDS = {  # what a spoken word means as file types
    "pdf": {".pdf"}, "пдф": {".pdf"},
    "word": {".docx", ".doc", ".rtf", ".odt"}, "ворд": {".docx", ".doc", ".rtf", ".odt"}, "документ": DOCUMENT_TYPES,
    "excel": {".xlsx", ".xls", ".csv"}, "эксель": {".xlsx", ".xls", ".csv"}, "таблиц": {".xlsx", ".xls", ".csv"},
    "презентаци": {".pptx", ".ppt"}, "powerpoint": {".pptx", ".ppt"},
    "текст": {".txt", ".md"}, "картин": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"},
    "фото": {".png", ".jpg", ".jpeg", ".heic", ".webp"}, "видео": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "музык": {".mp3", ".flac", ".wav", ".ogg", ".m4a"}, "архив": {".zip", ".rar", ".7z"},
}
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".cache", "appdata", "$recycle.bin", ".idea",
             ".vs", "site-packages", ".next", "dist", "build", "out"}
MAX_DEPTH = 6
MAX_FILES = 40000
CACHE_S = 45.0
FORBIDDEN_PARTS = ("windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information")


def _select_in_explorer(path: str) -> None:
    import subprocess

    subprocess.Popen(["explorer.exe", f"/select,{path}"])  # noqa: S603,S607 - Windows' own Explorer, a checked path


@dataclass
class Found:
    path: Path
    modified: float
    size: int

    @property
    def label(self) -> str:
        return self.path.name


class PathRefused(ValueError):
    """The path is outside the approved folders or points into the system."""


class RunsCode(PathRefused):
    """Opening this file would run it: a program, a script, a shortcut, an installer."""


# "Открой файл" hands the path to the Windows association, as a double click would. For these types that means running
# whatever the file is, and a file in Загрузки is not something a heard phrase (or the language model) should start.
# Installed programs are opened by their own command ("открой телеграм"), which goes through the catalogue, not here.
RUNS_CODE = frozenset({
    ".exe", ".com", ".scr", ".pif", ".cpl", ".msi", ".msp", ".msix", ".appx", ".bat", ".cmd", ".ps1", ".psm1", ".vbs",
    ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".reg", ".inf", ".scf", ".lnk", ".url", ".jar", ".py", ".pyw", ".msc",
    ".application", ".appref-ms", ".gadget", ".chm",
})


def known_folder(name: str) -> Path:
    """Desktop, Documents, Downloads... where Windows really keeps them (they can be moved to OneDrive or another disk)."""
    ids = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
           "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
           "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}", "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}"}
    fallback = Path.home() / name.capitalize()
    if os.name != "nt" or name not in ids:
        return fallback
    try:
        import uuid

        guid = uuid.UUID(ids[name])

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort),
                        ("Data4", ctypes.c_ubyte * 8)]

        g = GUID(guid.fields[0], guid.fields[1], guid.fields[2], (ctypes.c_ubyte * 8)(*guid.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
            return fallback
        path = Path(out.value or "")
        ctypes.windll.ole32.CoTaskMemFree(out)
        return path if str(path) else fallback
    except Exception:  # noqa: BLE001
        return fallback


FOLDER_WORDS = {"загрузк": "downloads", "скачан": "downloads", "download": "downloads", "рабоч": "desktop",
                "desktop": "desktop", "документ": "documents", "documents": "documents", "картин": "pictures",
                "изображен": "pictures", "фото": "pictures", "музык": "music", "видео": "videos"}


def folder_of(words: str) -> str | None:
    """"в загрузках" -> "downloads", "на рабочем столе" -> "desktop"."""
    for stem, key in FOLDER_WORDS.items():
        if re.search(rf"\b(?:в|во|на|из|с)\s+(?:\w+\s+)?{stem}", words):
            return key
    return None


def types_of(words: str) -> set[str] | None:
    found: set[str] = set()
    for stem, kinds in KIND_WORDS.items():
        if re.search(rf"\b{re.escape(stem)}", words) and stem != "документ":
            found |= kinds
    if not found and re.search(r"\bдокумент", words):
        return set(DOCUMENT_TYPES)
    return found or None


class FileManager:
    def __init__(self, extra: Iterable[str] = (), projects: Callable[[], list[str]] | None = None,
                 opener: Callable[[str], None] | None = None, recycler: Callable[[Path], bool] | None = None,
                 roots: dict[str, Path] | None = None, clock: Callable[[], float] = time.time,
                 revealer: Callable[[str], None] | None = None) -> None:
        self._roots = roots  # tests give their own; otherwise the Windows known folders
        self.extra = [Path(p) for p in extra]
        self.projects = projects or (lambda: [])
        self.opener = opener or _startfile
        self.revealer = revealer or _select_in_explorer  # "покажи в папке": Explorer opens with the file selected
        self.recycler = recycler or _to_recycle_bin
        self.clock = clock
        self._cache: dict[str, tuple[float, list[Found]]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ where

    def roots(self) -> dict[str, Path]:
        if self._roots is not None:
            base = dict(self._roots)
        else:
            base = {k: known_folder(k) for k in ("desktop", "documents", "downloads", "pictures", "music", "videos")}
        for i, path in enumerate(self.extra + [Path(p) for p in self.projects() if p]):
            base[f"extra{i}"] = path
        return {k: v for k, v in base.items() if v and v.is_dir()}

    def check(self, path: str | Path, must_exist: bool = True) -> Path:
        """The resolved path, if it is inside an approved folder and outside the system; else PathRefused."""
        raw = str(path)
        if not raw or "\x00" in raw or raw.startswith("\\\\"):
            raise PathRefused("network or empty path")
        resolved = Path(raw).expanduser()
        try:
            resolved = resolved.resolve(strict=must_exist)
        except (OSError, RuntimeError) as error:
            raise PathRefused(f"cannot resolve: {type(error).__name__}") from None
        lowered = [p.lower() for p in resolved.parts]
        if len(lowered) > 1 and lowered[1] in FORBIDDEN_PARTS:
            raise PathRefused("system folder")
        for root in self.roots().values():
            try:
                resolved.relative_to(root.resolve())
                return resolved
            except ValueError:
                continue
        raise PathRefused("outside the approved folders")

    def allowed(self, path: str | Path) -> bool:
        try:
            self.check(path, must_exist=False)
            return True
        except PathRefused:
            return False

    # ------------------------------------------------------------------ search

    def _listing(self, key: str, root: Path) -> list[Found]:
        with self._lock:
            hit = self._cache.get(key)
            if hit and self.clock() - hit[0] < CACHE_S:
                return hit[1]
        found: list[Found] = []
        stack = [(root, 0)]
        while stack and len(found) < MAX_FILES:
            folder, depth = stack.pop()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        name = entry.name
                        if name.startswith((".", "~$")) or name.lower() in SKIP_DIRS:
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if depth < MAX_DEPTH:
                                    stack.append((Path(entry.path), depth + 1))
                            elif entry.is_file(follow_symlinks=False):
                                info = entry.stat(follow_symlinks=False)
                                found.append(Found(Path(entry.path), info.st_mtime, info.st_size))
                        except OSError:
                            continue
            except OSError:
                continue
        with self._lock:
            self._cache[key] = (self.clock(), found)
        return found

    def search(self, words: str = "", types: set[str] | None = None, where: str | None = None, limit: int = 10,
               folders: bool = False, after: float | None = None, before: float | None = None) -> list[Found]:
        """Newest first. `words`: every word's stem must be in the file name (or path, for project folders);
        `where`: a root key ("downloads"); `folders`: look for folders instead of files; `after` / `before`: changed
        within that time (timestamps; "на прошлой неделе")."""
        roots = self.roots()
        chosen = {where: roots[where]} if where and where in roots else roots
        stems = [w[:max(3, len(w) - 2)] for w in _words(words)]
        hits: list[Found] = []
        seen: set[str] = set()
        for key, root in chosen.items():
            if folders:
                hits += self._folders(root, stems)
                continue
            for item in self._listing(key, root):
                if types and item.path.suffix.lower() not in types:
                    continue
                if (after is not None and item.modified < after) or (before is not None and item.modified >= before):
                    continue
                name = _norm(item.path.stem)
                if stems and not all(s in name for s in stems):
                    continue
                marker = str(item.path).lower()
                if marker not in seen:
                    seen.add(marker)
                    hits.append(item)
        hits.sort(key=lambda f: f.modified, reverse=True)
        return hits[:limit]

    def _folders(self, root: Path, stems: list[str]) -> list[Found]:
        found = []
        stack = [(root, 0)]
        while stack and len(found) < 50:
            folder, depth = stack.pop()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if not entry.is_dir(follow_symlinks=False) or entry.name.startswith(".") or entry.name.lower() in SKIP_DIRS:
                            continue
                        name = _norm(entry.name)
                        if stems and all(s in name for s in stems):
                            found.append(Found(Path(entry.path), entry.stat().st_mtime, 0))
                        if depth < 3:
                            stack.append((Path(entry.path), depth + 1))
            except OSError:
                continue
        return found

    def search_content(self, phrase: str, types: set[str] | None = None, where: str | None = None, limit: int = 5,
                       reader: Callable[[Path], str] | None = None, budget: int = 60) -> list[tuple[Found, str]]:
        """Documents whose text contains every word of `phrase`: the newest `budget` candidates are read."""
        from .documents import extract_text

        read = reader or (lambda p: extract_text(p, max_chars=200_000))
        stems = [w[:max(3, len(w) - 2)] for w in _words(phrase)]
        if not stems:
            return []
        candidates = self.search("", types or (DOCUMENT_TYPES - {".doc", ".xls", ".ppt", ".rtf", ".odt"}), where,
                                 limit=budget)
        hits = []
        for item in candidates:
            try:
                text = read(item.path)
            except Exception:  # noqa: BLE001 - one unreadable file does not stop the search
                continue
            lowered = _norm(text)
            if all(s in lowered for s in stems):
                at = lowered.find(stems[0])
                hits.append((item, " ".join(text[max(0, at - 60):at + 140].split())))
                if len(hits) >= limit:
                    break
        return hits

    def forget_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    # ------------------------------------------------------------------ actions

    def open(self, path: str | Path) -> Path:
        target = self.check(path)
        if target.suffix.lower() in RUNS_CODE and not target.is_dir():
            raise RunsCode(target.suffix.lower())
        self.opener(str(target))
        return target

    def reveal(self, path: str | Path) -> Path:
        """Explorer, in the file's folder, with the file selected. Reads nothing, changes nothing."""
        target = self.check(path)
        self.revealer(str(target))
        return target

    def create_folder(self, parent: str | Path, name: str) -> Path:
        clean = _safe_name(name)
        target = self.check(Path(self.check(parent)) / clean, must_exist=False)
        target.mkdir(parents=False, exist_ok=False)
        self.forget_cache()
        return target

    def rename(self, path: str | Path, new_name: str) -> Path:
        source = self.check(path)
        target = self.check(source.with_name(_safe_name(new_name, keep_suffix=source.suffix)), must_exist=False)
        if target.exists():
            raise FileExistsError(target.name)
        source.rename(target)
        self.forget_cache()
        return target

    def copy(self, path: str | Path, folder: str | Path) -> Path:
        source = self.check(path)
        target = self.check(Path(self.check(folder)) / source.name, must_exist=False)
        target = _free_name(target)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
        self.forget_cache()
        return target

    def move(self, path: str | Path, folder: str | Path) -> Path:
        source = self.check(path)
        target = self.check(Path(self.check(folder)) / source.name, must_exist=False)
        if target.exists():
            raise FileExistsError(target.name)
        shutil.move(str(source), str(target))
        self.forget_cache()
        return target

    def delete(self, path: str | Path) -> Path:
        """To the Recycle Bin, never for good. A root folder itself is never deleted."""
        target = self.check(path)
        if any(target == r.resolve() for r in self.roots().values()):
            raise PathRefused("an approved folder itself")
        if not self.recycler(target):
            raise OSError("the Recycle Bin refused it")
        self.forget_cache()
        return target


# ---------------------------------------------------------------------- helpers

_STOP = {"мой", "моя", "мое", "моё", "мои", "последний", "последнюю", "последняя", "последнее", "новый", "файл", "файлы",
         "документ", "документы", "по", "про", "о", "об", "в", "на", "с", "и", "для", "связанные", "связанный", "с",
         "найди", "открой", "папку", "папка", "таблицу", "таблица", "the", "a"}


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-.]+", " ", text.lower().replace("ё", "е")).strip()


def _words(text: str) -> list[str]:
    return [w for w in _norm(text).split() if w not in _STOP and len(w) > 1]


_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _safe_name(name: str, keep_suffix: str = "") -> str:
    clean = _BAD.sub("", name).strip().strip(".")
    if not clean or clean.lower() in _RESERVED or clean in (".", ".."):
        raise PathRefused("bad file name")
    if keep_suffix and not Path(clean).suffix:
        clean += keep_suffix
    return clean[:150]


def _free_name(path: Path) -> Path:
    if not path.exists():
        return path
    for n in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(path.name)


def _startfile(path: str) -> None:
    os.startfile(path)  # noqa: S606 - the Windows file association opens it, as a double click would


def _to_recycle_bin(path: Path) -> bool:
    if os.name != "nt":
        return False

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p),
                    ("pTo", ctypes.c_wchar_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]

    FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(path) + "\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, 0, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.fAnyOperationsAborted
