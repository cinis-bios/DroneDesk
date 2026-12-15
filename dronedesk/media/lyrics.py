"""The words of a song: from a file beside it, from its own tags, from what was found before, or from LRCLIB.

LRCLIB (lrclib.net) is a free public collection of lyrics with the time of every line; it needs no account. It is asked
while the search is on in the settings, or when the user pressed "Find online", and it is told the song's title and
artist, nothing else. What it answers is kept in <data>/lyrics, so every song is asked about once; that it does not know
a song is remembered for a month. The soundtrack's own songs with words are fetched ahead (`fetch`), so that they are
there without the internet; the words themselves do not come with the program."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import struct
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("dronedesk.lyrics")

URL = "https://lrclib.net/api/search?"
TIMEOUT_S = 12
MAX_TAG = 1_000_000  # bytes: words are never larger
MISSING_S = 30 * 86400.0  # a song it did not know is not asked about again sooner
NEAR_S = 4.0  # a recording whose length differs by more is another version: its times would be wrong


@dataclass(frozen=True)
class Lyrics:
    """`lines`: (second, words), in order; the seconds are -1 when nobody wrote them down. An empty line is a pause in the singing."""

    lines: tuple[tuple[float, str], ...] = ()
    instrumental: bool = False

    @property
    def timed(self) -> bool:
        return bool(self.lines) and self.lines[0][0] >= 0

    def at(self, second: float) -> int:
        """The line that is sung at this moment, -1 before the first."""
        low, high = 0, len(self.lines)
        while low < high:
            middle = (low + high) // 2
            if self.lines[middle][0] <= second:
                low = middle + 1
            else:
                high = middle
        return low - 1


# ------------------------------------------------------------------ reading the text

_TIME = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
_WORD_TIME = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)
_TAG = re.compile(r"^\s*\[[a-z#]+:.*\]\s*$", re.IGNORECASE)


def parse(text: str) -> Lyrics | None:
    """LRC ("[01:02.50]words", also several times before one line) or plain text."""
    text = text.replace("﻿", "").replace("\r\n", "\n").replace("\r", "\n")
    found = _OFFSET.search(text)
    shift = int(found.group(1)) / 1000 if found else 0.0
    timed: list[tuple[float, str]] = []
    plain: list[str] = []
    for raw in text.split("\n"):
        if _TAG.match(raw):  # "[ar:...]", "[offset:...]"
            continue
        times, rest = [], raw.strip()
        while m := _TIME.match(rest):
            times.append(int(m.group(1)) * 60 + float(m.group(2).replace(":", ".")))
            rest = rest[m.end():].lstrip()
        words = re.sub(r"\s+", " ", _WORD_TIME.sub("", rest)).strip()
        timed += [(max(0.0, t - shift), words) for t in times]
        plain.append(words)
    if timed:
        timed.sort(key=lambda line: line[0])
        return Lyrics(tuple(timed)) if any(words for _t, words in timed) else None
    while plain and not plain[0]:
        plain.pop(0)
    while plain and not plain[-1]:
        plain.pop()
    return Lyrics(tuple((-1.0, words) for words in plain)) if plain else None


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


# ------------------------------------------------------------------ the song's own tags

def _mp4(f, size: int) -> str:
    """moov / udta / meta / ilst / ©lyr / data."""

    def inside(start: int, end: int, path: tuple[bytes, ...]) -> str:
        at = start
        while at + 8 <= end:
            f.seek(at)
            head = f.read(8)
            if len(head) < 8:
                break
            length, kind, body = struct.unpack(">I", head[:4])[0], head[4:], at + 8
            if length == 1:
                length, body = struct.unpack(">Q", f.read(8))[0], at + 16
            elif length == 0:
                length = end - at
            if length < 8:
                break
            if kind == path[0]:
                if len(path) == 1:  # "data": four bytes of type, four of locale, the text
                    f.seek(body + 8)
                    return f.read(min(MAX_TAG, max(0, at + length - body - 8))).decode("utf-8", "replace")
                found = inside(body + (4 if kind == b"meta" else 0), min(end, at + length), path[1:])
                if found:
                    return found
            at += length
        return ""

    return inside(0, size, (b"moov", b"udta", b"meta", b"ilst", b"\xa9lyr", b"data"))


def seconds(path: str) -> float:
    """How long an .m4a plays, from its header (moov / mvhd); 0 when it cannot be told."""
    try:
        with open(path, "rb") as f:
            size, at = os.path.getsize(path), 0
            inside = False
            while at + 8 <= size:
                f.seek(at)
                length, kind = struct.unpack(">I4s", f.read(8))
                if kind == b"mvhd":
                    body = f.read(32)
                    scale, long = struct.unpack(">IQ", body[20:32]) if body[0] == 1 else struct.unpack(">II", body[12:20])
                    return long / scale if scale else 0.0
                if kind == b"moov":
                    inside, at = True, at + 8
                    continue
                if inside and length < 8:
                    break
                if length == 1:
                    length = struct.unpack(">Q", f.read(8))[0]
                if length < 8:
                    break
                at += length
    except (OSError, struct.error, IndexError):
        pass
    return 0.0


def _id3(f) -> str:
    """The USLT frame of an ID3v2.3 or 2.4 tag."""
    head = f.read(10)
    if head[:3] != b"ID3" or head[3] not in (3, 4):
        return ""

    def soft(b: bytes) -> int:
        return b[0] << 21 | b[1] << 14 | b[2] << 7 | b[3]

    end = 10 + soft(head[6:10])
    while f.tell() + 10 <= end:
        frame = f.read(10)
        if len(frame) < 10 or not frame[0]:
            break
        size = soft(frame[4:8]) if head[3] == 4 else struct.unpack(">I", frame[4:8])[0]
        if frame[:4] != b"USLT":
            f.seek(size, os.SEEK_CUR)
            continue
        body = f.read(min(size, MAX_TAG))
        code, text = body[0], body[4:]  # the encoding, three letters of language, a description, the words
        wide = code in (1, 2)
        mark = b"\0\0" if wide else b"\0"
        at = text.find(mark)
        while wide and at % 2 and at != -1:
            at = text.find(mark, at + 1)
        words = text[at + len(mark):] if at >= 0 else text
        return words.decode({0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(code, "utf-8"), "replace").strip("\0")
    return ""


def _flac(f) -> str:
    if f.read(4) != b"fLaC":
        return ""
    while len(head := f.read(4)) == 4:
        size = int.from_bytes(head[1:], "big")
        if head[0] & 0x7F != 4:
            f.seek(size, os.SEEK_CUR)
        else:
            block = f.read(size)
            at = 4 + struct.unpack("<I", block[:4])[0]
            count, at = struct.unpack("<I", block[at:at + 4])[0], at + 4
            for _ in range(min(count, 10_000)):
                length = struct.unpack("<I", block[at:at + 4])[0]
                name, _eq, value = block[at + 4:at + 4 + length].partition(b"=")
                if name.upper() in (b"LYRICS", b"UNSYNCEDLYRICS", b"SYNCEDLYRICS"):
                    return value.decode("utf-8", "replace")
                at += 4 + length
        if head[0] & 0x80:
            break
    return ""


def embedded(path: str) -> str:
    """The words inside the file itself, "" when there are none or it is not a kind this reads."""
    kind = os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as f:
            if kind in (".m4a", ".mp4", ".aac", ".mov"):
                return _mp4(f, os.path.getsize(path))
            if kind == ".mp3":
                return _id3(f)
            if kind == ".flac":
                return _flac(f)
    except (OSError, struct.error, IndexError, OverflowError, RecursionError) as error:
        log.info("no words read from a file: %s", type(error).__name__)
    return ""


# ------------------------------------------------------------------ finding them

_NOISE = re.compile(r"\s*[(\[][^)\]]*\b(?:official|video|audio|lyrics?|visuali[sz]er|remaster(?:ed)?|feat|ft|hd|4k|клип|текст)\b[^)\]]*[)\]]", re.IGNORECASE)


def clean(title: str, artist: str) -> tuple[str, str]:
    """What players and browsers call a song -> its title and its first artist."""
    title = _NOISE.sub("", title).replace("’", "'").strip()
    artist = re.sub(r"\s+-\s+Topic$", "", artist).strip()
    if " - " in title:
        left, _dash, right = title.partition(" - ")
        if not artist or left.strip().casefold() == artist.casefold():
            artist, title = left.strip(), right.strip()
    return title, re.split(r"\s*(?:,|;| feat\.? | ft\.? )\s*", artist, flags=re.IGNORECASE)[0]


def _kept(folder: Path, title: str, artist: str, duration: float) -> Path:
    name = "|".join((*(x.casefold() for x in clean(title, artist)), str(int(duration // 10))))
    return folder / (hashlib.sha1(name.encode("utf-8")).hexdigest()[:20] + ".json")


def near(folder: Path, title: str, artist: str, duration: float, path: str = "") -> Lyrics | None:
    """Without the internet: a file beside the song, the song's tags, what was found earlier."""
    if path:
        stem = os.path.splitext(path)[0]
        for beside in (stem + ".lrc", stem + ".txt"):
            try:
                found = parse(_decode(Path(beside).read_bytes())) if os.path.getsize(beside) <= MAX_TAG else None
            except OSError:
                continue
            if found:
                return found
        found = parse(embedded(path))
        if found:
            return found
    try:
        kept = json.loads(_kept(folder, title, artist, duration).read_text(encoding="utf-8"))
        if "missing" in kept:
            return None
        return Lyrics(instrumental=True) if kept.get("instrumental") else parse(str(kept.get("text") or ""))
    except (OSError, ValueError, AttributeError):
        return None


def _ask(**words: str) -> list[dict]:
    request = urllib.request.Request(URL + urllib.parse.urlencode(words), headers={"User-Agent": "DroneDesk/2.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - a fixed https address
        answer = json.loads(response.read(4_000_000).decode("utf-8"))
    return [x for x in answer if isinstance(x, dict)] if isinstance(answer, list) else []


def best(found: list[dict], title: str, duration: float) -> dict | None:
    """The entry of this very recording: the same title, then lines with their times, then the nearest length."""

    def plain(text) -> str:
        return re.sub(r"[\W_]+", "", clean(str(text or ""), "")[0].casefold())

    def length(entry) -> float:
        try:
            return float(entry.get("duration") or 0)
        except (TypeError, ValueError):
            return 0.0

    wanted = plain(title)
    ranked = []
    for entry in found:
        name = plain(entry.get("trackName"))
        away = abs(length(entry) - duration) if duration > 0 and length(entry) > 0 else 0.0
        has = 0 if entry.get("syncedLyrics") else 1 if entry.get("plainLyrics") else 2 if entry.get("instrumental") else 9
        if has == 9 or not wanted or name != wanted or away > NEAR_S:
            continue
        ranked.append((has, away, len(ranked), entry))
    return min(ranked)[-1] if ranked else None


def _keep(folder: Path, title: str, artist: str, duration: float, answer: dict) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _kept(folder, title, artist, duration).write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    except OSError as error:
        log.info("the words were not kept: %s", type(error).__name__)


def _known_missing(folder: Path, title: str, artist: str, duration: float) -> bool:
    try:
        kept = json.loads(_kept(folder, title, artist, duration).read_text(encoding="utf-8"))
        return 0 <= time.time() - float(kept["missing"]) < MISSING_S
    except (OSError, ValueError, KeyError, TypeError):
        return False


def fetch(folder: Path, songs: list[tuple[str, str, str]], stop=lambda: False, pause: float = 3.0) -> int:
    """(title, artist, file) of songs whose words should be here before they are needed: those that are not yet are asked
    for one after another, without hurry. The first failure ends it, the next start goes on. How many were found."""
    found = 0
    for title, artist, path in songs:
        long = seconds(path)
        if long <= 0 or near(folder, title, artist, long, path) is not None or _known_missing(folder, title, artist, long):
            continue
        if stop():
            break
        try:
            found += online(folder, title, artist, long) is not None
        except (OSError, ValueError) as error:
            log.info("the soundtrack's words were not fetched: %s", type(error).__name__)
            break
        time.sleep(pause)
    return found


def online(folder: Path, title: str, artist: str, duration: float, again: bool = False) -> Lyrics | None:
    """Asks LRCLIB and keeps the answer. None: it does not know the song (`again`: ask even when it said so lately).
    Raises OSError when it cannot be reached."""
    name, who = clean(title, artist)
    if not name or not who:  # a title alone finds somebody else's song
        return None
    if not again and _known_missing(folder, title, artist, duration):
        return None
    entry = best(_ask(track_name=name, artist_name=who), name, duration) or best(_ask(q=f"{name} {who}"), name, duration)
    if entry is None:
        _keep(folder, title, artist, duration, {"title": name, "artist": who, "missing": int(time.time())})
        return None
    text = str(entry.get("syncedLyrics") or entry.get("plainLyrics") or "")
    found = parse(text) if text else Lyrics(instrumental=True)
    if found is None:
        return None
    _keep(folder, title, artist, duration, {"title": name, "artist": who, "text": text, "instrumental": found.instrumental})
    return found
