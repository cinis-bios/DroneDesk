"""Dictation anywhere (docs/V3_PLAN.md Part F1, after Telegram's Dictator): hold her dictation key, speak, and the words are
written where the cursor is when the key is let go.

- Hold the keys (dictation.hotkey, Ctrl+Alt+D) and speak; let go: the words are written. A short tap starts it and a second
  tap ends it, for long dictation. Esc while dictating throws it away.
- Her own microphone and recogniser record it (speech/stt.py, Listener.begin_dictation): no second microphone stream, no
  second model, and nothing heard meanwhile becomes a command. She does not speak while you dictate.
- The words go in by pasting: the clipboard is saved, the words are put on it marked "not for the clipboard history",
  Ctrl+V is pressed and the clipboard is given back. A clipboard that a password manager marked as private is never read:
  then the words are typed letter by letter instead, and the clipboard is not touched at all.
- Clean-up is local and instant (`tidy`): spaces, a capital at the start, "new line" / "новая строка", "new paragraph" /
  "новый абзац", and the user's own words (dictation.words). Numbers are never changed.
"""

from __future__ import annotations

import ctypes
import difflib
import io
import logging
import math
import re
import struct
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from .i18n import T

log = logging.getLogger("dronedesk.dictation")

RATE = 16000  # the recogniser's rate (speech/stt.py): 16 kHz, 16-bit mono
TAP_S = 0.35  # the keys let go sooner than this: a tap, and it records until the next press
MIN_AUDIO_S = 0.45  # less than this is a slip of the finger, not words
LONGEST_S = 120  # one dictation at most (dictation.max_seconds)
PIECE_S = 12.0  # the recogniser reads at most this much at a time: longer dictation is cut at its quietest moments
SHORTEST_PIECE_S = 7.0
MODS_UP_S = 1.5  # after the keys are let go, the paste waits this long at most for Ctrl, Alt, Shift and Win to be up
PASTE_SETTLE_S = 0.35  # the program in front reads the clipboard after Ctrl+V; it is given back after this

VK_ESCAPE = 0x1B
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
MODIFIER_KEYS = (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)

LANGUAGES = ("auto", "ru", "en")  # what the recogniser is told: auto = it decides for every piece


# ================================================================== the words

_LINE = {
    "\n\n": (r"нов(?:ый|ого) абзац\w*", r"new paragraph"),
    "\n": (r"нов(?:ая|ую) строк\w*", r"new line", r"next line"),
}
_SPOKEN_BREAK = re.compile(  # the sentence before keeps its own full stop; the one the recogniser put after the words goes
    r"[\s,]*\b(" + "|".join(p for pats in _LINE.values() for p in pats) + r")\b[\s,.;:!?]*", re.IGNORECASE)
_FIRST_WORD = re.compile(r"(^|\n)([^\W\d_][\w'’-]*)")
_DIGITS = re.compile(r"\d+")
_WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", re.UNICODE)


def digit_groups(text: str) -> list[str]:
    """Every run of digits, in order: what tidy must hand back exactly as it came."""
    return _DIGITS.findall(text or "")


def _break_for(spoken: str) -> str:
    spoken = spoken.lower()
    for mark, patterns in _LINE.items():
        if any(re.fullmatch(p, spoken, re.IGNORECASE) for p in patterns):
            return mark
    return " "


def apply_words(text: str, words) -> str:
    """The user's own words (names, slang): a recognised word, or a run of words, that is close to one of them becomes it,
    spelled the user's way. Never a number, never a word that already matches another of theirs."""
    own = [" ".join(str(w).split()) for w in (words or []) if str(w).strip()]
    if not own or not text:
        return text
    tokens = list(_WORD.finditer(text))
    if not tokens:
        return text
    replaced: dict[int, tuple[int, str]] = {}  # start of the first word -> (end of the last word, the user's spelling)
    taken: set[int] = set()
    for word in sorted(own, key=lambda w: -len(w.split())):  # longer names first: "Ivan Petrov" before "Ivan"
        size = len(word.split())
        if any(ch.isdigit() for ch in word):
            continue
        target = word.lower()
        for i in range(len(tokens) - size + 1):
            run = tokens[i:i + size]
            if any(t.start() in taken for t in run):
                continue
            between = [text[run[j].end():run[j + 1].start()] for j in range(size - 1)]
            if any(gap.strip() not in ("", "-") for gap in between):
                continue  # a comma or a full stop between them: not one name
            heard = " ".join(t.group() for t in run)
            if heard == word:
                taken.update(t.start() for t in run)
                continue
            low = heard.lower()
            if low == target or (len(target) >= 4 and low[:1] == target[:1]
                                 and difflib.SequenceMatcher(None, low, target).ratio() >= 0.8):
                replaced[run[0].start()] = (run[-1].end(), word)
                taken.update(t.start() for t in run)
    if not replaced:
        return text
    out, at = [], 0
    for start in sorted(replaced):
        end, word = replaced[start]
        out.append(text[at:start])
        out.append(word)
        at = end
    out.append(text[at:])
    return "".join(out)


def tidy(text: str, words=()) -> str:
    """What the recogniser wrote, made ready to be written down: one space between words, "new line" / "новая строка"
    and "new paragraph" / "новый абзац" as breaks, the user's own words, a capital letter at the start and after a break.
    Numbers come out exactly as they went in."""
    if not text or not text.strip():
        return ""
    plain = " ".join(text.split())
    before = digit_groups(plain)
    text = _SPOKEN_BREAK.sub(lambda m: _break_for(m.group(1)), plain)
    text = "\n".join(" ".join(line.split()) for line in text.split("\n"))
    text = apply_words(text, words)
    text = text.strip(" \n") if text.strip() else ""

    def capital(m: re.Match) -> str:
        word = m.group(2)
        return m.group(1) + (word[0].upper() + word[1:] if word.islower() else word)  # "iPhone" stays as it is

    text = _FIRST_WORD.sub(capital, text)
    if digit_groups(text) != before:  # never happens: the clean-up leaves numbers alone (a guard, like Dictator's)
        log.warning("clean-up changed a number: the plain reading is written instead")
        return plain
    return text


# ================================================================== the sound

def pieces(pcm: bytes, longest_s: float = PIECE_S, shortest_s: float = SHORTEST_PIECE_S) -> list[bytes]:
    """A long dictation in pieces the recogniser reads well (at most `longest_s` each), each cut at the quietest tenth of
    a second between `shortest_s` and `longest_s`, so no word is cut in two when the speaker took a breath."""
    out: list[bytes] = []
    step = int(RATE * 0.1) * 2  # one block of 100 ms, in bytes
    longest, shortest = int(longest_s * 10) * step, int(shortest_s * 10) * step
    while len(pcm) > longest:
        window = pcm[shortest:longest]
        samples = np.frombuffer(window[: len(window) // step * step], np.int16).astype(np.float32)
        if len(samples) >= step // 2:
            levels = np.sqrt(np.mean(samples.reshape(-1, step // 2) ** 2, axis=1))
            cut = shortest + int(np.argmin(levels)) * step
        else:
            cut = longest
        out.append(pcm[:cut])
        pcm = pcm[cut:]
    if pcm:
        out.append(pcm)
    return out


def _tone(notes: list[tuple[float, float]], volume: float = 0.16) -> bytes:
    """A short soft chime as WAV bytes: (frequency, seconds) one after another, each faded in and out."""
    rate = 22050
    frames = bytearray()
    for freq, seconds in notes:
        count = int(rate * seconds)
        for i in range(count):
            fade = min(1.0, i / (rate * 0.008), (count - i) / (rate * 0.02))
            frames += struct.pack("<h", int(32767 * volume * fade * math.sin(2 * math.pi * freq * i / rate)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buffer.getvalue()


CHIMES = {
    "start": [(660.0, 0.05), (990.0, 0.07)],
    "stop": [(990.0, 0.05), (660.0, 0.07)],
    "cancel": [(440.0, 0.09)],
}


def chime(kind: str, folder: Path | None = None) -> None:
    """Start, stop or cancel: a quiet chime (Windows' own player, never her voice). Made once into the data folder."""
    try:
        import winsound

        from .config import data_dir

        place = (folder or data_dir()) / "sounds"
        place.mkdir(parents=True, exist_ok=True)
        path = place / f"dictation_{kind}.wav"
        if not path.is_file():
            path.write_bytes(_tone(CHIMES.get(kind, CHIMES["stop"])))
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:  # noqa: BLE001 - a chime is never worth an error
        log.debug("chime failed", exc_info=True)


# ================================================================== the clipboard and the keys

class Board(Protocol):
    def private(self) -> bool: ...
    def save(self) -> list[tuple[int, bytes]] | None: ...
    def put(self, text: str) -> bool: ...
    def restore(self, saved: list[tuple[int, bytes]]) -> None: ...


class Keys(Protocol):
    def down(self, vk: int) -> bool: ...
    def paste(self) -> None: ...
    def type(self, text: str) -> None: ...


GDI_FORMATS = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}  # handles that are not memory: a bitmap, a metafile, a palette
FORMAT_CAP = 32 * 1024 * 1024
TOTAL_CAP = 64 * 1024 * 1024


class WinBoard:
    """The Windows clipboard through plain Win32 (any thread may call it)."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u, k = self.user32, self.kernel32
        u.OpenClipboard.argtypes = (wintypes.HWND,)
        u.EnumClipboardFormats.argtypes = (wintypes.UINT,)
        u.EnumClipboardFormats.restype = wintypes.UINT
        u.GetClipboardData.argtypes = (wintypes.UINT,)
        u.GetClipboardData.restype = wintypes.HANDLE
        u.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
        u.SetClipboardData.restype = wintypes.HANDLE
        u.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
        u.RegisterClipboardFormatW.argtypes = (wintypes.LPCWSTR,)
        u.RegisterClipboardFormatW.restype = wintypes.UINT
        k.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
        k.GlobalAlloc.restype = wintypes.HGLOBAL
        k.GlobalLock.argtypes = (wintypes.HGLOBAL,)
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
        k.GlobalSize.argtypes = (wintypes.HGLOBAL,)
        k.GlobalSize.restype = ctypes.c_size_t
        k.GlobalFree.argtypes = (wintypes.HGLOBAL,)
        self.exclude = u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
        self.viewer_ignore = u.RegisterClipboardFormatW("Clipboard Viewer Ignore")
        self.history = u.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
        self.cloud = u.RegisterClipboardFormatW("CanUploadToCloudClipboard")

    def _open(self) -> bool:
        for _ in range(20):  # another program may hold it for a moment
            if self.user32.OpenClipboard(None):
                return True
            time.sleep(0.025)
        return False

    def _read(self, fmt: int) -> bytes | None:
        handle = self.user32.GetClipboardData(fmt)
        if not handle:
            return None
        size = self.kernel32.GlobalSize(handle)
        if not size or size > FORMAT_CAP:
            return None
        pointer = self.kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer, size)
        finally:
            self.kernel32.GlobalUnlock(handle)

    def _write(self, fmt: int, data: bytes) -> None:
        handle = self.kernel32.GlobalAlloc(0x0002, max(1, len(data)))  # GMEM_MOVEABLE
        if not handle:
            return
        pointer = self.kernel32.GlobalLock(handle)
        if not pointer:
            self.kernel32.GlobalFree(handle)
            return
        ctypes.memmove(pointer, data, len(data))
        self.kernel32.GlobalUnlock(handle)
        if not self.user32.SetClipboardData(fmt, handle):
            self.kernel32.GlobalFree(handle)  # on success the clipboard owns it

    def _hide_from_history(self) -> None:
        """Marks what is on the clipboard now as not for clipboard managers, Win+V history or the cloud clipboard."""
        self._write(self.exclude, b"\0")
        self._write(self.history, struct.pack("<I", 0))
        self._write(self.cloud, struct.pack("<I", 0))

    def private(self) -> bool:
        if not self._open():
            return True  # cannot look: treat it as private and leave it alone
        try:
            if self.user32.IsClipboardFormatAvailable(self.exclude) or self.user32.IsClipboardFormatAvailable(self.viewer_ignore):
                return True
            if self.user32.IsClipboardFormatAvailable(self.history):
                flag = self._read(self.history)
                return bool(flag) and len(flag) >= 4 and struct.unpack("<I", flag[:4])[0] == 0
            return False
        finally:
            self.user32.CloseClipboard()

    def save(self) -> list[tuple[int, bytes]] | None:
        if not self._open():
            return None
        try:
            saved, total, fmt = [], 0, 0
            while True:
                fmt = self.user32.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                if fmt in GDI_FORMATS:
                    continue
                data = self._read(fmt)
                if data is None:
                    continue
                total += len(data)
                if total > TOTAL_CAP:
                    return None  # too much to hold: the words are typed instead, the clipboard is not touched
                saved.append((fmt, data))
            return saved
        finally:
            self.user32.CloseClipboard()

    def put(self, text: str) -> bool:
        if not self._open():
            return False
        try:
            self.user32.EmptyClipboard()
            self._write(13, text.encode("utf-16-le") + b"\0\0")  # CF_UNICODETEXT
            self._hide_from_history()
            return bool(self.user32.IsClipboardFormatAvailable(13))
        finally:
            self.user32.CloseClipboard()

    def restore(self, saved: list[tuple[int, bytes]]) -> None:
        if not self._open():
            log.warning("the clipboard could not be given back: it was busy")
            return
        try:
            self.user32.EmptyClipboard()
            for fmt, data in saved:
                self._write(fmt, data)
            if saved:
                self._hide_from_history()  # the user's own copy again: not a second entry in the Win+V history
        finally:
            self.user32.CloseClipboard()


class WinKeys:
    def down(self, vk: int) -> bool:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)

    def paste(self) -> None:
        from .tools import winapi

        winapi.press(["ctrl", "v"])

    def type(self, text: str) -> None:
        from .tools import winapi

        winapi.type_text(text, delay=0.002)


def write_at_cursor(text: str, board: Board | None = None, keys: Keys | None = None,
                    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> str:
    """Writes the words where the cursor is. Returns how: "pasted", "typed", "clipboard" (the keys could not be pressed
    there, e.g. a window run as administrator: the words stay on the clipboard for Ctrl+V) or "failed"."""
    board = board or WinBoard()
    keys = keys or WinKeys()
    end = clock() + MODS_UP_S
    while any(keys.down(vk) for vk in MODIFIER_KEYS) and clock() < end:
        sleep(0.03)  # Ctrl+Alt still down would turn Ctrl+V into Ctrl+Alt+V

    def typed() -> str:
        try:
            keys.type(text)
            return "typed"
        except OSError:
            return "failed"

    if board.private():
        return typed()  # a password manager's secret: never read, never replaced
    saved = board.save()
    if saved is None:
        return typed()
    if not board.put(text):
        return typed()
    try:
        keys.paste()
    except OSError:
        return "clipboard"  # nothing could be pressed there: the words stay on the clipboard for the user
    sleep(PASTE_SETTLE_S)
    board.restore(saved)
    return "pasted"


# ================================================================== the dictation itself

class Recorder(Protocol):
    def begin_dictation(self) -> bool: ...
    def end_dictation(self) -> bytes: ...
    def read_dictation(self, pcm: bytes, language: str, on_text: Callable[[str], None]) -> None: ...


class Dictation:
    """The state of one dictation: idle -> hold | tap -> reading -> idle. Everything here runs on the interface's thread:
    `pressed` from the hotkey, `tick` from a timer while it records, `finish` when the words come back from the recogniser.

    `recorder()` gives the Listener (None while hearing is off); `post(fn)` runs fn on the interface's thread later;
    `write(text)` writes the words where the cursor is (on a thread of its own) and returns nothing."""

    def __init__(self, recorder: Callable[[], Recorder | None], *, keys: Keys | None = None,
                 write: Callable[[str], None] | None = None, status: Callable[[str], None] = lambda _t: None,
                 problem: Callable[[str], None] = lambda _t: None, post: Callable[[Callable[[], None]], None] = lambda fn: fn(),
                 started: Callable[[], None] = lambda: None, ended: Callable[[], None] = lambda: None,
                 words: Callable[[], list] = lambda: [], language: Callable[[], str] = lambda: "auto",
                 sounds: Callable[[], bool] = lambda: True, longest: Callable[[], int] = lambda: LONGEST_S,
                 chime: Callable[[str], None] = chime, clock: Callable[[], float] = time.monotonic) -> None:
        self.recorder, self.keys, self.write = recorder, keys or WinKeys(), write or self._write_on_thread
        self.status, self.problem, self.post, self.started, self.ended = status, problem, post, started, ended
        self.words, self.language, self.sounds, self.longest, self.chime, self.clock = words, language, sounds, longest, chime, clock
        self.state = "idle"
        self.vk = 0  # the key of the combination that is held (its letter): let go = the end of a held dictation
        self._began = 0.0
        self._shown = -1
        self._source: Recorder | None = None
        self._serial = 0  # a reading that comes back after a newer dictation began is not written

    @property
    def active(self) -> bool:
        """Recording: the interface's timer calls tick() while this is true."""
        return self.state in ("hold", "tap")

    # ------------------------------------------------------------------ the keys

    def pressed(self, vk: int = 0) -> None:
        if self.state == "idle":
            self._start(vk)
        elif self.state == "tap":
            self._stop()
        elif self.state == "reading":
            self.status(T("Ещё записываю прошлое…", "Still writing the last words…"))
        # "hold": the keys are still down (the hotkey does not repeat): nothing to do

    def tick(self) -> None:
        if not self.active:
            return
        now = self.clock()
        if self.keys.down(VK_ESCAPE):
            self.cancel()
            return
        if self.state == "hold" and self.vk and not self.keys.down(self.vk):
            if now - self._began < TAP_S:
                self.state = "tap"  # a tap: it goes on until the keys are pressed again
                self._shown = -1
            else:
                self._stop()
                return
        if now - self._began >= max(5, int(self.longest() or LONGEST_S)):
            self._stop()
            return
        seconds = int(now - self._began)
        if seconds != self._shown:
            self._shown = seconds
            self.status(self._words(seconds))

    def _words(self, seconds: int) -> str:
        clock = f"{seconds // 60}:{seconds % 60:02d}"
        if self.state == "tap":
            # short enough for the status line (340 px) with a 10:00 clock: the longer wording cut off "Esc — отмена"
            return T(f"Диктовка {clock} · ещё нажатие — запишу · Esc — отмена",
                     f"Dictating {clock} · press again to write · Esc cancels")
        return T(f"Диктовка {clock} · отпустите — запишу · Esc — отмена",
                 f"Dictating {clock} · let go to write · Esc cancels")

    # ------------------------------------------------------------------ the steps

    def _start(self, vk: int) -> None:
        source = self.recorder()
        if source is None:
            self.problem(T("Для диктовки нужен её слух: в Настройках → «Голос» выберите «Как я говорю: голосом» или "
                           "«голосом и текстом».",
                           "Dictation needs her hearing: in Settings → Her voice, set “How I talk” to Voice or Voice and text."))
            return
        try:
            ok = source.begin_dictation()
        except Exception:  # noqa: BLE001
            log.exception("dictation could not start")
            ok = False
        if not ok:
            self.problem(T("Слух ещё загружается: диктовка будет через несколько секунд.",
                           "Her hearing is still loading: dictation works in a few seconds."))
            return
        self._source, self.vk, self._began, self._shown = source, int(vk or 0), self.clock(), -1
        self._serial += 1
        self.state = "hold" if self.vk else "tap"
        if self.sounds():
            self.chime("start")
        self.started()
        self.status(self._words(0))
        log.info("dictation started (%s)", self.state)

    def _stop(self) -> None:
        source, self._source = self._source, None
        pcm = b""
        try:
            pcm = source.end_dictation() if source is not None else b""
        except Exception:  # noqa: BLE001
            log.exception("dictation could not stop cleanly")
        self.ended()
        if len(pcm) < int(MIN_AUDIO_S * RATE) * 2:
            self.state = "idle"
            self.status("")
            if self.sounds():
                self.chime("cancel")
            log.info("dictation too short: nothing written")
            return
        if self.sounds():
            self.chime("stop")
        self.state = "reading"
        self.status(T("Записываю…", "Writing…"))
        serial = self._serial
        log.info("dictation of %.1f s: reading", len(pcm) / (2 * RATE))
        language = self.language() if self.language() in LANGUAGES else "auto"

        def came(text: str) -> None:
            self.post(lambda: self.finish(text, serial))

        try:
            source.read_dictation(pcm, language, came)
        except Exception:  # noqa: BLE001
            log.exception("dictation could not be read")
            self.finish("", serial)

    def cancel(self) -> None:
        """Esc, or her hearing went away: nothing is written."""
        if not self.active:
            return
        source, self._source = self._source, None
        try:
            if source is not None:
                source.end_dictation()
        except Exception:  # noqa: BLE001
            log.exception("dictation could not stop cleanly")
        self.state = "idle"
        self.ended()
        if self.sounds():
            self.chime("cancel")
        self.status(T("Диктовка отменена.", "Dictation cancelled."))
        log.info("dictation cancelled")

    def finish(self, text: str, serial: int | None = None) -> None:
        if serial is not None and serial != self._serial:
            return  # a newer dictation began meanwhile: this reading is history
        if self.state != "reading":
            return
        self.state = "idle"
        words = tidy(text, self.words())
        if not words:
            self.status(T("Не расслышала слов.", "I didn't catch any words."))
            return
        self.status(T("Записала.", "Written."))
        log.info("dictation: %d characters written", len(words))  # never the words themselves
        self.write(words)

    def _write_on_thread(self, text: str) -> None:
        def run() -> None:
            how = "failed"
            try:
                how = write_at_cursor(text)
            except Exception:  # noqa: BLE001
                log.exception("writing the dictation failed")
            log.info("dictation %s", how)
            if how == "clipboard":
                self.post(lambda: self.problem(T("Сюда я не могу напечатать (окно администратора?). Слова в буфере обмена: "
                                                 "нажмите Ctrl+V.",
                                                 "I can't type into that window (run as administrator?). The words are on "
                                                 "the clipboard: press Ctrl+V.")))
            elif how == "failed":
                self.post(lambda: self.problem(T("Не получилось записать слова.", "I couldn't write the words there.")))

        threading.Thread(target=run, name="dronedesk-dictation-write", daemon=True).start()
