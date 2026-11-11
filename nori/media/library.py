"""The user's local music and video: folders they chose, read as they are. Nothing is downloaded or renamed.

A folder that holds media files is an album (``Media/AJ DiSpirito/Volume 1`` -> album "Volume 1" by "AJ DiSpirito").
Titles start from the file name; the real tags and the cover come from the file when it is played (QtMultimedia)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

AUDIO = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma"}
VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi"}
COVERS = ("cover", "folder", "front", "album", "albumart")
IMAGES = (".jpg", ".jpeg", ".png", ".webp")


@dataclass
class Track:
    path: str
    title: str
    album: str = ""
    artist: str = ""
    number: int = 0
    video: bool = False

    @property
    def key(self) -> str:
        return os.path.normcase(self.path)


@dataclass
class Album:
    name: str
    folder: str
    artist: str = ""
    tracks: list[Track] = field(default_factory=list)
    cover: str = ""  # an image file in the folder, "" = take it from the first track's tags

    @property
    def label(self) -> str:
        return f"{self.artist} — {self.name}" if self.artist else self.name


_LEAD_NUMBER = re.compile(r"^\s*(\d{1,3})\s*[-._)\]]?\s+")


def title_from_name(stem: str) -> tuple[int, str]:
    """"01 - Disassembly Required" -> (1, "Disassembly Required"); underscores become spaces."""
    number = 0
    m = _LEAD_NUMBER.match(stem)
    if m:
        number = int(m.group(1))
        stem = stem[m.end():]
    title = re.sub(r"\s+", " ", stem.replace("_", " ")).strip()
    return number, title or stem


def _natural(text: str) -> list:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def scan(folders: list[str], include_video: bool = True, limit: int = 20000) -> list[Album]:
    """Every folder under the given roots that holds media becomes an album, sorted naturally (Volume 2 before 10)."""
    albums: list[Album] = []
    seen: set[str] = set()
    count = 0
    for root in folders:
        root_path = Path(os.path.expandvars(os.path.expanduser(root)))
        if not root_path.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root_path):
            dirnames.sort(key=_natural)
            key = os.path.normcase(dirpath)
            if key in seen:
                continue
            seen.add(key)
            folder = Path(dirpath)
            artist = folder.parent.name if folder != root_path and folder.parent != root_path.parent else ""
            album = Album(folder.name, str(folder), artist)
            for name in sorted(filenames, key=_natural):
                ext = os.path.splitext(name)[1].lower()
                stem = os.path.splitext(name)[0]
                if ext in AUDIO or (include_video and ext in VIDEO):
                    number, title = title_from_name(stem)
                    album.tracks.append(Track(str(folder / name), title, album.name, artist, number, ext in VIDEO))
                    count += 1
                elif ext in IMAGES and stem.lower() in COVERS and not album.cover:
                    album.cover = str(folder / name)
            if album.tracks:
                if any(t.number for t in album.tracks):
                    album.tracks.sort(key=lambda t: (t.number or 999, _natural(t.title)))
                albums.append(album)
            if count >= limit:
                return albums
    return albums


ORDINALS = {
    "первый": 1, "первая": 1, "первое": 1, "первую": 1, "один": 1, "одну": 1, "first": 1, "one": 1,
    "второй": 2, "вторая": 2, "второе": 2, "вторую": 2, "два": 2, "две": 2, "second": 2, "two": 2,
    "третий": 3, "третья": 3, "третье": 3, "третью": 3, "три": 3, "third": 3, "three": 3,
    "четвертый": 4, "четвёртый": 4, "четвертую": 4, "четыре": 4, "fourth": 4, "four": 4,
    "пятый": 5, "пятую": 5, "пять": 5, "fifth": 5, "five": 5,
    "шестой": 6, "шесть": 6, "седьмой": 7, "семь": 7, "восьмой": 8, "восемь": 8,
}
_VOLUME_WORD = r"(?:волюм\w*|вольюм\w*|волум\w*|volume|vol|том\w*|часть|част\w*|альбом\w*|диск\w*)"


def artists(albums: list[Album], roots: list[str] | None = None, limit: int = 300) -> list[str]:
    """The artists of the library, each once, in the order found: the names the recogniser should be ready to hear
    (entities.EntityStore.set_library). Taken from the folder names as they are; nothing is guessed or translated.
    The scan calls an album right under a chosen folder "by" that folder ("Music"): the roots' own names are left out."""
    skip = {Path(os.path.expandvars(os.path.expanduser(r))).name.lower() for r in roots or []}
    seen: dict[str, str] = {}
    for album in albums:
        for name in (album.artist, *(t.artist for t in album.tracks)):
            name = " ".join((name or "").split())
            if 2 <= len(name) <= 60 and name.lower() not in seen and name.lower() not in skip and re.search(r"[^\W\d_]", name):
                seen[name.lower()] = name
                if len(seen) >= limit:
                    return list(seen.values())
    return list(seen.values())


def volume_number(text: str) -> int | None:
    """The number in "первый волюм" / "волюм 2" / "volume three" / "второй том", or None."""
    t = text.lower().replace("ё", "е")
    m = re.search(rf"(?P<n>\w+)\s+{_VOLUME_WORD}|{_VOLUME_WORD}\s*(?:номер\s+)?(?P<m>\w+)", t)
    if not m:
        return None
    word = m.group("n") or m.group("m")
    if word.isdigit():
        return int(word)
    return ORDINALS.get(word)


def _album_volume(album: Album) -> int | None:
    m = re.search(r"(?:volume|vol\.?|том|часть|disc|cd)\s*(\d+)", album.name.lower()) or re.fullmatch(r"\D*?(\d+)", album.name)
    return int(m.group(1)) if m else None


def find_album(albums: list[Album], spoken: str) -> Album | None:
    """The album the user means: by volume number first, then by the words of its name or artist."""
    n = volume_number(spoken)
    if n is not None:
        matches = [a for a in albums if _album_volume(a) == n]
        if matches:
            words = _words(spoken)
            return max(matches, key=lambda a: len(words & _words(a.label)))
    words = _words(spoken) - {"альбом", "волюм", "volume", "музыку", "музыка", "включи", "поставь"}
    if not words:
        return None
    best, score = None, 0
    for album in albums:
        s = len(words & _words(album.label))
        if s > score:
            best, score = album, s
    return best


def find_track(albums: list[Album], spoken: str) -> tuple[Album, int] | None:
    """The song the user means among their own files: every word they said is in its title (or its artist), and of
    those the title with the fewest other words. None when nothing has all the words: a guess would play the wrong song."""
    words = _words(spoken) - {"песню", "песня", "трек", "музыку", "включи", "поставь", "мою", "свою"}
    if not words:
        return None
    best: tuple[Album, int] | None = None
    spare = 10**6
    for album in albums:
        for index, track in enumerate(album.tracks):
            title = _words(track.title)
            if words <= title | _words(track.artist) and words & title and len(title - words) < spare:
                best, spare = (album, index), len(title - words)
    return best


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower().replace("ё", "е")) if len(w) > 1 or w.isdigit()}


def default_folders() -> list[str]:
    """Where to look when the user chose nothing: their Music and Videos folders, and <data>/Media."""
    from ..config import data_dir

    home = Path.home()
    return [str(home / "Music"), str(home / "Videos"), str(data_dir() / "Media")]
