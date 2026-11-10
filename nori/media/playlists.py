"""Named local playlists. Only references to library files are stored; media is never changed.

Writes replace a complete JSON document atomically. A corrupt/unknown document is kept intact and made read-only,
so the next click cannot silently erase the user's playlists. Playback resolves references against the current library.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from .library import Album

MAX_LISTS, MAX_TRACKS, MAX_BYTES = 100, 2000, 4_000_000


class PlaylistError(ValueError):
    """A stable error code, translated by the UI/tool boundary."""


def error_message(error: PlaylistError) -> str:
    return {
        "name": "Название плейлиста должно содержать от 1 до 80 символов.",
        "duplicate": "Плейлист с таким названием уже есть.",
        "limit": "Слишком много плейлистов или песен в плейлисте.",
        "path": "В плейлист можно добавить только файлы из медиатеки.",
        "missing": "Этот плейлист больше не существует.",
        "unreadable": "Не удалось прочитать плейлисты. Файл сохранён без изменений.",
        "save": "Не удалось сохранить плейлисты. Предыдущая версия сохранена.",
    }.get(str(error), "Не удалось изменить плейлист.")


def name_key(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", name.casefold().replace("ё", "е")).split())


def _name(name: str) -> str:
    if not isinstance(name, str):
        raise PlaylistError("name")
    name = " ".join(name.split())
    if not name_key(name) or len(name) > 80 or any(ord(c) < 32 for c in name):
        raise PlaylistError("name")
    return name


def _paths(paths) -> tuple[str, ...]:
    if not isinstance(paths, (list, tuple)) or len(paths) > MAX_TRACKS:
        raise PlaylistError("limit")
    result, seen = [], set()
    for path in paths:
        if not isinstance(path, str) or not path or len(path) > 32767 or "\x00" in path or not os.path.isabs(path):
            raise PlaylistError("path")
        key = os.path.normcase(os.path.normpath(path))
        if key not in seen:
            result.append(os.path.normpath(path))
            seen.add(key)
    return tuple(result)


@dataclass(frozen=True)
class Playlist:
    id: str
    name: str
    paths: tuple[str, ...]

    def resolve(self, albums: list[Album]) -> tuple[Album, int]:
        """Keep the saved order, skip missing/unapproved files, and report their count."""
        index = {t.key: t for a in albums for t in a.tracks}
        tracks = [index[os.path.normcase(p)] for p in self.paths
                  if os.path.normcase(p) in index and Path(p).is_file()]
        return Album(self.name, f"playlist:{self.id}", tracks=tracks), len(self.paths) - len(tracks)


class PlaylistStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.items: tuple[Playlist, ...] = ()
        self.load_error = False
        if not path.exists():
            return
        try:
            with path.open("rb") as source:
                raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise PlaylistError("limit")
            doc = json.loads(raw)
            if not isinstance(doc, dict) or type(doc.get("version")) is not int or doc["version"] != 1:
                raise PlaylistError("version")
            entries = doc.get("playlists")
            if not isinstance(entries, list) or len(entries) > MAX_LISTS:
                raise PlaylistError("limit")
            found, ids, names = [], set(), set()
            for entry in entries:
                ident, name, paths = entry["id"], _name(entry["name"]), _paths(entry["paths"])
                if not isinstance(ident, str) or len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
                    raise PlaylistError("id")
                if ident in ids or name_key(name) in names:
                    raise PlaylistError("duplicate")
                ids.add(ident)
                names.add(name_key(name))
                found.append(Playlist(ident, name, paths))
            self.items = tuple(found)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            self.load_error = True

    def find(self, name: str) -> Playlist | None:
        return next((p for p in self.items if name_key(p.name) == name_key(name)), None)

    def get(self, ident: str) -> Playlist | None:
        return next((p for p in self.items if p.id == ident), None)

    def _commit(self, items: tuple[Playlist, ...]) -> None:
        if self.load_error:
            raise PlaylistError("unreadable")
        if len(items) > MAX_LISTS:
            raise PlaylistError("limit")
        content = json.dumps({"version": 1, "playlists": [
            {"id": p.id, "name": p.name, "paths": p.paths} for p in items]}, ensure_ascii=False).encode("utf-8")
        if len(content) > MAX_BYTES:
            raise PlaylistError("limit")
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix="playlists-", suffix=".tmp", delete=False) as out:
                temporary = out.name
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, self.path)
        except OSError as error:
            raise PlaylistError("save") from error
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        self.items = items

    def create(self, name: str, paths=()) -> Playlist:
        with self._lock:
            name = _name(name)
            if self.find(name):
                raise PlaylistError("duplicate")
            item = Playlist(uuid.uuid4().hex, name, _paths(paths))
            self._commit((*self.items, item))
            return item

    def update(self, ident: str, *, name: str | None = None, paths=None) -> Playlist:
        with self._lock:
            item = self.get(ident)
            if item is None:
                raise PlaylistError("missing")
            updated = replace(item, name=_name(name) if name is not None else item.name,
                              paths=_paths(paths) if paths is not None else item.paths)
            other = self.find(updated.name)
            if other is not None and other.id != ident:
                raise PlaylistError("duplicate")
            self._commit(tuple(updated if p.id == ident else p for p in self.items))
            return updated

    def delete(self, ident: str) -> None:
        with self._lock:
            if self.get(ident) is None:
                raise PlaylistError("missing")
            self._commit(tuple(p for p in self.items if p.id != ident))
