"""Speech synthesis: exactly the configured voice, or nothing.

Two voices exist and the setting names one of them: "piper" (the Piper model alone) or "rvc"
(Piper speaks, then an RVC model re-voices it, see rvc_client.py). Neither ever stands in for
the other when something fails; a failure is reported and DroneDesk stays silent.

NORI 1's "wrong voice" came from a fallback chain that quietly swapped in a
Windows SAPI voice or a cloud voice when the chosen one failed. Here there is
one backend and one model file from settings. If that model is missing the
Speaker refuses to start and says so in Russian; it never reaches for
another voice. (VoiceConfig.allow_fallback exists only to make that refusal
explicit - setting it changes nothing, because no fallback is implemented.)

The model is loaded once and kept (measured: ~300 ms to synthesise a typical
reply, vs ~4.2 s when piper.exe reloads the model per utterance), and audio
starts playing as soon as Piper finishes the first sentence.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
from pathlib import Path
from typing import Callable

import numpy as np

from .. import i18n
from ..config import APP_DIR, VoiceConfig, data_dir
from .rvc_client import OUT_RATE as RVC_RATE
from .rvc_client import RvcClient, RvcError
from .xtts_client import OUT_RATE as XTTS_RATE
from .xtts_client import XttsClient, XttsError, split_for_voice

START_GATE_TIMEOUT_S = 90.0  # the voice model waits this long for hearing to be ready, then loads anyway

log = logging.getLogger("dronedesk.tts")

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def en_line_key(text: str) -> str:
    """The name an English line is stored under in models/voices/<id>/lines_en/ (scripts/prerender_en_*.py write them)."""
    import hashlib

    return hashlib.sha1(f"{re.sub(r'\s+', ' ', text).strip()}|en|1.00".encode("utf-8")).hexdigest()


def ru_line_key(text: str) -> str:
    """The name a Russian line is stored under in models/voices/<id>/lines_ru/ (qwen-tts/run_ru_all.sh renders them)."""
    import hashlib

    return hashlib.sha1(f"{re.sub(r'\s+', ' ', text).strip()}|ru|1.00".encode("utf-8")).hexdigest()


def ready_line(folder: Path | None, text: str) -> np.ndarray | None:
    """A line rendered ahead of time (her real voice, then her RVC model), as float32 at RVC_RATE; None when there is none.
    The folder says the language: lines_ru holds Russian lines (Qwen3-TTS in her tone + her RVC model), anything else the
    English ones (Chatterbox). Only finished files count: the renderer writes <key>.part and renames it when it is done."""
    if folder is None:
        return None
    key = ru_line_key(text) if folder.name == "lines_ru" else en_line_key(text)
    path = folder / f"{key}.wav"
    if not path.is_file():
        return None
    import wave

    try:
        with wave.open(str(path)) as w:
            if w.getframerate() != RVC_RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
                return None
            return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    except (OSError, EOFError, wave.Error):
        return None


CHARS_PER_SECOND = 14.0  # how fast XTTS-v2 reads Russian, measured: for telling how long a sentence will be


class VoiceError(Exception):
    """Carries a Russian, user-facing message."""


def base_model(config: VoiceConfig) -> str:
    """The Piper voice that speaks (alone, or under the drone's RVC model): the Russian one, or the English one."""
    return config.model_path_en if i18n.en() else config.model_path


def backend_of(config: VoiceConfig) -> str:
    """The backend in use. XTTS has Russian voices only (models/voices/<id>/ref.wav are Russian): in English the drones'
    own English RVC models speak instead (models/rvc/en/<id>), never XTTS with a Russian accent."""
    return "rvc" if config.backend == "xtts" and i18n.en() else config.backend


def check_voice(config: VoiceConfig, rvc_dir: str | None = None) -> None:
    """`rvc_dir`: the model folder in use (the active character's); the settings' own folder when not given."""
    if config.backend not in ("piper", "rvc", "xtts"):
        raise VoiceError(f"Синтезатор «{config.backend}» не поддерживается. Есть Piper, RVC и XTTS.")
    model = Path(base_model(config))
    if not model.is_file():
        raise VoiceError(f"Голос не найден: {model.name}. Установите голосовую модель (см. README).")
    if not Path(str(model) + ".json").is_file():
        raise VoiceError(f"Нет файла настроек голоса: {model.name}.json.")
    if backend_of(config) == "xtts":
        if not Path(config.xtts_python).is_file():
            raise VoiceError("Нет окружения для голосов XTTS (.venv-xtts). См. раздел «Голоса дронов» в README.")
        if not (Path(config.xtts_model_dir) / "model.pth").is_file():
            raise VoiceError("Не найдена модель XTTS-v2 (models/xtts/model.pth). См. раздел «Голоса дронов» в README.")
    if backend_of(config) == "rvc":
        folder = Path(rvc_dir or config.rvc_model_dir)
        if not any(folder.glob("*.pth")):
            raise VoiceError(f"Не найдена модель голоса (.pth) в {folder}.")
        if not Path(config.rvc_python).is_file():
            raise VoiceError("Нет окружения для голоса дрона (.venv-rvc). См. раздел «Голоса дронов» в README.")
        shared = folder.parent.parent if folder.parent.name == "en" else folder.parent  # models/rvc holds them for both
        for needed in (shared / "rmvpe.pt", shared / "hubert_base" / "model.safetensors"):
            if not needed.is_file():
                raise VoiceError(f"Не хватает файла {needed.name} для голоса дрона (папка models/rvc).")


def clean_for_speech(text: str) -> str:
    """Remove what should never be read aloud: markup, code, links, raw JSON."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[*_#`>\[\]{}|]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def silence(seconds: float, rate: int) -> np.ndarray:
    """A pause of this length at this sample rate (float32 zeros: nothing to click or distort)."""
    return np.zeros(max(0, int(seconds * rate)), dtype=np.float32)


DRAIN_STALL_S = 1.5  # the buffer not getting shorter for this long means the device is gone


class Speaker:
    """Owns the voice and the audio output. say() never blocks the caller."""

    _closed = False  # close() was called: the worker thread ends

    def __init__(self, config: VoiceConfig, on_level: Callable[[float], None] | None = None,
                 on_start: Callable[[], None] | None = None, on_end: Callable[[bool], None] | None = None,
                 on_problem: Callable[[str], None] | None = None, rvc: RvcClient | None = None) -> None:
        check_voice(config)
        self.config = config
        self.on_problem = on_problem or (lambda _text: None)
        self._rvc = rvc
        # The voice of the active character: her model folder and pitch (None: she has no model, so the Piper voice
        # itself speaks). config.backend stays the user's switch "re-voice with RVC" on or off.
        self._active_dir: str | None = config.rvc_model_dir
        self._active_pitch = config.rvc_pitch
        self._xtts: XttsClient | None = None
        self._xtts_voice: str | None = None  # the active drone's folder under models/voices; None: she has none, Piper speaks
        self._xtts_pace = 2.0  # seconds of work per second of speech, measured as she goes (the start is this laptop's figure)
        self._voice_lock = threading.Lock()
        self._swaps = 0  # model changes under way: speech waits for all of them
        self._swap_failed = False
        self._warming = False  # a resting XTTS model is being loaded again
        self._resting = False  # the XTTS model was unloaded (`rest`) and is not back yet
        self._stream_rate = 0
        self.on_level = on_level or (lambda _l: None)
        self.on_start = on_start or (lambda: None)
        self.on_end = on_end or (lambda _completed: None)
        self._voice = None
        self._ready = threading.Event()
        self._requests: queue.Queue[tuple[int, str, tuple[float, float], bool]] = queue.Queue(maxsize=32)  # a long answer is many sentences
        # The active drone's delivery: (speed factor on top of config.speed, seconds of silence between sentences). Set by
        # the assistant before each reply (reactions.Reactions.delivery); a phrase keeps the delivery it was queued with.
        self._delivery: tuple[float, float] = (1.0, 0.0)
        self._generation = 0
        self._lock = threading.Lock()
        self._stream = None
        self._buffer = np.zeros(0, dtype=np.float32)
        self._buffer_lock = threading.Lock()
        self._speaking = False
        self._taking = False  # a phrase has left the queue but is not playing yet (the audio output is opening, a model loading)
        self.current_text = ""
        self.start_gate: threading.Event | None = None  # set by the app: the voice model loads after hearing is ready
        threading.Thread(target=self._worker, name="dronedesk-tts", daemon=True).start()

    # ----------------------------------------------------------- lifecycle

    def load(self) -> None:
        """Blocking model load + warm-up synthesis (the first synthesis is ~10x slower)."""
        from piper import PiperVoice

        self._base_path = base_model(self.config)
        self._voice = PiperVoice.load(self._base_path)
        list(self._voice.synthesize("Hello." if i18n.en() else "Привет."))
        if self._rvc_wanted():
            self._start_rvc()
        if self._xtts_wanted():
            # Half a minute and more. Meanwhile what is rendered ahead of time plays at once, the rest waits for the model.
            threading.Thread(target=self._start_xtts_quietly, name="dronedesk-xtts-load", daemon=True).start()
        self._ready.set()
        log.info("voice ready: %s (%s) @ %d Hz", Path(self._base_path).name,
                 f"xtts {Path(self._xtts_voice).name}" if self._xtts_wanted() else
                 f"rvc {Path(self._active_dir).name}" if self._rvc_wanted() else "piper",
                 XTTS_RATE if self._xtts_wanted() else RVC_RATE if self._rvc_wanted() else self._voice.config.sample_rate)

    def _rvc_wanted(self) -> bool:
        """Re-voicing is on and the active character has a model."""
        return backend_of(self.config) == "rvc" and self._active_dir is not None

    def _xtts_wanted(self) -> bool:
        """XTTS is on and the active character has a voice for it."""
        return backend_of(self.config) == "xtts" and self._xtts_voice is not None

    def _start_xtts(self) -> None:
        with self._voice_lock:  # the start of the program and a change of drone may come here together
            if self._xtts is None:
                logs = data_dir() / "logs"
                logs.mkdir(exist_ok=True)
                self._xtts = XttsClient(self.config.xtts_python, self.config.xtts_model_dir,
                                        str(APP_DIR / "scripts" / "xtts_worker.py"), self.config.xtts_threads,
                                        self.config.xtts_temperature, data_dir() / "voice-cache-xtts", logs / "xtts.log",
                                        device=self.config.device)
            client, voice = self._xtts, self._xtts_voice
        client.start()
        if voice:
            client.load_voice(voice)
        self._resting = False

    def _start_xtts_quietly(self) -> None:
        # The voice model and the recogniser both load for tens of seconds on the same four cores; together the voice took
        # ~100 s instead of ~20 s and the recogniser was slow too. The app sets this gate when hearing is ready.
        gate = self.start_gate
        if gate is not None and not gate.wait(START_GATE_TIMEOUT_S):
            log.warning("recogniser not ready after %.0f s; loading the voice anyway", START_GATE_TIMEOUT_S)
        try:
            self._start_xtts()
        except XttsError as error:
            log.error("voice model failed: %s", error)
            self.on_problem(str(error))

    def rest(self) -> bool:
        """Called now and then by the application: the XTTS model leaves memory after `xtts_rest_min` silent minutes. It takes
        half a minute to come back (measured: 34 s). Until then only phrases stored on disk are said; a new one is left to the
        bubble: waiting for it would keep her "speaking", and so deaf, all that time."""
        minutes = self.config.xtts_rest_min
        if self._xtts is None or minutes <= 0 or self.busy or self._swaps:
            return False
        self._resting = self._xtts.rest(minutes * 60) or self._resting
        return self._resting

    def warm_up(self) -> None:
        """She was called, or a timer is about to ring: a resting voice comes back now, in the background."""
        if not self._xtts_wanted() or self._xtts is None or not self._resting or self._warming:
            return
        self._warming = True

        def go() -> None:
            try:
                self._start_xtts()
            except XttsError as error:
                log.error("voice model failed: %s", error)  # said to the user by the phrase that needs it
            finally:
                self._warming = False

        threading.Thread(target=go, name="dronedesk-xtts-warm", daemon=True).start()

    def _start_rvc(self) -> None:
        if self._rvc is None:
            logs = data_dir() / "logs"
            logs.mkdir(exist_ok=True)
            self._rvc = RvcClient(self.config.rvc_python, self._active_dir, str(APP_DIR),
                                  self._active_pitch, self.config.rvc_threads, data_dir() / "voice-cache",
                                  logs / "rvc.log", device=self.config.device)
        self._rvc.start()

    def use_voice(self, folder: str | None, pitch: int = 0, xtts_voice: str | None = None) -> None:
        """Follow the active character: her RVC model folder (None: no model, the Piper voice itself) and pitch, and her
        XTTS voice folder.

        Returns at once. Speech queued from now on waits until the new voice is loaded (a few seconds, the converter
        keeps its libraries); it never comes out in the previous character's voice or in a stand-in."""
        folder = str(folder) if folder else None
        xtts_voice = str(xtts_voice) if xtts_voice else None
        with self._voice_lock:
            if (folder == self._active_dir and pitch == self._active_pitch and xtts_voice == self._xtts_voice
                    and not self._swap_failed):
                return
            self._active_dir, self._active_pitch, self._xtts_voice = folder, pitch, xtts_voice
            if folder:
                self.config.rvc_model_dir, self.config.rvc_pitch = folder, pitch  # the saved settings name the voice in use
            if self._voice is None or self.config.backend == "piper":
                return  # nothing loaded yet, or the plain voice is on: the next start or switch-on uses these
            self._swaps += 1
            self._ready.clear()
        self.stop()  # what is being said is in the other voice
        threading.Thread(target=self._swap_voice, name="dronedesk-voice-swap", daemon=True).start()

    def _swap_voice(self) -> None:
        try:
            with self._voice_lock:
                folder, pitch = self._active_dir, self._active_pitch
            if backend_of(self.config) == "xtts":
                check_voice(self.config)
                if self._xtts_voice is not None:
                    self._start_xtts()
                self._swap_failed = False
            elif folder is not None:
                check_voice(self.config, folder)
            if backend_of(self.config) == "xtts":
                pass
            elif folder is None:
                if self._rvc is not None:
                    self._rvc.close()
                    self._rvc = None
            elif self._rvc is None:
                self._start_rvc()
            else:
                self._rvc.load_model(folder, pitch)
            self._swap_failed = False
        except (VoiceError, RvcError, XttsError) as error:
            self._swap_failed = True
            if self._rvc is not None:
                self._rvc.close()
                self._rvc = None
            log.error("voice change failed: %s", error)
            self.on_problem(str(error))
        finally:
            with self._voice_lock:
                self._swaps -= 1
                if self._swaps == 0 and not self._swap_failed:
                    self._ready.set()  # on a failure it stays cleared: no other voice is put in its place

    def use_backend(self, name: str) -> None:
        """Switch between "piper", "rvc" and "xtts" while running. Blocking when it has to load a model."""
        if name == self.config.backend and (not self._rvc_wanted() or (self._rvc and self._rvc.alive)) and (
                not self._xtts_wanted() or (self._xtts and self._xtts.alive)):
            return
        self.stop()
        self._ready.clear()
        self.config.backend = name
        try:
            check_voice(self.config, self._active_dir)
            if self._rvc_wanted():
                self._start_rvc()
            elif self._rvc is not None:
                self._rvc.close()
                self._rvc = None
            if self._xtts_wanted():
                self._start_xtts()
            elif self._xtts is not None:
                self._xtts.close()  # 2-3 GB of memory that nothing uses now
                self._xtts = None
        except (VoiceError, RvcError, XttsError) as error:
            log.error("voice switch to %s failed: %s", name, error)
            self.on_problem(str(error))
            return  # stays not-ready: no other voice is put in its place
        self._ready.set()

    def set_language(self) -> None:
        """The language changed (i18n): the Piper voice under her words changes with it (the drone's model is the app's
        to change, use_voice). Blocking for a second or two; nothing is said meanwhile, and never in the other language."""
        path = base_model(self.config)
        if self._voice is None or path == getattr(self, "_base_path", ""):
            return
        from piper import PiperVoice

        self.stop()
        self._ready.clear()
        try:
            voice = PiperVoice.load(path)
            list(voice.synthesize("Hello." if i18n.en() else "Привет."))
            self._voice, self._base_path = voice, path
            # the drone's model of this language follows from the app (use_voice); what the other language used goes
            if backend_of(self.config) != "rvc" and self._rvc is not None:
                self._rvc.close()
                self._rvc = None
            if backend_of(self.config) != "xtts" and self._xtts is not None:
                self._xtts.close()  # 2-3 GB of memory that nothing uses now
                self._xtts = None
        except Exception as error:  # noqa: BLE001 - a missing or broken voice file: said, and she stays silent
            log.error("voice for %s failed: %s", i18n.lang(), error)
            self.on_problem(f"Голос не загрузился: {Path(path).name}.")
            return
        self._ready.set()

    @property
    def ready(self) -> bool:
        return self._ready.is_set()

    @property
    def speaking(self) -> bool:
        return self._speaking

    @property
    def busy(self) -> bool:
        """Speaking now, or something is queued or still sitting in the audio buffer."""
        return self._speaking or self._taking or not self._requests.empty() or self._pending_samples() > 0

    # -------------------------------------------------------------- public

    def _stored(self, text: str, pace: float) -> bool:
        """Would this be said without the model: every sentence of it is on disk?"""
        folder = self._ready_folder()
        speed = round(max(0.5, min(2.0, self.config.speed * pace)), 2)
        return ready_line(folder, text) is not None or all(
            ready_line(folder, s) is not None or self._xtts.has(s, self._xtts_voice, speed) for s in split_for_voice(text))

    def say_late(self, text: str, append: bool = False) -> None:
        """A timer or an alarm: said even when the voice model has to be loaded for it first."""
        self.say(text, append, late=True)

    def say(self, text: str, append: bool = False, late: bool = False) -> None:
        """Speak. By default this replaces whatever was being said - a newer reply makes the
        old one obsolete. append=True queues behind it instead (the next streamed sentence)."""
        text = clean_for_speech(text)
        if not text:
            return
        with self._lock:
            if not append:
                self._generation += 1
            generation = self._generation
        if not append:
            self._clear_audio()
        try:
            self._requests.put_nowait((generation, text, self._delivery, late))
        except queue.Full:
            log.warning("speech queue full, dropped %d characters", len(text))  # never the words: the log keeps none

    def set_delivery(self, speed: float = 1.0, pause: float = 0.0) -> None:
        """Her pace for what is said next: speed within 0.9-1.1 of the user's setting (beyond that one voice model starts to
        sound processed), and a pause between sentences (plain silence: no pitch or time stretching, no artefacts)."""
        self._delivery = (max(0.9, min(1.1, float(speed))), max(0.0, min(0.8, float(pause))))

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
        self._clear_audio()
        if self._xtts is not None:
            self._xtts.cancel()

    # ------------------------------------------------------------ internals

    def _clear_audio(self) -> None:
        with self._buffer_lock:
            self._buffer = np.zeros(0, dtype=np.float32)

    def _ensure_stream(self, rate: int) -> None:
        if self._stream is not None and self._stream_rate == rate:
            return
        if self._stream is not None:  # the two voices play at different rates
            self._stream.stop()
            self._stream.close()
            self._stream = None
        self._stream_rate = rate
        import sounddevice as sd

        def callback(outdata, frames, _time, _status):
            with self._buffer_lock:
                chunk = self._buffer[:frames]
                self._buffer = self._buffer[frames:]
            out = np.zeros(frames, dtype=np.float32)
            out[: len(chunk)] = chunk
            outdata[:, 0] = out
            self.on_level(float(np.sqrt(np.mean(out * out))) * 4 if len(chunk) else 0.0)

        self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", callback=callback,
                                       blocksize=1024, latency="low")
        self._stream.start()

    def _drop_stream(self) -> None:
        """Let go of the output stream, whatever state it is in; the next phrase opens a new one."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
            stream.close()
        except Exception:  # noqa: BLE001 - a device that vanished may refuse even to be closed
            log.info("the old sound stream did not close cleanly")

    def _pending_samples(self) -> int:
        with self._buffer_lock:
            return len(self._buffer)

    def _worker(self) -> None:
        import time

        while True:
            request = self._requests.get()
            if request is None or self._closed:
                return  # close(): the thread ends with the speaker
            generation, text, (pace, pause), late = request
            self._taking = True
            if not self._ready.wait(timeout=300):  # a model on a processor can take minutes on a cold start
                log.error("voice never became ready; dropping a phrase")
                self._taking = False
                continue
            if generation != self._generation:
                self._taking = False
                continue
            voice = self._voice
            if self._resting and not late and self._xtts_wanted() and self._xtts is not None and not self._stored(text, pace):
                log.info("the voice is still resting: a new phrase is only shown")
                self.warm_up()
                self._taking = False
                self.on_end(False)
                continue
            if self._xtts_wanted() and (self._xtts is None or (self._resting and late)):
                try:
                    self._start_xtts()
                except XttsError as error:
                    log.error("voice model failed: %s", error)
                    self.on_problem(str(error))
                    self._taking = False
                    self.on_end(False)
                    continue
            xtts = self._xtts if self._xtts_wanted() else None
            rvc = self._rvc if self._rvc_wanted() else None
            rate = XTTS_RATE if xtts is not None else RVC_RATE if rvc is not None else voice.config.sample_rate
            try:
                self._ensure_stream(rate)
            except Exception:  # noqa: BLE001
                log.exception("audio output unavailable")
                self._taking = False
                self.on_end(False)
                continue
            from piper import SynthesisConfig

            syn = SynthesisConfig(length_scale=1.0 / max(0.5, min(2.0, self.config.speed * pace)),
                                  volume=max(0.0, min(1.0, self.config.volume)))
            self.current_text = text
            self._speaking = True
            self._taking = False
            self.on_start()
            completed = True
            try:
                if xtts is not None:
                    completed = self._say_xtts(xtts, text, generation, pace, pause)
                    chunks = ()
                else:
                    chunks = self._pieces(voice, text, syn, rvc)
                # One chunk per sentence: the first sentence plays while the rest is synthesised.
                for index, (ready, chunk) in enumerate(chunks):
                    if generation != self._generation:
                        completed = False
                        break
                    if ready is not None:  # rendered ahead of time: no Piper, no conversion
                        samples = ready * max(0.0, min(1.0, self.config.volume))
                    else:
                        samples = np.asarray(chunk.audio_float_array, dtype=np.float32)
                    if ready is None and rvc is not None:
                        samples = rvc.convert(samples, chunk.sample_rate)  # may take a couple of seconds
                        if generation != self._generation:
                            completed = False
                            break
                    if index and pause:
                        samples = np.concatenate([silence(pause, rate), samples])  # her pause between two sentences
                    with self._buffer_lock:
                        self._buffer = np.concatenate([self._buffer, samples])
                # Wait for the audio to drain only when nothing else is queued. Waiting after every
                # sentence (as before) meant the next one was synthesised - and with the RVC voice
                # converted, 1-2 s - only after this one had finished playing: a pause at every full stop.
                left, stalled_since = self._pending_samples(), None
                while completed and self._pending_samples() > 0 and self._requests.empty():
                    if generation != self._generation or self._closed:
                        completed = False
                        break
                    pending = self._pending_samples()
                    if pending < left:
                        left, stalled_since = pending, None
                    elif stalled_since is None:
                        stalled_since = time.monotonic()
                    elif time.monotonic() - stalled_since > DRAIN_STALL_S:
                        # The device stopped taking sound (headphones pulled out, Bluetooth gone): waiting for it would
                        # keep her "speaking", and so deaf, for ever. Drop what is left and open the device again next time.
                        log.warning("the sound device stopped taking audio; it is reopened for the next phrase")
                        self._drop_stream()
                        self._clear_audio()
                        completed = False
                        break
                    time.sleep(0.02)
            except (RvcError, XttsError) as error:  # no fallback: report it and stay silent
                log.error("voice conversion failed: %s", error)
                self.on_problem(str(error))
                completed = False
            except Exception:  # noqa: BLE001 - a broken sentence must not kill the voice
                log.exception("synthesis failed")
                completed = False
            finally:
                self._speaking = False
                self.current_text = ""
                self.on_level(0.0)
                self.on_end(completed)

    def _ready_folder(self) -> Path | None:
        """Where the active drone's English lines rendered ahead of time are: models/voices/<id>/lines_en, for the English
        RVC voice only (the folder of her model is models/rvc/en/<id>)."""
        source = self._active_dir or self._xtts_voice  # the RVC model folder, or (XTTS) her voice
        if source is None:
            return None
        from ..config import MODELS_DIR

        drone = Path(source)
        drone = drone.parent if drone.suffix else drone
        folder = MODELS_DIR / "voices" / drone.name / ("lines_en" if i18n.en() else "lines_ru")
        return folder if folder.is_dir() else None

    def _pieces(self, voice, text: str, syn, rvc):
        """(ready audio, None) or (None, Piper chunk), one per sentence. A reply, or a sentence of it, that the drone has on
        disk comes from there; the rest is synthesised as before."""
        folder = self._ready_folder() if rvc is not None else None
        whole = ready_line(folder, text)
        if folder is None or whole is not None:
            if whole is not None:
                yield whole, None
                return
            for chunk in voice.synthesize(text, syn_config=syn):
                yield None, chunk
            return
        for sentence in _SENTENCE_END.split(text.strip()):
            ready = ready_line(folder, sentence)
            if ready is not None:
                yield ready, None
            elif sentence.strip():
                for chunk in voice.synthesize(sentence, syn_config=syn):
                    yield None, chunk

    def _say_xtts(self, xtts: XttsClient, text: str, generation: int, pace: float = 1.0, pause: float = 0.0) -> bool:
        """Sentence by sentence into the audio buffer. False when it was cut off.

        On a processor the model makes speech about half as fast as it is spoken, so a sentence started at its first chunk
        would stutter. It starts when enough of it is ready for the rest to arrive in time (`_lead_seconds`)."""
        import time

        volume = max(0.0, min(1.0, self.config.volume))
        speed = round(max(0.5, min(2.0, self.config.speed * pace)), 2)
        folder = self._ready_folder()  # lines rendered ahead of time (lines_ru / lines_en), if she has any
        whole = ready_line(folder, text)
        if whole is not None:
            self._append_audio(whole * volume)
            return True
        for number, sentence in enumerate(split_for_voice(text)):
            if number and pause:
                self._append_audio(silence(pause, XTTS_RATE))  # her pause between two sentences
            ready = ready_line(folder, sentence)
            if ready is not None:
                self._append_audio(ready * volume)
                continue
            stream = xtts.speak(sentence, self._xtts_voice, speed)
            started = time.perf_counter()
            held: list[np.ndarray] = []
            made = 0.0
            flowing = False
            try:
                for samples in stream:
                    if generation != self._generation:
                        return False
                    samples = samples * volume
                    made += len(samples) / XTTS_RATE
                    if flowing:
                        self._append_audio(samples)
                        continue
                    held.append(samples)
                    if made + self._pending_samples() / XTTS_RATE >= self._lead_seconds(sentence, speed):
                        flowing = True
                        self._append_audio(np.concatenate(held))
                        held = []
            finally:
                stream.close()  # a phrase left unfinished is read away by the client, or it would answer the next one
            if held:
                if generation != self._generation:
                    return False
                self._append_audio(np.concatenate(held))
            spent = time.perf_counter() - started
            if spent > 0.3 and made > 0:  # it was synthesised, not read from disk: this is the speed of this machine now
                self._xtts_pace = 0.7 * self._xtts_pace + 0.3 * min(4.0, spent / made)  # at most 4: the first phrase may include the model's loading
        return True

    def _lead_seconds(self, sentence: str, speed: float) -> float:
        """How much of a sentence must be ready before it starts: with pace p (seconds of work per second of speech) and a
        length of L, the rest takes (L - lead) * p to make, and that must fit into L - ... the playing time of what is left."""
        length = len(sentence) / (CHARS_PER_SECOND * speed)
        pace = max(0.0, self._xtts_pace)
        if pace <= 1.0:
            return 0.0
        return min(length, length * (1 - 1 / pace) * 1.1)

    def _append_audio(self, samples: np.ndarray) -> None:
        with self._buffer_lock:
            self._buffer = np.concatenate([self._buffer, samples])

    def close(self) -> None:
        self._closed = True
        self.stop()
        try:
            self._requests.put_nowait(None)  # wakes the worker so that it ends
        except queue.Full:
            pass  # it is busy: it sees `_closed` at its next step
        if self._xtts is not None:
            self._xtts.close()
        if self._rvc is not None:
            self._rvc.close()
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
