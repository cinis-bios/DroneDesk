"""Speech recognition: GigaAM-Multilingual (Russian + English), run on the microphone by DroneDesk itself.

GigaAM reads a whole phrase at once (about 0.3 s for a typical command on this laptop), so the
parts a streaming recogniser used to provide are done here:
  * finding where a phrase starts and ends - an energy detector on the room's own noise floor,
    with half a second of audio kept from before the first loud moment so the first syllable of
    "Virtual studio code" is not lost;
  * live text - the phrase so far is re-read every ~0.8 s while it is being spoken;
  * ignoring DroneDesk's own voice - the microphone is fed silence while she talks (DeafSwitch).

It replaced Vosk: measured on the same phrases the small Russian Vosk model had no English at all
("imagine dragons" -> "иначе дженнингс") and wrote her name a dozen ways; GigaAM writes English
words in Latin when the whole phrase is English and as Russian transliteration inside a Russian
sentence, which matches the program and site names DroneDesk knows.

Audio never leaves this process and is never written to disk. While DroneDesk is asleep the microphone
is closed entirely.
"""

from __future__ import annotations

import difflib
import logging
import re
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import numpy as np

from .. import i18n
from ..config import SttConfig

log = logging.getLogger("dronedesk.stt")
RATE = 16000
BLOCK = 1600  # 100 ms
MODEL_FILE = "multilingual_large_ctc.int8.onnx"
PARTIAL_EVERY = 0.8  # seconds between live-text updates while a phrase is being spoken
FILLER = {"а", "э", "м", "эм", "ну", "ээ", "хм"}  # what a character model writes for a cough or a click


RESCUE_HEAD_S = 2.0  # how much of a phrase about to be dropped unread is read to see whether it starts with her name
STALE_PHRASE_S = 15.0  # a phrase whose text arrives later than this after it was spoken is dropped
MAX_COMMAND_S = 10.0  # the longest a phrase may be made (stt.max_phrase_s); Qwen takes about 4 s of work per 10 s of sound
DICTATION_BLOCKS = 3000  # 5 minutes: the most one dictation keeps (dronedesk/dictation.py stops at dictation.max_seconds)


def phrase_blocks(seconds: float) -> int:
    """stt.max_phrase_s in 100 ms blocks, kept between 3 s and MAX_COMMAND_S."""
    return int(max(3.0, min(MAX_COMMAND_S, float(seconds or MAX_COMMAND_S))) * 10)


class SttError(Exception):
    """Carries a Russian, user-facing message."""


def check_model(config: SttConfig) -> None:
    if config.backend not in ("gigaam", "qwen"):
        raise SttError(f"Распознавание «{config.backend}» не поддерживается.")
    if config.backend == "qwen":
        from .qwen_asr import available

        if not available(config.qwen_model_path):
            raise SttError("Модель Qwen3-ASR не установлена (models/qwen3-asr-17). Меню трея → «Дополнительно» → "
                           "«Настроить заново…» поставит её или выберет GigaAM.")
        return
    if not (Path(config.model_path) / MODEL_FILE).is_file():
        raise SttError("Модель распознавания речи (GigaAM) не установлена. См. раздел «Установка» в README.")


def input_devices() -> list[str]:
    import sounddevice as sd

    names = []
    for device in sd.query_devices():
        if device["max_input_channels"] > 0 and device["hostapi"] == sd.default.hostapi:
            names.append(device["name"])
    return names


class NoiseGate:
    """Tracks the room's noise floor, so "loud" means "louder than this room usually is".

    Measured on this laptop (scripts/diag_speech.py): a fixed threshold cut quiet words, so the
    threshold follows the floor, never above the user's sensitivity ceiling."""

    MIN_GATE = 0.0004
    AMBIENT_MARGIN = 2.0  # over a sustained sound (music, a video) a voice must be this much louder to count

    def __init__(self, sensitivity: int) -> None:
        self.ceiling = (100 - max(0, min(100, sensitivity))) / 100 * 0.04
        self.floor = 0.001
        self.ambient = 0.0  # level of a sound that went on for seconds without a pause (see absorb); fades once it stops

    @property
    def threshold(self) -> float:
        # The user's ceiling caps how deaf a *noisy room* may make her, but not a sound known to be sustained: a laptop's
        # own music sits above the ceiling and, without this, every block of it counted as speech.
        return max(self.MIN_GATE, min(self.ceiling, self.floor * 3), self.ambient * self.AMBIENT_MARGIN)

    def absorb(self, level: float) -> None:
        """A stretch of sound lasted too long to be a command: its typical level is the room for now."""
        self.ambient = max(self.ambient, level)

    def update(self, level: float) -> bool:
        """Feed one block's level; returns whether it is louder than the room."""
        if level < self.floor * 2 + 1e-4:  # a quiet moment: the floor drifts toward it, speech never moves it
            self.floor += (level - self.floor) * 0.02
        if self.ambient:
            # while the sound goes on the memory of it fades slowly (halves in ~14 s); once it clearly stopped, quickly (~1.5 s)
            self.ambient *= 0.95 if level < self.ambient * 0.5 else 0.995
            if self.ambient < self.MIN_GATE:
                self.ambient = 0.0
        return level >= self.threshold


def sustained_level(pcm: bytes) -> float:
    """The typical (median) loudness of 100 ms blocks of a recording: a voice over music moves the average, not the median."""
    samples = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    blocks = len(samples) // BLOCK
    if blocks == 0:
        return 0.0
    levels = np.sqrt(np.mean(samples[: blocks * BLOCK].reshape(blocks, BLOCK) ** 2, axis=1))
    return float(np.median(levels))


class DeafSwitch:
    """Turns the microphone into silence while DroneDesk is talking, and drops half-heard audio at both edges."""

    def __init__(self) -> None:
        self.deaf = False

    def process(self, data: bytes, deaf: bool) -> tuple[bytes, bool]:
        """Returns (audio to use, whether everything heard so far must be dropped)."""
        changed = deaf != self.deaf
        self.deaf = deaf
        return (bytes(len(data)) if deaf else data), changed


class Endpointer:
    """Cuts the microphone stream into phrases: where speech starts, where it ends.

    A phrase starts after `start` loud blocks in a row; the `preroll` blocks before them are kept, so
    the beginning of the first word is inside the phrase. It ends after `end` quiet blocks, or at
    `max_blocks`. A burst shorter than `min_loud` blocks (a click, a knock) is dropped."""

    def __init__(self, preroll: int = 5, start: int = 2, end: int = 5, max_blocks: int = 250, min_loud: int = 3,
                 drop_long: bool = False) -> None:
        self.preroll, self.start, self.end, self.max_blocks, self.min_loud = preroll, start, end, max_blocks, min_loud
        self.drop_long = drop_long  # reaching max_blocks without a pause is "long" (not a command), not an ordinary "end"
        self.reset()

    def reset(self) -> None:
        self._pre: list[bytes] = []
        self._speech: list[bytes] = []
        self.active = False
        self._loud_run = self._quiet_run = self._loud_total = 0

    def feed(self, block: bytes, loud: bool) -> str | None:
        """None, "start", "end" (take() the phrase) or "drop" (noise; take() and discard)."""
        if not self.active:
            self._pre.append(block)
            del self._pre[: max(0, len(self._pre) - (self.preroll + self.start))]
            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= self.start:
                self.active, self._speech = True, list(self._pre)
                self._quiet_run, self._loud_total = 0, self._loud_run
                return "start"
            return None
        self._speech.append(block)
        if loud:
            self._quiet_run = 0
            self._loud_total += 1
        else:
            self._quiet_run += 1
        if self._quiet_run < self.end and len(self._speech) >= self.max_blocks and self.drop_long:
            return "long"
        if self._quiet_run >= self.end or len(self._speech) >= self.max_blocks:
            return "end" if self._loud_total >= self.min_loud else "drop"
        return None

    def snapshot(self, last_blocks: int = 100) -> bytes:
        return b"".join(self._speech[-last_blocks:])

    def take(self) -> bytes:
        """The phrase, without most of the closing silence; the detector starts over."""
        blocks = self._speech[: len(self._speech) - max(0, self._quiet_run - 2)]
        self.reset()
        return b"".join(blocks)


_CYR_TO_LAT = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
               "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
               "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y",
               "ь": "", "э": "e", "ю": "yu", "я": "ya"}
_LAT_TO_CYR = {"a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и", "j": "дж",
               "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т",
               "u": "у", "v": "в", "w": "в", "x": "кс", "y": "й", "z": "з"}


# Whisper copies the style of what it is shown first: with a few phrases in which English names are written in
# Latin it writes the name "Нори" and "iPhone review" the same way (measured: without it "Но редкой", "айфон ревью").
WHISPER_PROMPT = "Нори, включи Imagine Dragons. Найди в ютубе iPhone review. Открой Discord."
_WHISPER_GHOSTS = ("продолжение следует", "субтитры", "спасибо за просмотр", "подписывайтесь", "редактор субтитров", "thanks for watching")


HEAD_S = 3.0  # room sound is read only this far first...
HEAD_FROM_S = 4.0  # ...when the phrase is longer than this; the rest only if the start could be addressed to her


def sounds_like_a_call(text: str) -> bool:
    """The first word is shaped like her name ("нори", "мари", "ну"): worth a second reading even without English words."""
    words = text.split()
    return len(words) >= 2 and bool(re.fullmatch(r"[нм][аоуиэе][а-яё]{0,4}", words[0])) and words[0] != "нори"


def usable_second_reading(text: str, first: str) -> str:
    """Whisper's text, or "" when it is empty, a known hallucination on noise ("Продолжение следует..."), or the same."""
    clean = text.strip()
    low = clean.lower()
    if sum(ch.isalpha() for ch in clean) < 3 or any(ghost in low for ghost in _WHISPER_GHOSTS) or low == first.strip().lower():
        return ""
    plain = re.sub(r"[^\w ]", "", low)
    if plain and plain in re.sub(r"[^\w ]", "", WHISPER_PROMPT.lower()):  # the prompt read back on noise
        if difflib.SequenceMatcher(None, plain, first.lower()).ratio() < 0.35:
            return ""
    return clean


def unmix_script(text: str) -> str:
    """"imagine дraгons" -> "imagine dragons". A character recogniser sometimes spells one word with
    letters of both alphabets; the minority letters are converted to the majority alphabet so that
    the word means something to a search box or a program list."""
    out = []
    for word in text.split():
        lat = sum(ch.isascii() and ch.isalpha() for ch in word)
        cyr = sum("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in word)
        if lat and cyr:
            to_lat = lat >= cyr
            table = _CYR_TO_LAT if to_lat else _LAT_TO_CYR
            word = "".join(
                table.get(ch.lower(), ch) if ch.isalpha() and (not ch.isascii()) == to_lat else ch for ch in word)
        out.append(word)
    return " ".join(out)


class Listener(threading.Thread):
    """Reads the microphone and reports phrases. Callbacks fire on worker threads - keep them short."""

    def __init__(self, config: SttConfig, on_partial: Callable[[str], None], on_final: Callable[..., None],
                 on_level: Callable[[float], None], on_error: Callable[[str], None],
                 on_ready: Callable[[], None] | None = None) -> None:
        super().__init__(name="dronedesk-stt", daemon=True)
        check_model(config)
        self.config = config
        self.on_partial, self.on_final, self.on_level, self.on_error = on_partial, on_final, on_level, on_error
        self.on_ready = on_ready or (lambda: None)
        self._open = threading.Event()  # mic should be open
        self._reset = threading.Event()  # drop whatever was half-heard
        self._switch = threading.Event()  # device changed
        self._stop = threading.Event()
        self.device_name: str | None = config.input_device
        self.active_device = ""
        self.deaf_source: Callable[[], bool] | None = None  # set by the assistant: "is DroneDesk talking?"
        self.listening_source: Callable[[], bool] | None = None  # set by the assistant: "is she listening to a command?"
        # set by the assistant: "would a phrase that starts like this matter?" (her name first, or a window she opened)
        self.wants_whole: Callable[[str], bool] | None = None
        self.calls_her: Callable[[str], bool] | None = None  # set by the assistant: "do these words start with her name?"
        self._model = None
        self._latest = 0  # serial of the newest phrase handed to the worker
        self._epoch = 0  # bumped by discard_heard(): a phrase read under an older epoch is history and never reported
        self._qwen = None  # Qwen3-ASR-1.7B when backend is "qwen"
        self._english = None  # Whisper large-v3-turbo on the iGPU (optional, loads in the background)
        self._english_used = time.monotonic()  # loaded or last read with: it rests after stt.english_rest_min unused
        self._english_resting = False
        self._english_loading = False
        self._doubt = None  # which words sound English-ish (speech/doubt.py), set up with the model
        # In a noisy room the pause that ends a phrase may never come. A phrase is cut after stt.max_phrase_s and read as it
        # is: the user's words are in it. (It used to be thrown away as "the room's sound" at 10 s, command and all.)
        self._endpointer = Endpointer(max_blocks=phrase_blocks(config.max_phrase_s), drop_long=True)
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dronedesk-asr")  # keeps phrases in order
        self._generation = 0  # bumped whenever pending live-text jobs must be discarded
        self._partial_busy = False
        self._mic_reported = False
        # Dictation (dronedesk/dictation.py, docs/V3_PLAN.md F1): while it runs every block of sound lands here and none
        # in a phrase, so nothing said meanwhile is a command; the same microphone and the same model, nothing twice.
        self._dictation: list[bytes] | None = None
        self._dictation_lock = threading.Lock()
        self._mic_for_dictation = False  # the microphone was closed (she slept) and opened only for the dictation
        self.on_dictation_partial: Callable[[str], None] | None = None  # the words so far (GigaAM only: Qwen is too slow)

    # --------------------------------------------------------------- control

    def open_mic(self) -> None:
        self._reset.set()
        self._open.set()

    def close_mic(self) -> None:
        if self.dictating:  # she was put to sleep mid-dictation: the microphone stays until the dictation ends, then closes
            self._mic_for_dictation = True
            return
        self._open.clear()
        self._switch.set()

    def reset(self) -> None:
        self._reset.set()

    def discard_heard(self) -> None:
        """Everything heard up to this moment is history: the phrase being recorded, the ones waiting to be read and the one
        being read now. Called on a click and on "sleep": what was said before the click must not become the command, and a
        task being dictated when she is put to sleep must not run."""
        self._epoch += 1
        self._reset.set()

    # --------------------------------------------------------------- dictation (dronedesk/dictation.py)

    def begin_dictation(self) -> bool:
        """From now on the microphone's sound is kept for dictation, not read as commands. False: the recogniser is not
        ready (still loading, or shut down), and nothing changes."""
        if self._stop.is_set() or (getattr(self, "_qwen", None) is None and getattr(self, "_model", None) is None):
            return False
        with self._dictation_lock:
            self._dictation = []
        self.discard_heard()  # a phrase half-heard before the keys is neither a command nor part of the dictation
        if not self._open.is_set():
            self._mic_for_dictation = True
            self.open_mic()
        return True

    def end_dictation(self) -> bytes:
        """The sound since begin_dictation; hearing goes back to listening for commands (the microphone closes again if
        it was opened only for this)."""
        with self._dictation_lock:
            blocks, self._dictation = self._dictation or [], None
        if self._mic_for_dictation:
            self._mic_for_dictation = False
            self.close_mic()
        self.discard_heard()
        return b"".join(blocks)

    @property
    def dictating(self) -> bool:
        return getattr(self, "_dictation", None) is not None

    def read_dictation(self, pcm: bytes, language: str, on_text: Callable[[str], None]) -> None:
        """Reads the dictation on the recogniser's own worker (after any phrase still being read) and hands the text to
        `on_text` on that thread; "" when nothing could be read."""
        self._submit(self._read_dictation, pcm, language, on_text)

    def _read_dictation(self, pcm: bytes, language: str, on_text: Callable[[str], None]) -> None:
        from ..dictation import pieces

        started = time.perf_counter()
        parts: list[str] = []
        try:
            for piece in pieces(pcm):
                text = self._read_piece(piece, language)
                if text:
                    parts.append(text)
        except Exception:  # noqa: BLE001
            log.exception("reading the dictation failed")
        log.info("dictation of %.1f s read in %.1f s", len(pcm) / (2 * RATE), time.perf_counter() - started)
        on_text(" ".join(parts))

    def _read_piece(self, pcm: bytes, language: str) -> str:
        qwen = getattr(self, "_qwen", None)
        if qwen is None:
            return self._read(pcm)[0]
        seconds = len(pcm) / (2 * RATE)
        before = qwen.language
        qwen.language = {"auto": "", "ru": "Russian", "en": "English"}.get(language, before)
        try:  # a long piece may take a while on a busy processor: more time than for a command, never forever
            audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
            return qwen.transcribe(audio, max_new_tokens=16 + int(seconds * 9), max_seconds=max(8.0, seconds * 2.5))
        finally:
            qwen.language = before

    def _dictation_block(self, data: bytes) -> None:
        with self._dictation_lock:
            kept = self._dictation
            if kept is None or len(kept) >= DICTATION_BLOCKS:
                return  # the controller stops long before this; a guard against a dictation that never ended
            kept.append(data)
            tail = b"".join(kept[-80:]) if len(kept) % 8 == 0 else b""  # every 0.8 s: the last 8 s, for the words so far
        if tail and getattr(self, "on_dictation_partial", None) is not None and self._qwen is None and not self._partial_busy:
            self._partial_busy = True  # GigaAM only: Qwen takes seconds for this and would hold up the dictation itself
            self._submit(self._dictation_partial, tail)

    def _dictation_partial(self, pcm: bytes) -> None:
        try:
            text = self._read(pcm)[0]
            report = getattr(self, "on_dictation_partial", None)
            if text and report is not None and self.dictating:
                report(text)
        except Exception:  # noqa: BLE001
            log.exception("live dictation text failed")
        finally:
            self._partial_busy = False

    def set_device(self, name: str | None) -> None:
        self.device_name = name or None
        self._switch.set()

    def shutdown(self) -> None:
        self._stop.set()  # first: the microphone loop must not hand the worker a phrase after it is shut down
        self._worker.shutdown(wait=False, cancel_futures=True)
        self._open.set()
        self._switch.set()

    @property
    def mic_open(self) -> bool:
        return self._open.is_set()

    # ----------------------------------------------------------- recognition

    def _read(self, pcm: bytes) -> tuple[str, dict]:
        """The phrase as the model writes it, and {word: Doubt} for its words that sound English-ish."""
        if len(pcm) < 4800 or (self._model is None and self._qwen is None):
            return "", {}
        audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        if self._qwen is not None:
            return self._qwen.transcribe(audio), {}
        if self._doubt is not None:
            try:
                asr = self._model.asr  # the model's own decoding, run by hand to keep the probabilities
                features = asr._preprocessor(audio[None, :], np.array([len(audio)], np.int64))
                logprobs, lengths = asr._encode(*features)
                ids, indices, scores = next(iter(asr._decoding(logprobs, lengths)))
                text = unmix_script(asr._decode_tokens(ids, indices, scores).text.strip())
                doubtful: dict = {}
                for word, doubt in self._doubt.doubtful(logprobs[0, : int(lengths[0])]).items():
                    word = unmix_script(word).lower()
                    if any("а" <= ch <= "я" or ch == "ё" for ch in word) and (word not in doubtful or doubt.gap < doubtful[word].gap):
                        doubtful[word] = doubt
                if doubtful and self.config.diagnostic:  # hearing check: the numbers, to tune the threshold on the real voice
                    log.info("doubtful: %s", "; ".join(f"{w} gap={d.gap:.2f} latin={d.latin!r}" for w, d in doubtful.items()))
                return text, doubtful
            except Exception:  # noqa: BLE001 - the model's plain reading below is always a valid answer
                log.exception("word check failed; reading without it")
                self._doubt = None
        return unmix_script(str(self._model.recognize(audio, sample_rate=RATE) or "").strip()), {}

    def _recognize(self, pcm: bytes) -> str:
        return self._read(pcm)[0]

    def _live_text(self, pcm: bytes, generation: int) -> None:
        try:
            text = self._recognize(pcm)
            if text and generation == self._generation:
                self.on_partial(text)
        except Exception:  # noqa: BLE001
            log.exception("live text failed")
        finally:
            self._partial_busy = False

    def _finished(self, pcm: bytes, serial: int | None = None, epoch: int | None = None, heard_at: float | None = None) -> None:
        if epoch is not None and epoch != self._epoch:
            log.info("dropped a phrase heard before the click or the sleep")
            return
        if heard_at is not None and time.monotonic() - heard_at > STALE_PHRASE_S:  # it waited too long: do not even spend the work
            log.info("dropped a phrase that waited %.0f s for its turn", time.monotonic() - heard_at)
            return
        kept = False  # an older phrase kept for her name: its start is already known to matter
        if serial is not None and serial < self._latest:  # a newer phrase is already waiting: this one is stale
            kept = self._calls_her_first(pcm)
            if not kept:
                log.info("dropped a phrase that waited behind a newer one")
                return
        started = time.perf_counter()
        try:
            if not kept and not self._worth_reading(pcm):
                return
            text, doubtful = self._read(pcm)
        except Exception:  # noqa: BLE001
            log.exception("recognition failed")
            return
        log.info("recognised %.1f s of audio in %.2f s", len(pcm) / (2 * RATE), time.perf_counter() - started)
        if epoch is not None and epoch != self._epoch:  # a click or a sleep came while it was being read (seconds on a processor)
            log.info("dropped a phrase that was read while the click or the sleep came")
            return
        if heard_at is not None and time.monotonic() - heard_at > STALE_PHRASE_S:
            # a command that comes back half a minute late runs when the user has moved on, and is worse than no answer
            log.info("dropped a phrase that was read %.0f s after it was spoken", time.monotonic() - heard_at)
            return
        if text and not (len(text) < 2 or set(text.split()) <= FILLER):
            self.on_final(text, self._second_reading(pcm, text, doubtful), doubtful)

    def _calls_her_first(self, pcm: bytes) -> bool:
        """A phrase is about to be dropped because a newer one waits behind it (hearing fell behind a video or a call).
        Before 2026-12-22 it went unread, and "Uzi, open YouTube" followed by more room talk was lost: 11 drops in one
        morning. Now its first RESCUE_HEAD_S are read (her name is always the first word) and a phrase that starts with
        her name is kept. Everything else is dropped as before; without the assistant's hook nothing changes."""
        calls_her = getattr(self, "calls_her", None)
        if calls_her is None:
            return False
        try:
            head, _ = self._read(pcm[: int(RESCUE_HEAD_S * RATE) * 2])
        except Exception:  # noqa: BLE001 - the drop it would have been anyway
            log.exception("reading the start of a waiting phrase failed")
            return False
        if not calls_her(head):
            return False
        log.info("a phrase that waited behind a newer one starts with her name: kept")
        return True

    def _worth_reading(self, pcm: bytes) -> bool:
        """Room sound (a video, a call, music with words) was read whole, seconds of processor per phrase, for nothing:
        she only wakes on her name as the FIRST word of a phrase (assistant._strip_wake). So a long phrase heard while
        she only waits for her name is read up to HEAD_S first; the whole of it only if that start could wake her.
        Anything inside a window she opened (listening, a follow-up, her question, a paused command) is read whole.
        Only for Qwen3-ASR (2-4 s a phrase on a processor); GigaAM reads a phrase in ~0.3 s and needs no shortcut."""
        wants_whole = getattr(self, "wants_whole", None)
        if getattr(self, "_qwen", None) is None or wants_whole is None or len(pcm) <= int(HEAD_FROM_S * RATE) * 2:
            return True
        started = time.perf_counter()
        head, _ = self._read(pcm[: int(HEAD_S * RATE) * 2])
        if wants_whole(head):
            return True
        log.info("room sound: read %.1f of %.1f s in %.2f s, not addressed to her", HEAD_S, len(pcm) / (2 * RATE),
                 time.perf_counter() - started)
        return False

    def _second_reading(self, pcm: bytes, text: str, doubtful: dict) -> str:
        """Whisper's reading of the phrase, only when GigaAM doubted some of its words: it writes English names in
        Latin letters ("Imagine Dragons") where GigaAM writes "имэджин драгонс". Costs ~2 s, so never for sure phrases."""
        from .doubt import GAP_DOUBTFUL

        words = {w.lower() for w in text.split()}
        doubted = any(w in words and d.gap < GAP_DOUBTFUL for w, d in doubtful.items())
        if self._english is None and (doubted or sounds_like_a_call(text)) and getattr(self, "_english_resting", False):
            log.info("second reader still waking up: GigaAM reads this phrase alone")
        if self._english is None or not (doubted or sounds_like_a_call(text)):
            return ""
        self._english_used = time.monotonic()
        started = time.perf_counter()
        try:
            audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
            config = self._english.get_generation_config()
            config.language, config.task = ("<|en|>" if i18n.en() else "<|ru|>"), "transcribe"
            config.initial_prompt = "" if i18n.en() else WHISPER_PROMPT
            second = str(self._english.generate(audio.tolist(), config).texts[0])
        except Exception:  # noqa: BLE001 - GigaAM's reading alone is always a valid answer
            log.exception("second reading failed")
            return ""
        if self.config.diagnostic:  # the words themselves are logged only while the hearing check is on
            log.info("second reading in %.1f s: gigaam=%r whisper=%r", time.perf_counter() - started, text, second)
        else:
            log.info("second reading in %.1f s", time.perf_counter() - started)
        return usable_second_reading(second, text)

    def _english_tick(self, speech: bool) -> None:
        """The second reader rests after stt.english_rest_min minutes unused (about 1 GB back) and comes back in the
        background as soon as speech starts again (docs/IDEAS_PLAN.md item 14). Called by the microphone loop."""
        rest = getattr(self.config, "english_rest_min", 15)
        if getattr(self, "_english", None) is not None:
            if rest > 0 and time.monotonic() - getattr(self, "_english_used", time.monotonic()) > rest * 60:
                self._english = None
                self._english_resting = True
                import gc

                gc.collect()
                log.info("second reader rests after %d min unused", rest)
        elif speech and getattr(self, "_english_resting", False) and not getattr(self, "_english_loading", False):
            self._english_resting = False
            log.info("second reader wakes up: speech heard")
            threading.Thread(target=self._load_english, name="dronedesk-whisper-load", daemon=True).start()

    def _load_english(self) -> None:
        folder = Path(self.config.english_model_path)
        if not self.config.english_pass or not (folder / "openvino_encoder_model.xml").exists():
            return
        self._english_loading = True
        try:
            self._load_english_now(folder)
        finally:
            self._english_loading = False

    def _load_english_now(self, folder: Path) -> None:
        try:
            import openvino_genai

            started = time.perf_counter()
            try:
                pipeline = openvino_genai.WhisperPipeline(str(folder), self.config.english_device)
                pipeline.generate([0.0] * 16000, language="<|ru|>", task="transcribe")  # the first call is slow
            except Exception:  # noqa: BLE001 - "GPU" here is an Intel one: a PC without it reads on the processor
                if self.config.english_device == "CPU":
                    raise
                log.info("no %s for the second reader, using the processor", self.config.english_device)
                pipeline = openvino_genai.WhisperPipeline(str(folder), "CPU")
                pipeline.generate([0.0] * 16000, language="<|ru|>", task="transcribe")
            if self._stop.is_set():
                return  # released meanwhile (input is text only now): not kept
            self._english = pipeline
            self._english_used = time.monotonic()
            log.info("second reader ready (%s) in %.0f s", self.config.english_device, time.perf_counter() - started)
        except Exception:  # noqa: BLE001 - optional: without it GigaAM reads alone
            log.exception("second reader unavailable")

    def qwen_language(self) -> str:
        """In English the recogniser is told so (an English phrase must not come out as Russian letters); in Russian it
        keeps the setting ("Russian", or "" = the model decides per phrase)."""
        return "English" if i18n.en() else self.config.qwen_language

    def set_language(self) -> None:
        """The language changed: the next phrase is read in it. Nothing to reload."""
        if self._qwen is not None:
            self._qwen.language = self.qwen_language()
            if i18n.en():
                self._qwen.hint = ""

    def load_models(self) -> None:
        if self.config.backend == "qwen":  # one model does everything: no GigaAM, no Whisper, no word check
            from .qwen_asr import HINT, QwenAsr

            started = time.perf_counter()
            self._qwen = QwenAsr(self.config.qwen_model_path, threads=max(1, self.config.qwen_threads),
                                 language=self.qwen_language(),
                                 hint=HINT if self.config.qwen_hint and not i18n.en() else "")
            self._qwen.transcribe(np.zeros(8000, np.float32) + 1e-4)  # the first call is slow
            log.info("Qwen3-ASR ready in %.0f s", time.perf_counter() - started)
            return
        import onnx_asr

        self._model = onnx_asr.load_model("gigaam-multilingual-ctc", self.config.model_path, quantization="int8",
                                          providers=["CPUExecutionProvider"])
        self._model.recognize(np.zeros(8000, np.float32) + 1e-4, sample_rate=RATE)  # the first call is slow
        try:
            from .doubt import WordDoubt

            asr = self._model.asr
            self._doubt = WordDoubt(asr._vocab, asr._blank_idx)
        except Exception:  # noqa: BLE001 - optional: without it nothing is ever respelled
            log.exception("word check unavailable")
        threading.Thread(target=self._load_english, name="dronedesk-whisper-load", daemon=True).start()

    def _drop_pending(self) -> None:
        self._generation += 1
        self._endpointer.reset()

    # ----------------------------------------------------------------- loop

    def run(self) -> None:
        try:
            self._run()
        except Exception as error:  # noqa: BLE001 - it used to end hearing silently; now the app starts a new listener
            log.exception("hearing stopped")
            crashed = not self._stop.is_set()
            self._stop.set()  # so its models leave memory below, before the new listener loads its own
            report = getattr(self, "on_crash", None)
            if crashed and report is not None:
                try:
                    report(f"{type(error).__name__}: {error}")
                except Exception:  # noqa: BLE001
                    log.exception("telling the app about hearing failed")
        finally:
            self._release()

    def _release(self) -> None:
        """Shut down (input switched to text only): the recogniser's models leave memory with this listener. Waits for the
        phrase being read, so nothing reads from a model that is gone."""
        if not self._stop.is_set():
            return
        self._worker.shutdown(wait=True, cancel_futures=True)
        self._qwen = self._model = self._english = self._doubt = None
        self._english_resting = False  # released (text only): it comes back with the models, not with speech
        log.info("speech recogniser released")

    def _run(self) -> None:
        try:
            import sounddevice as sd

            self.load_models()
        except Exception:  # noqa: BLE001
            log.exception("speech model failed to load")
            self.on_error("Не удалось загрузить модель распознавания речи.")
            return
        log.info("speech model ready")
        if self._stop.is_set():
            return  # shut down while loading (text only was chosen meanwhile): not ready for anyone
        self.on_ready()

        while not self._stop.is_set():
            self._open.wait()
            if self._stop.is_set():
                return
            self._switch.clear()
            blocks: queue.Queue[bytes] = queue.Queue(maxsize=100)

            def callback(indata, _frames, _time, _status):
                try:
                    blocks.put_nowait(bytes(indata))
                except queue.Full:
                    pass

            device = self._resolve_device(sd)
            try:
                stream = sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1,
                                           callback=callback, device=device)
            except Exception as error:  # noqa: BLE001
                if device is not None:
                    log.warning("microphone %r failed (%s); using the default", self.device_name, error)
                    self.device_name = None
                    continue
                log.warning("no microphone: %s", error)
                if not self._mic_reported:  # once: it keeps trying every few seconds, and that must not be a stream of errors
                    self._mic_reported = True
                    self.on_error("Микрофон недоступен. Появится, снова начну слушать.")
                time.sleep(3)
                continue
            self._mic_reported = False
            try:
                info = sd.query_devices(device if device is not None else sd.default.device[0])
                self.active_device = info["name"]
            except Exception:  # noqa: BLE001
                self.active_device = ""
            log.info("microphone open: %s", self.active_device)
            with stream:
                self._pump(blocks)
            self.on_level(0.0)
            log.info("microphone closed")

    def _resolve_device(self, sd) -> int | None:
        if not self.device_name:
            return None
        for index, device in enumerate(sd.query_devices()):
            if device["name"] == self.device_name and device["max_input_channels"] > 0:
                return index
        return None

    def _pump(self, blocks: queue.Queue[bytes]) -> None:
        gate = NoiseGate(self.config.sensitivity)
        deaf_switch = DeafSwitch()
        last_audio = time.monotonic()
        next_partial = 0.0
        while self._open.is_set() and not self._switch.is_set() and not self._stop.is_set():
            try:
                data = blocks.get(timeout=0.5)
            except queue.Empty:
                if time.monotonic() - last_audio > 3:  # device vanished (sleep, unplugged): reopen
                    log.info("microphone stopped delivering audio; reopening")
                    return
                continue
            last_audio = time.monotonic()
            if self._reset.is_set():
                self._reset.clear()
                self._drop_pending()
            deaf = bool(self.deaf_source and self.deaf_source())
            data, edge = deaf_switch.process(data, deaf)
            if edge:
                self._drop_pending()
            samples = np.frombuffer(data, np.int16).astype(np.float32) / 32768.0
            level = float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0
            self.on_level(min(1.0, level * 6))
            if getattr(self, "_dictation", None) is not None:  # dictating: every block is kept, none is a command
                self._dictation_block(data)
                continue
            if deaf:
                continue
            self._endpointer.max_blocks = phrase_blocks(self.config.max_phrase_s)  # a change in the settings applies at once
            event = self._endpointer.feed(data, gate.update(level))
            now = time.monotonic()
            self._english_tick(event == "start")
            if event == "start":
                next_partial = now + PARTIAL_EVERY
            elif event == "long":
                # No pause within stt.max_phrase_s: noise around the voice, or a sound that goes on. Either way it is read:
                # her name or a command may be in it.
                self._generation += 1
                pcm = self._endpointer.take()
                listening = bool(self.listening_source and self.listening_source())
                if not listening:
                    # Not spoken to: the sound is probably the room (music, a video). Its level becomes the room's, so that
                    # it doesn't start a new phrase every few seconds; a voice over it still does.
                    gate.absorb(sustained_level(pcm))
                log.info("cut a %.0f s phrase with no pause (%s); reading it", len(pcm) / (2 * RATE),
                         "listening" if listening else "waiting")
                self._latest += 1
                self._submit(self._finished, pcm, self._latest, self._epoch, now)
            elif event in ("end", "drop"):
                self._generation += 1  # live-text jobs for this phrase are now out of date
                pcm = self._endpointer.take()
                if event == "end":
                    seconds = len(pcm) / (2 * RATE)
                    if self._qwen is not None and seconds > MAX_COMMAND_S:
                        # a command is short; a long stretch is a video, music or a conversation in the room, and
                        # reading it would hold up the next real command for seconds
                        log.info("skipped a %.0f s stretch of sound (not a command)", seconds)
                    else:
                        self._latest += 1
                        self._submit(self._finished, pcm, self._latest, self._epoch, now)
            elif self._endpointer.active and now >= next_partial and not self._partial_busy and self._qwen is None:  # too slow for live text
                self._partial_busy = True
                next_partial = now + PARTIAL_EVERY
                self._submit(self._live_text, self._endpointer.snapshot(), self._generation)

    def _submit(self, *job) -> None:
        if self._stop.is_set():
            return
        try:
            self._worker.submit(*job)
        except RuntimeError:  # shut down between the check and the call: the app is closing
            pass
