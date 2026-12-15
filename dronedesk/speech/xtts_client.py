"""DroneDesk's side of the XTTS-v2 worker (see scripts/xtts_worker.py).

The worker lives in its own Python environment (.venv-xtts: torch and the model's libraries), so DroneDesk's stays small.
This client starts it hidden, keeps it loaded, and turns "this text in this voice" into a stream of audio chunks: the
first chunk plays long before the whole phrase is ready.

A phrase said before comes from disk at once: `models/voices/<drone>/lines` holds what was rendered ahead of time
(scripts/prerender_voices.py: her stock phrases), `voice-cache-xtts` in the data folder what she has said since.

There is no fallback here: if the worker cannot start or a phrase fails, the caller gets XttsError and she says nothing
rather than speaking in another voice.
"""

from __future__ import annotations

import hashlib
import logging
import re
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Iterator

import numpy as np

log = logging.getLogger("dronedesk.xtts")
OUT_RATE = 24000
CACHE_FILES = 1500
PHRASE_TIMEOUT = 300  # seconds of silence from the worker before it is taken as hung: with memory short it can be slow, not dead
MAX_CHARS = 170  # the model's limit for Russian is 182 characters a piece; beyond it the voice falls apart
PRERENDER_TOLERANCE = 0.08  # a phrase rendered ahead at speed 1.0 is used for any speed this close to it


class XttsError(Exception):
    """Carries a Russian, user-facing message."""


def split_for_voice(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Sentences, and a sentence too long for the model at its commas, then at its spaces. Nothing is lost."""
    pieces: list[str] = []
    for sentence in re.split(r"(?<=[.!?…])\s+", text.strip()):
        sentence = sentence.strip()
        while len(sentence) > limit:
            cut = max(sentence.rfind(", ", 0, limit), sentence.rfind("; ", 0, limit), sentence.rfind(" — ", 0, limit))
            cut = cut + 1 if cut > limit // 3 else sentence.rfind(" ", 0, limit)
            if cut <= 0:
                cut = limit
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            pieces.append(sentence)
    return pieces


_BRANDS = {"youtube": "ютуб", "telegram": "телеграм", "google": "гугл", "gmail": "джимейл", "word": "ворд", "excel": "эксель",
           "discord": "дискорд", "chrome": "хром", "windows": "виндоус", "steam": "стим", "spotify": "спотифай", "zoom": "зум",
           "meet": "мит", "drive": "драйв", "yandex": "яндекс", "ai": "эй ай", "cyn": "син", "uzi": "узи"}
_LETTERS = {"a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л",
            "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс",
            "y": "й", "z": "з"}
_SINGLE = {"v": "ви", "n": "эн", "j": "джей"}


def _in_russian_letters(word: str) -> str:
    low = word.lower()
    if low in _SINGLE:
        return _SINGLE[low]
    return _BRANDS.get(low) or "".join(_LETTERS.get(ch, ch) for ch in low)


def speakable(text: str) -> str:
    """What the model reads badly is spelled out: a time "15:00" comes out as garbled digits otherwise, and Latin letters
    inside a Russian sentence as noise: "YouTube" is said as "ютуб". And the full stop at the very end goes: with it the model
    adds a stray syllable after the phrase ("запущен, Тоня"; measured on 30 phrases read back: 6 with the stop, 0 without)."""
    text = re.sub(r"\b(\d{1,2}):00\b", lambda m: f"{m.group(1)} часов", text)
    text = re.sub(r"\b(\d{1,2}):0?(\d{1,2})\b", lambda m: f"{m.group(1)} {m.group(2)}", text)
    text = re.sub(r"[A-Za-z]+", lambda m: _in_russian_letters(m.group(0)), text)
    text = text.replace("«", "").replace("»", "").strip()
    return re.sub(r"[.…\s]+$", "", text)


def line_key(text: str, speed: float) -> str:
    """The name a phrase is stored under: the same whichever voice folder it lives in."""
    return hashlib.sha1(f"{speakable(text)}|{speed:.2f}".encode("utf-8")).hexdigest()


class XttsClient:
    def __init__(self, python: str, model_dir: str, worker: str, threads: int = 4, temperature: float = 0.65,
                 cache_dir: Path | None = None, log_path: Path | None = None, startup_timeout: float = 600.0, device: str = "auto") -> None:
        self.device = device  # "auto" | "cpu" | "cuda": the worker falls back to the processor by itself
        self.python, self.model_dir, self.worker = python, model_dir, worker
        self.threads, self.temperature = threads, temperature
        self.cache_dir = cache_dir
        self.log_path = log_path
        self.startup_timeout = startup_timeout
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._log_file = None
        self.last_used = time.monotonic()  # the last phrase it made, or its start
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- lifecycle

    def start(self) -> None:
        with self._lock:
            self._start_locked()

    def _start_locked(self) -> None:
        if self.alive:
            return
        self._log_file = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL
        command = [self.python, "-X", "utf8", self.worker, "--model", self.model_dir, "--threads", str(self.threads),
                   "--temperature", str(self.temperature), *(["--device", self.device] if self.device != "auto" else [])]
        try:
            self._proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log_file,
                                          # below normal: when the voice and the recogniser want the same core, hearing wins
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                          | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        except OSError as error:
            raise XttsError("Не удалось запустить голосовую модель.") from error
        try:
            ready = self._read(4, self.startup_timeout)
        except ValueError:
            ready = b""
        if ready != b"RDY1":
            self._kill()
            raise XttsError("Голосовая модель не загрузилась. Подробности в журнале xtts.log.")
        self.last_used = time.monotonic()
        log.info("voice worker ready (pid %s)", self._proc.pid)

    def close(self) -> None:
        with self._lock:
            self._kill()

    def rest(self, idle_s: float) -> bool:
        """Unload the model when it has made nothing for `idle_s` seconds: 3-4 GB back to the computer. What is stored on disk
        still plays at once (no worker is needed for it), and the next new phrase starts the worker again. Never waits: if
        the worker is loading or speaking, it is not idle. True when it was unloaded."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if not self.alive or time.monotonic() - self.last_used < idle_s:
                return False
            self._kill()
        finally:
            self._lock.release()
        log.info("voice worker unloaded after %.0f min without a new phrase", idle_s / 60)
        return True

    def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                proc.kill()

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _read(self, count: int, timeout: float) -> bytes:
        """Read `count` bytes from the worker or raise; a watchdog kills a worker that hangs."""
        proc = self._proc
        if proc is None:
            raise ValueError("no worker")
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        try:
            data = proc.stdout.read(count)
        finally:
            timer.cancel()
        if data is None or len(data) < count:
            raise ValueError("worker closed")
        return data

    # ---------------------------------------------------------------- voices

    def load_voice(self, folder: str) -> None:
        """Have this voice ready. A few seconds the first time for a voice, a moment afterwards."""
        path = folder.encode("utf-8")
        with self._lock:
            self._start_locked()
            try:
                self._proc.stdin.write(b"VOX1" + struct.pack("<I", len(path)) + path)
                self._proc.stdin.flush()
                status = self._read(4, 120)
                if status == b"ERR1":
                    size = struct.unpack("<I", self._read(4, 10))[0]
                    raise XttsError("Не удалось загрузить голос: " + self._read(size, 10).decode("utf-8", "replace"))
                if status != b"RDY1":
                    self._kill()
                    raise XttsError("Голосовая модель ответила непонятно.")
            except (OSError, struct.error, ValueError) as error:
                self._kill()
                raise XttsError("Голосовая модель перестала отвечать.") from error

    # -------------------------------------------------------------- speaking

    def cancel(self) -> None:
        """The phrase in progress is no longer wanted. Called from another thread, so no lock: one write of 4 bytes."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.write(b"STOP")
                proc.stdin.flush()
            except OSError:
                pass

    def speak(self, text: str, voice: str, speed: float = 1.0) -> Iterator[np.ndarray]:
        """Chunks of float32 mono audio at 24 kHz, as they are made. A phrase said before comes whole, from disk."""
        text = speakable(text)
        key = line_key(text, speed)
        ready = self._stored(voice, key)
        if ready is None and abs(speed - 1.0) <= PRERENDER_TOLERANCE:
            # scripts/prerender_voices.py renders her lines at speed 1.0. A user speed of 0.98 (or her own pace of 1.03)
            # used to miss every one of them and synthesise the phrase again, seconds later; a few per cent is inaudible.
            ready = self._stored_prerendered(voice, line_key(text, 1.0))
        if ready is not None:
            yield ready
            return
        size = len(text)
        if not size:
            return
        chunks: list[np.ndarray] = []
        complete = False
        with self._lock:
            if not self.alive:
                log.info("voice worker is not running; starting it")
                self._start_locked()
            proc = self._proc
            raw_voice, raw_text = voice.encode("utf-8"), text.encode("utf-8")
            try:
                proc.stdin.write(b"TTS1" + struct.pack("<II", int(speed * 1000), len(raw_voice)) + raw_voice
                                 + struct.pack("<I", len(raw_text)) + raw_text)
                proc.stdin.flush()
                while True:
                    status = self._read(4, PHRASE_TIMEOUT)
                    if status == b"CHK1":
                        count = struct.unpack("<I", self._read(4, 10))[0]
                        samples = np.frombuffer(self._read(count * 4, 60), np.float32).copy()
                        chunks.append(samples)
                        yield samples
                    elif status == b"END1":
                        complete = True
                        self.last_used = time.monotonic()
                        break
                    elif status == b"ERR1":
                        count = struct.unpack("<I", self._read(4, 10))[0]
                        raise XttsError("Голос не сработал: " + self._read(count, 10).decode("utf-8", "replace"))
                    else:
                        self._kill()
                        raise XttsError("Голосовая модель ответила непонятно.")
            except GeneratorExit:
                # The caller stopped listening in the middle of a phrase: the rest must be read away, or it would be taken
                # for the answer to the next one.
                self.cancel()
                self._drain()
                raise
            except (OSError, struct.error, ValueError) as error:
                self._kill()
                raise XttsError("Голосовая модель перестала отвечать.") from error
        if complete and chunks:
            self._store(key, voice, np.concatenate(chunks))

    def _drain(self) -> None:
        try:
            while True:
                status = self._read(4, 30)
                if status == b"END1":
                    return
                if status not in (b"CHK1", b"ERR1"):
                    self._kill()
                    return
                count = struct.unpack("<I", self._read(4, 10))[0]
                self._read(count * 4 if status == b"CHK1" else count, 30)
        except (OSError, struct.error, ValueError):
            self._kill()

    # ----------------------------------------------------------------- cache

    def _cache_path(self, key: str, voice: str) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / f"{Path(voice).name}-{key}.npy"

    def _stored(self, voice: str, key: str) -> np.ndarray | None:
        for path in (Path(voice) / "lines" / f"{key}.npy", self._cache_path(key, voice)):
            try:
                if path is not None and path.is_file():
                    return np.load(path, allow_pickle=False).astype(np.float32)
            except (OSError, ValueError):
                pass
        return None

    @staticmethod
    def _stored_prerendered(voice: str, key: str) -> np.ndarray | None:
        path = Path(voice) / "lines" / f"{key}.npy"
        try:
            return np.load(path, allow_pickle=False).astype(np.float32) if path.is_file() else None
        except (OSError, ValueError):
            return None

    def has(self, text: str, voice: str, speed: float = 1.0) -> bool:
        """Is this phrase on disk, so that it plays without the model?"""
        text = speakable(text)
        paths = [Path(voice) / "lines" / f"{line_key(text, speed)}.npy", self._cache_path(line_key(text, speed), voice)]
        if abs(speed - 1.0) <= PRERENDER_TOLERANCE:
            paths.append(Path(voice) / "lines" / f"{line_key(text, 1.0)}.npy")
        return not text or any(p is not None and p.is_file() for p in paths)

    def _store(self, key: str, voice: str, audio: np.ndarray) -> None:
        path = self._cache_path(key, voice)
        if path is None:
            return
        try:
            np.save(path, audio.astype(np.float16), allow_pickle=False)
            files = sorted(self.cache_dir.glob("*.npy"), key=lambda p: p.stat().st_mtime)
            for old in files[:-CACHE_FILES]:
                old.unlink(missing_ok=True)
        except OSError:
            pass
