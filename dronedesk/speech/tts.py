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

import gc
import logging
import queue
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from .. import i18n
from ..config import APP_DIR, VoiceConfig, data_dir
from .rvc_client import OUT_RATE as RVC_RATE
from .rvc_client import RvcClient, RvcError
from .xtts_client import OUT_RATE as XTTS_RATE
from .xtts_client import XttsClient, XttsError, split_for_voice
from . import chatterbox_client as cbx

START_GATE_TIMEOUT_S = 90.0  # the voice model waits this long for hearing to be ready, then loads anyway

log = logging.getLogger("dronedesk.tts")

CBX_WAIT_S = 60.0  # with no RVC to fall back on (chatterbox_rvc off), a phrase waits this long for Chatterbox to load
WAKE_TO_SOUND_S = 120.0  # a first sound later than this after her name is not an answer to it (nothing logged)
SLOW_REPLY_S = 8.0  # a live reply not speaking by then is slow (tiers.SLOW_REPLY_S): it goes through Piper and RVC
FIRST_PIECE_CHARS = 28  # EXPERIMENT (Chatterbox): the first piece of a reply, short so she starts sooner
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


@dataclass
class _Recorded:
    """A request of say_recorded: the words (for the log and the mouth) and the audio from the drone's folder."""
    text: str
    audio: np.ndarray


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

    _off = False  # unload() sets it per object; the class default keeps objects made without __init__ (tests) working

    def __init__(self, config: VoiceConfig, on_level: Callable[[float], None] | None = None,
                 on_start: Callable[[], None] | None = None, on_end: Callable[[bool], None] | None = None,
                 on_problem: Callable[[str], None] | None = None, rvc: RvcClient | None = None,
                 on_slow: Callable[[], None] | None = None) -> None:
        check_voice(config)
        self.config = config
        self.on_slow = on_slow or (lambda: None)  # several live replies were slow to start: the app suggests a lighter tier
        self._slow_replies: list[bool] = []  # the last few live replies: slow to start or not
        self._reply_slow = False  # this reply went the fast way because the live model was too slow
        self.on_problem = on_problem or (lambda _text: None)
        self._rvc = rvc
        # The voice of the active character: her model folder and pitch (None: she has no model, so the Piper voice
        # itself speaks). config.backend stays the user's switch "re-voice with RVC" on or off.
        self._active_dir: str | None = config.rvc_model_dir
        self._active_pitch = config.rvc_pitch
        self._xtts: XttsClient | None = None
        self._xtts_voice: str | None = None  # the active drone's folder under models/voices; None: she has none, Piper speaks
        self._cbx: cbx.ChatterboxClient | None = None  # EXPERIMENT: the live Chatterbox voice (config.chatterbox)
        self._cbx_loading = False  # a background start of Chatterbox is under way
        self._off = False  # unload(): answers are text only, every voice model is out of memory until load() again
        self.emotion = "neutral"  # her mood for the next phrase, set by the assistant (reactions.Reactions.emotion)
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
        # Set while no start of the RVC worker is under way. load() starts it in the background: recorded lines play at
        # once, a phrase that needs converting waits on this.
        self._rvc_settled = threading.Event()
        self._rvc_settled.set()
        self._rvc_make = threading.Lock()  # one RvcClient, even when the start-up and a drone switch race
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
        self._woken: tuple[float, bool] | None = None  # (when her name was heard, was her voice converter resting then)
        self.on_crash: Callable[[str], None] = lambda _text: None  # the app's crash catcher (health.py, IDEAS_PLAN item 20)
        self._held = False  # the crash catcher gave up: phrases are shown only, until the readiness check's Fix
        threading.Thread(target=self._worker, name="dronedesk-tts", daemon=True).start()

    # ----------------------------------------------------------- lifecycle

    def load(self) -> None:
        """Blocking model load + warm-up synthesis (the first synthesis is ~10x slower). Also what brings her voice back
        after unload()."""
        from piper import PiperVoice

        self._off = False

        self._base_path = base_model(self.config)
        self._voice = PiperVoice.load(self._base_path)
        list(self._voice.synthesize("Hello." if i18n.en() else "Привет."))
        if self._rvc_wanted() and not self._rvc_lazy():
            # In the background, after hearing (2026-12-22: started side by side with Qwen3-ASR on four cores, the worker
            # took 21-132 s instead of ~16 s alone, and until then not even her recorded greeting could play).
            self._rvc_settled.clear()
            threading.Thread(target=self._start_rvc_quietly, name="dronedesk-rvc-load", daemon=True).start()
        if self._xtts_wanted():
            # Half a minute and more. Meanwhile what is rendered ahead of time plays at once, the rest waits for the model.
            threading.Thread(target=self._start_xtts_quietly, name="dronedesk-xtts-load", daemon=True).start()
        if self._cbx_wanted() and not self._cbx_loading:
            self._cbx_loading = True
            threading.Thread(target=self._start_cbx_quietly, name="dronedesk-chatterbox-load", daemon=True).start()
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

    def _drone(self) -> str:
        source = self._active_dir or self._xtts_voice
        if not source:
            return ""
        path = Path(source)
        return (path.parent if path.suffix else path).name

    def _cbx_wanted(self) -> bool:
        """EXPERIMENT: Chatterbox is switched on, she speaks English through her RVC model, and she has its voices."""
        return (getattr(self.config, "chatterbox", "off") in ("new", "all") and i18n.en() and self._rvc_wanted()
                and self._drone() in cbx.DRONES and cbx.available(self.config.chatterbox_dir,
                                                                       getattr(self.config, "chatterbox_model", "turbo")))

    def _rvc_lazy(self) -> bool:
        """Chatterbox speaks in its own copy of her voice (chatterbox_rvc off, the user's choice 2026-12-21): the RVC
        worker (2.3 GB, and the slowest step) is not kept loaded. It starts only if Chatterbox fails mid-reply."""
        return self._cbx_wanted() and not getattr(self.config, "chatterbox_rvc", True)

    def _rvc_now(self) -> RvcClient:
        """The RVC worker, started now if it is not running (a fallback without it would speak in a stranger's voice)."""
        if self._rvc is None or not self._rvc.alive:
            self._start_rvc()
        return self._rvc

    def _cbx_ready(self) -> bool:
        """Chatterbox is wanted and loaded. Wanted but still loading (or not started): the phrase goes the usual way,
        Piper and RVC, at once, and the model is started in the background for the next one. Measured 2026-12-20: a
        request typed 20 s after the start waited 14 s for the load and was then cut by the next listen."""
        if not self._cbx_wanted():
            return False
        client = self._cbx
        if client is not None and client.ready_now:
            return True
        if not self._cbx_loading:
            self._cbx_loading = True
            threading.Thread(target=self._start_cbx_quietly, name="dronedesk-chatterbox-start", daemon=True).start()
        if self._rvc_lazy():  # nothing loaded to say it another way: wait for the model rather than start RVC
            import time
            deadline = time.monotonic() + CBX_WAIT_S
            while self._cbx_loading and not self._closed and time.monotonic() < deadline:
                time.sleep(0.1)
            client = self._cbx
            return client is not None and client.ready_now
        return False

    def _start_cbx(self) -> cbx.ChatterboxClient:
        with self._voice_lock:
            if self._cbx is None:
                logs = data_dir() / "logs"
                logs.mkdir(exist_ok=True)
                self._cbx = cbx.ChatterboxClient(self.config.chatterbox_dir, logs / "chatterbox.log",
                                                 cfm_steps=self.config.chatterbox_cfm_steps,
                                                 one_voice=self.config.chatterbox_one_voice,
                                                 model=getattr(self.config, "chatterbox_model", "turbo"))
            client = self._cbx
        client.start()
        return client

    def _start_cbx_quietly(self) -> None:
        self._cbx_loading = True
        try:
            gate = self.start_gate
            if gate is not None and not gate.wait(START_GATE_TIMEOUT_S):
                log.warning("recogniser not ready after %.0f s; loading chatterbox anyway", START_GATE_TIMEOUT_S)
            if self._off:
                return
            self._start_cbx()
            self._close_if_off()
        except XttsError as error:  # her usual voice carries on; the next phrase tries to start it again
            log.error("chatterbox failed to start: %s", error)
        finally:
            self._cbx_loading = False

    def _pieces_cbx(self, text: str, rvc, voice=None, syn=None):
        """EXPERIMENT: (audio, None) per piece, made live by Chatterbox in a tone chosen from her mood and the words,
        then put through her RVC model like every English line.

        Chatterbox (graphics chip) makes the next piece while RVC (processor) converts this one: one after the other,
        a piece cost made + rvc; side by side it costs the longer of the two. The first piece of a reply is kept short
        (FIRST_PIECE_CHARS) so she starts sooner. Chatterbox failing in the middle (crashed, timed out) is no error for
        her: the rest of the reply goes the usual way, Piper and RVC. Logs how long each step took."""
        import time

        client = self._cbx
        folder = self._ready_folder()
        started = time.perf_counter()
        sentences = [x.strip() for x in _SENTENCE_END.split(text.strip()) if x.strip()]
        jobs: queue.Queue = queue.Queue(maxsize=2)  # at most two pieces made ahead
        halt = threading.Event()

        def put(item) -> bool:
            while not halt.is_set():
                try:
                    jobs.put(item, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False

        def produce() -> None:
            first_piece, index = True, 0
            try:
                for index, sentence in enumerate(sentences):
                    if halt.is_set():
                        return
                    if client is None or not client.ready_now:
                        put(("fallback", index, "chatterbox is not running"))
                        return
                    if self.config.chatterbox == "new":
                        ready = ready_line(folder, sentence)
                        if ready is not None:
                            if not put(("ready", ready, None)):
                                return
                            continue
                    tone = cbx.tone_for(sentence, self.emotion)  # one tone for the whole sentence
                    parts = cbx.pieces(sentence, self.config.chatterbox_piece_chars)
                    if first_piece and parts and len(parts[0]) > FIRST_PIECE_CHARS:
                        shorter = cbx.pieces(parts[0], FIRST_PIECE_CHARS)
                        if all(x[-1] in ",;:—–-" for x in shorter[:-1]):  # only where she would pause anyway
                            parts = shorter + parts[1:]
                    for piece in parts:
                        made = time.perf_counter()
                        try:
                            audio = np.concatenate(list(client.speak(piece, client.voice_spec(tone)))
                                                   or [np.zeros(0, np.float32)])
                        except XttsError as error:
                            put(("fallback", index, str(error)))
                            return
                        first_piece = False
                        if halt.is_set() or not put(("made", audio, (tone, piece, time.perf_counter() - made))):
                            return
            except Exception as error:  # noqa: BLE001 - whatever it was, the reply must still be said
                log.exception("chatterbox piece failed")
                put(("fallback", index, str(error)))
            finally:
                put(("end", None, None))

        threading.Thread(target=produce, name="dronedesk-chatterbox-make", daemon=True).start()
        first, silent = True, True  # silent: nothing of this reply has been given out yet
        try:
            while True:
                try:  # the first sound has SLOW_REPLY_S to come; after that each piece takes what it takes
                    kind, payload, meta = jobs.get(timeout=SLOW_REPLY_S if silent else None)
                except queue.Empty:
                    halt.set()
                    self._reply_slow = True
                    log.warning("chatterbox gave nothing in %.0f s; this reply goes through Piper and RVC", SLOW_REPLY_S)
                    kind, payload, meta = "fallback", 0, "too slow"
                if kind == "end":
                    return
                if kind == "ready":
                    silent = False
                    yield payload, None
                    continue
                if kind == "fallback":
                    log.warning("chatterbox failed (%s); the rest of the reply goes the usual way", meta)
                    if voice is not None and payload < len(sentences):
                        rest = " ".join(sentences[payload:])
                        if rvc is not None:
                            yield from self._pieces(voice, rest, syn, rvc)
                        else:  # RVC was not loaded (chatterbox_rvc off): start it, and convert here
                            from piper import SynthesisConfig
                            plain = SynthesisConfig(length_scale=syn.length_scale, volume=1.0)  # volume is applied later
                            worker = self._rvc_now()
                            for ready, chunk in self._pieces(voice, rest, plain, worker):
                                yield (ready if ready is not None
                                       else worker.convert(np.asarray(chunk.audio_float_array, dtype=np.float32),
                                                           chunk.sample_rate)), None
                    return
                audio, (tone, piece, made) = payload, meta
                converted = time.perf_counter()
                if rvc is not None and len(audio) and self.config.chatterbox_rvc:
                    audio = rvc.convert(audio, cbx.RATE)
                converted = time.perf_counter() - converted
                # what is still queued to play when this piece arrives: 0 means she fell silent waiting for it
                queued = self._pending_samples() / RVC_RATE
                log.info("chatterbox: tone %s, %d chars, made %.1f s + rvc %.1f s for %.1f s of speech, %.1f s still playing%s",
                         tone, len(piece), made, converted, len(audio) / RVC_RATE, queued,
                         f"; first sound {time.perf_counter() - started:.1f} s after the reply began" if first else "")
                first = silent = False
                yield audio, None
        finally:
            halt.set()  # the reply was cut (a stop, a new phrase): the maker stops after the piece in hand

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
        if self._off:
            return
        try:
            self._start_xtts()
            self._close_if_off()
        except XttsError as error:
            log.error("voice model failed: %s", error)
            self.on_problem(str(error))

    def rest(self) -> bool:
        """Called now and then by the application: the XTTS model leaves memory after `xtts_rest_min` silent minutes. It takes
        half a minute to come back (measured: 34 s). Until then only phrases stored on disk are said; a new one is left to the
        bubble: waiting for it would keep her "speaking", and so deaf, all that time."""
        if self.busy or self._swaps:
            return False
        # Chatterbox too (1.8 GB, back in ~7 s): she was called -> warm_up() starts it at once, and until it answers her
        # replies go the usual way (Piper and her RVC model), so nothing waits. RVC rests after rvc_rest_min (~10 s back,
        # measured 24.12.2026; the old ~40 s was with the recogniser loading at the same time) and is started on her name.
        rvc, rvc_minutes = getattr(self, "_rvc", None), getattr(self.config, "rvc_rest_min", 0)
        if rvc is not None and rvc_minutes > 0:
            rvc.rest(rvc_minutes * 60)
        cbx_minutes = getattr(self.config, "chatterbox_rest_min", 0)
        if self._cbx is not None and cbx_minutes > 0 and self._cbx.rest(cbx_minutes * 60):
            log.info("chatterbox unloaded after %d silent minutes; it comes back when she is called", cbx_minutes)
        minutes = self.config.xtts_rest_min
        if self._xtts is None or minutes <= 0:
            return False
        self._resting = self._xtts.rest(minutes * 60) or self._resting
        return self._resting

    def unload(self) -> bool:
        """Answers are text only (io.output): Piper, her voice converter, XTTS and Chatterbox all leave memory, and the
        sound output is let go. Nothing is said until load() runs again. True when anything was loaded."""
        with self._voice_lock:
            self._off = True
            self._ready.clear()
            voice, self._voice = self._voice, None
            workers = [w for w in (self._rvc, self._xtts, self._cbx) if w is not None]
            self._rvc = self._xtts = self._cbx = None
            self._cbx_loading = self._warming = self._resting = False
        self.stop()
        for worker in workers:
            try:
                worker.close()
            except Exception:  # noqa: BLE001 - a worker that already died is gone either way
                log.info("a voice worker did not close cleanly")
        self._drop_stream()
        gc.collect()
        if voice is not None or workers:
            log.info("voice unloaded: answers are text only (%d worker(s) closed)", len(workers))
        return voice is not None or bool(workers)

    def _close_if_off(self) -> None:
        """A start that was under way when unload() ran: what it brought up goes again."""
        if self._off:
            self.unload()

    @property
    def off(self) -> bool:
        return self._off

    def note_wake(self) -> None:
        """Her name was heard: the first sound after it is logged with the time it took (and whether her voice converter
        had to come back from rest first), so the wait can be read from nori.log."""
        rvc = getattr(self, "_rvc", None)
        self._woken = (time.perf_counter(), bool(self._rvc_wanted() and rvc is not None and not rvc.alive))

    def warm_up(self) -> None:
        """She was called, or a timer is about to ring: a resting voice comes back now, in the background."""
        if self._off:
            return  # answers are text only: nothing to bring back
        rvc = getattr(self, "_rvc", None)
        if rvc is not None and not rvc.alive and getattr(self, "_active_dir", None) and not getattr(self, "_swaps", 0):
            rvc.start_in_background()
        client = self._cbx
        if (client is not None and not client.ready_now and not self._cbx_loading and self._cbx_wanted()):
            self._cbx_loading = True
            threading.Thread(target=self._start_cbx_quietly, name="dronedesk-chatterbox-warm", daemon=True).start()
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

    def follow_chatterbox(self) -> None:
        """voice.chatterbox changed (a performance tier): a model nothing uses now leaves memory (1.8 GB), a wanted one
        starts loading in the background. Until it answers, replies go through Piper and her RVC model."""
        client = self._cbx
        if not self._cbx_wanted():
            if client is not None:
                self._cbx = None
                client.close()
                log.info("chatterbox closed: the performance tier does not use it")
            return
        if (client is None or not client.ready_now) and not self._cbx_loading:
            self._cbx_loading = True
            threading.Thread(target=self._start_cbx_quietly, name="dronedesk-chatterbox-tier", daemon=True).start()

    def _start_rvc(self) -> None:
        with self._rvc_make:
            if self._rvc is None:
                logs = data_dir() / "logs"
                logs.mkdir(exist_ok=True)
                self._rvc = RvcClient(self.config.rvc_python, self._active_dir, str(APP_DIR),
                                      self._active_pitch, self.config.rvc_threads, data_dir() / "voice-cache",
                                      logs / "rvc.log", device=self.config.device)
            client = self._rvc
        client.start()

    def _start_rvc_quietly(self) -> None:
        """The start-up's RVC worker, after hearing is ready. A failure is said once; the next phrase that needs the
        worker tries again (convert restarts it) and says it again if it still fails."""
        try:
            gate = self.start_gate
            if gate is not None and not gate.wait(START_GATE_TIMEOUT_S):
                log.warning("recogniser not ready after %.0f s; starting her voice anyway", START_GATE_TIMEOUT_S)
            if self._off:
                return
            started = time.perf_counter()
            self._start_rvc()
            log.info("her voice converter took %.1f s to start", time.perf_counter() - started)
            self._close_if_off()
        except RvcError as error:
            log.error("voice converter failed to start: %s", error)
            self.on_problem(str(error))
        finally:
            self._rvc_settled.set()

    def _all_recorded(self, text: str) -> bool:
        """Is every sentence of this phrase one of her lines recorded ahead of time (so no conversion is needed)?"""
        folder = self._ready_folder()
        if folder is None:
            return False
        if ready_line(folder, text) is not None:
            return True
        sentences = [s for s in _SENTENCE_END.split(text.strip()) if s.strip()]
        return bool(sentences) and all(ready_line(folder, s) is not None for s in sentences)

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
                if not self._rvc_lazy():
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
        if name == self.config.backend and (not self._rvc_wanted() or self._rvc_lazy()
                                            or (self._rvc and self._rvc.alive)) and (
                not self._xtts_wanted() or (self._xtts and self._xtts.alive)):
            return
        self.stop()
        self._ready.clear()
        self.config.backend = name
        try:
            check_voice(self.config, self._active_dir)
            if self._rvc_wanted() and not self._rvc_lazy():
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

    @staticmethod
    def recorded_line(drone_id: str, text: str) -> np.ndarray | None:
        """One of a drone's lines rendered ahead of time, from her own folder (models/voices/<id>/lines_ru or lines_en),
        whoever is active; None when she has no such recording."""
        from ..config import MODELS_DIR

        folder = MODELS_DIR / "voices" / drone_id / ("lines_en" if i18n.en() else "lines_ru")
        if not drone_id or not folder.is_dir():
            return None
        audio = ready_line(folder, text)
        cleaned = clean_for_speech(text)
        return audio if audio is not None or cleaned == text else ready_line(folder, cleaned)

    def has_recorded(self, drone_id: str, text: str) -> bool:
        return self.recorded_line(drone_id, text) is not None

    def say_recorded(self, drone_id: str, text: str) -> bool:
        """Play another drone's recorded line in her own voice (docs/IDEAS_PLAN.md item 9: the drone leaving says
        goodbye). It replaces whatever was being said; what is said next should be appended behind it. False, and
        nothing at all is said, when she has no recording of it: no other voice ever reads her words."""
        audio = self.recorded_line(drone_id, text)
        if audio is None:
            return False
        with self._lock:
            self._generation += 1
            generation = self._generation
        self._clear_audio()
        try:
            self._requests.put_nowait((generation, _Recorded(text, audio), self._delivery, True))
        except queue.Full:
            return False
        return True

    def _play_recorded(self, generation: int, item: _Recorded) -> None:
        """The worker's part of say_recorded: straight from the file to the sound card, at the rate it was rendered."""
        import time

        completed = True
        try:
            self._ensure_stream(RVC_RATE)
        except Exception:  # noqa: BLE001
            log.exception("audio output unavailable")
            self.on_end(False)
            return
        self.current_text = item.text
        self._speaking = True
        self.on_start()
        try:
            with self._buffer_lock:
                self._buffer = np.concatenate([self._buffer, item.audio * max(0.0, min(1.0, self.config.volume))])
            while self._pending_samples() > 0 and self._requests.empty():
                if generation != self._generation or self._closed:
                    completed = False
                    break
                time.sleep(0.02)
        finally:
            self._speaking = False
            self.current_text = ""
            self.on_level(0.0)
            self.on_end(completed)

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
        if self._cbx is not None:
            self._cbx.cancel()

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

    def hold(self, on: bool) -> None:
        """The crash catcher gave up on the voice (on), or the readiness check's Fix starts it again (off). Held, a phrase
        is shown in the bubble and not said; nothing waits for a voice that keeps failing."""
        self._held = bool(on)

    @property
    def held(self) -> bool:
        return self._held

    def _worker(self) -> None:
        """Serves the queue for the speaker's whole life. An error that escapes a phrase (it used to end this thread, and
        her voice with it, silently) is reported to the crash catcher and the queue is served again."""
        import time

        while True:
            try:
                self._work()
                return  # close()
            except Exception as error:  # noqa: BLE001 - the voice must outlive any one phrase
                log.exception("the voice worker stopped; serving the queue again")
                self._speaking = self._taking = False
                self.current_text = ""
                for report in (lambda: self.on_end(False), lambda: self.on_crash(f"{type(error).__name__}: {error}")):
                    try:
                        report()
                    except Exception:  # noqa: BLE001
                        log.exception("telling the app about the voice failed")
                if self._closed:
                    return
                time.sleep(1.0)

    def _work(self) -> None:
        import time

        while True:
            request = self._requests.get()
            if request is None or self._closed:
                return  # close(): the thread ends with the speaker
            generation, text, (pace, pause), late = request
            if isinstance(text, _Recorded):  # another drone's recorded line (say_recorded): no model, no conversion
                if generation == self._generation and not self._held:
                    self._play_recorded(generation, text)
                continue
            if self._held:  # the crash catcher gave up on the voice: the words are in the bubble only
                self.on_end(False)
                continue
            self._taking = True
            taken_at = time.perf_counter()  # for the "first audio" line below
            heard_first = False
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
            recorded = self._rvc_wanted() and self._all_recorded(text)  # plays from disk, no converter needed
            if self._rvc_wanted() and not recorded and not self._rvc_settled.is_set():
                log.info("a phrase waits for her voice converter to finish starting")
                self._rvc_settled.wait(timeout=300)
                if generation != self._generation:
                    self._taking = False
                    continue
            xtts = self._xtts if self._xtts_wanted() else None
            rvc = self._rvc if self._rvc_wanted() else None
            rate = XTTS_RATE if xtts is not None else RVC_RATE if self._rvc_wanted() else voice.config.sample_rate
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
            self._reply_slow = False
            self._speaking = True
            self._taking = False
            self.on_start()
            completed = True
            try:
                if xtts is not None:
                    completed = self._say_xtts(xtts, text, generation, pace, pause)
                    chunks = ()
                else:
                    if self._cbx_ready():
                        chunks = self._pieces_cbx(text, rvc, voice, syn)
                    else:
                        if self._rvc_wanted() and rvc is None and not recorded:  # Chatterbox did not come: RVC after all
                            rvc = self._rvc_now()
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
                    if ready is None and rvc is None and self._rvc_wanted() and not self._cbx_ready():
                        rvc = self._rvc_now()  # never a stranger's voice: a sentence that is not recorded waits for hers
                    if ready is None and rvc is not None:
                        samples = rvc.convert(samples, chunk.sample_rate)  # may take a couple of seconds
                        if generation != self._generation:
                            completed = False
                            break
                    if index and pause:
                        samples = np.concatenate([silence(pause, rate), samples])  # her pause between two sentences
                    with self._buffer_lock:
                        self._buffer = np.concatenate([self._buffer, samples])
                    if not heard_first:
                        heard_first = True
                        waited = time.perf_counter() - taken_at
                        log.info("first audio of a phrase %.1f s after it was taken (%d chars)", waited, len(text))
                        woken, self._woken = self._woken, None
                        if woken is not None and time.perf_counter() - woken[0] < WAKE_TO_SOUND_S:
                            log.info("first sound %.1f s after her name (voice converter %s)", time.perf_counter() - woken[0],
                                     "was resting" if woken[1] else "was ready")
                        self._note_speed(waited > SLOW_REPLY_S or self._reply_slow, ready is not None)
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

    def _note_speed(self, slow: bool, stored: bool) -> None:
        """Remember whether a live reply was slow to start; three slow of the last five -> on_slow (the app says it once).
        A reply read from disk says nothing about the model's speed."""
        if stored and not slow:
            return
        self._slow_replies = (self._slow_replies + [slow])[-5:]
        if sum(self._slow_replies) >= 3:
            self._slow_replies = []
            try:
                self.on_slow()
            except Exception:  # noqa: BLE001 - a suggestion must never stop the voice
                log.exception("slow-reply notice failed")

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
        # Her recorded lines are in her own voice already: they play while the converter is still starting (rvc None).
        folder = self._ready_folder() if rvc is not None or self._rvc_wanted() else None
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
        if self._cbx is not None:
            self._cbx.close()
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
