"""Mood playlists from the user's own music (docs/IDEAS_PLAN.md item 11): "включи что-нибудь спокойное / энергичное".

For every track of the user's folders: its tempo and loudness, worked out here from up to a minute of its sound (PyAV
decodes, numpy measures; nothing new to install, nothing sent anywhere), in a thread of Idle priority so that her hearing
never waits for it, one file at a time. The results are kept in `music_moods.json` in the data folder, keyed by the
file's path, size and time, so each file is measured once. The soundtrack that comes with the program is left out.

"Calm" and "energetic" are relative to the user's own library: a score from tempo, loudness and how busy the sound is,
and the calmest / most energetic third of it.
"""

from __future__ import annotations

import json
import logging
import os
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

log = logging.getLogger("dronedesk.moods")

RATE = 11025  # analysis rate: enough for rhythm, a quarter of the work of 44.1 kHz
SKIP_S, TAKE_S = 15.0, 60.0  # past the intro, a minute of the song
FRAME, HOP = 1024, 256
BPM_RANGE = (60.0, 190.0)
PICK = 25  # songs in a mood list
MIN_LIBRARY = 6  # fewer measured songs than this: no thirds worth the name


@dataclass
class Features:
    tempo: float  # beats per minute
    loudness: float  # dBFS of the measured minute
    busy: float  # onsets per second (how much happens)

    def as_dict(self) -> dict:
        return {"tempo": round(self.tempo, 1), "loudness": round(self.loudness, 1), "busy": round(self.busy, 2)}


def decode(path: str, rate: int = RATE, skip: float = SKIP_S, take: float = TAKE_S) -> np.ndarray:
    """Mono float32 at `rate`, from `skip` seconds for `take` seconds (from the start when the song is shorter)."""
    import av

    with av.open(path) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            return np.zeros(0, np.float32)
        duration = float(container.duration or 0) / 1_000_000 if container.duration else 0.0
        if duration < skip + take / 2:
            skip = 0.0
        resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
        pieces: list[np.ndarray] = []
        wanted_from, wanted = int(skip * rate), int((skip + take) * rate)
        have = 0
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                samples = out.to_ndarray().reshape(-1).astype(np.float32)
                pieces.append(samples)
                have += len(samples)
            if have >= wanted:
                break
        audio = np.concatenate(pieces) if pieces else np.zeros(0, np.float32)
        return audio[wanted_from:wanted] if len(audio) > wanted_from + rate * 10 else audio[:wanted]


def onset_envelope(audio: np.ndarray) -> np.ndarray:
    """Spectral flux: how much new sound each hop brings."""
    if len(audio) < FRAME * 4:
        return np.zeros(0, np.float32)
    count = 1 + (len(audio) - FRAME) // HOP
    index = np.arange(FRAME)[None, :] + HOP * np.arange(count)[:, None]
    frames = audio[index] * np.hanning(FRAME).astype(np.float32)[None, :]
    spectrum = np.log1p(np.abs(np.fft.rfft(frames, axis=1)) * 10.0)
    flux = np.maximum(0.0, np.diff(spectrum, axis=0)).sum(axis=1)
    flux -= flux.mean()
    return np.maximum(flux, 0.0).astype(np.float32)


def tempo_of(envelope: np.ndarray, rate: int = RATE) -> float:
    """The beat period from the autocorrelation of the onset envelope, leaning towards ~120 BPM (half and double tempo
    are the usual mistake; the lean picks the likelier one)."""
    per_second = rate / HOP
    if len(envelope) < per_second * 8:
        return 0.0
    env = envelope - envelope.mean()
    spectrum = np.fft.rfft(env, n=2 * len(env))
    corr = np.fft.irfft(spectrum * np.conj(spectrum))[: len(env)]
    lags = np.arange(len(corr))
    with np.errstate(divide="ignore"):
        bpm = 60.0 * per_second / np.maximum(lags, 1)
    usable = (bpm >= BPM_RANGE[0]) & (bpm <= BPM_RANGE[1])
    if not usable.any() or corr[0] <= 0:
        return 0.0
    weight = np.exp(-0.5 * (np.log2(bpm / 120.0) / 0.9) ** 2)
    score = np.where(usable, corr / corr[0] * weight, -np.inf)
    best = int(np.argmax(score))
    if 1 <= best < len(corr) - 1:  # between two lags: a parabola through the three
        a, b, c = corr[best - 1], corr[best], corr[best + 1]
        shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
        best_lag = best + max(-0.5, min(0.5, shift))
    else:
        best_lag = float(best)
    return float(60.0 * per_second / best_lag)


def features_of(audio: np.ndarray, rate: int = RATE) -> Features | None:
    if len(audio) < rate * 8:
        return None
    rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
    loudness = 20 * np.log10(max(rms, 1e-6))
    envelope = onset_envelope(audio)
    tempo = tempo_of(envelope, rate)
    peaks = 0
    if len(envelope) > 2:
        high = envelope > envelope.mean() + envelope.std()
        peaks = int(np.count_nonzero(high[1:] & ~high[:-1]))
    busy = peaks / (len(audio) / rate)
    return Features(tempo, float(loudness), float(busy))


def measure(path: str) -> Features | None:
    try:
        return features_of(decode(path))
    except Exception as error:  # noqa: BLE001 - a broken file is skipped, never the end of the work
        log.info("not measured (%s): %s", type(error).__name__, Path(path).name)
        return None


def _key(path: str) -> str:
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return f"{os.path.normcase(path)}|{st.st_size}|{int(st.st_mtime)}"


class MoodIndex:
    """The measured tracks and the background work that measures the rest."""

    def __init__(self, path: Path | None, measure_fn: Callable[[str], Features | None] = measure) -> None:
        self.path, self.measure = path, measure_fn
        self._lock = threading.Lock()
        self.known: dict[str, dict] = self._load()
        self.total = 0
        self.done = 0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def _load(self) -> dict[str, dict]:
        if self.path is None or not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return {str(k): dict(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            spare = self.path.with_suffix(".tmp")
            with self._lock:
                text = json.dumps(self.known, ensure_ascii=False)
            spare.write_text(text, encoding="utf-8")
            os.replace(spare, self.path)
        except OSError:
            log.exception("music_moods.json not written")

    def features(self, path: str) -> Features | None:
        entry = self.known.get(_key(path))
        if not entry or entry.get("tempo") is None:
            return None
        return Features(float(entry["tempo"]), float(entry["loudness"]), float(entry.get("busy", 0.0)))

    def run(self, paths: Iterable[str], pause: float = 0.05) -> None:
        """Measure every file not measured yet (on the calling thread): used by start() and by tests."""
        todo = [p for p in dict.fromkeys(paths) if _key(p) and _key(p) not in self.known]
        self.total, self.done = len(todo), 0
        changed = 0
        for path in todo:
            if self._stop.is_set():
                break
            found = self.measure(path)
            key = _key(path)
            with self._lock:
                self.known[key] = found.as_dict() if found is not None else {"tempo": None}
            self.done += 1
            changed += 1
            if changed >= 20:
                self._save()
                changed = 0
            if pause:
                time.sleep(pause)
        if changed:
            self._save()

    def start(self, paths: list[str]) -> None:
        """Measure in the background at Idle priority (Windows), one file at a time."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()

        def work() -> None:
            _idle_thread()
            started = time.perf_counter()
            self.run(paths)
            if self.done:
                log.info("measured %d songs for the mood lists in %.0f s", self.done, time.perf_counter() - started)

        self._thread = threading.Thread(target=work, name="mood-measure", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def pick(self, mood: str, tracks: list, count: int = PICK, rng: random.Random | None = None) -> list:
        """The calmest or the most energetic third of the measured tracks, shuffled, at most `count`."""
        scored = []
        for track in tracks:
            if getattr(track, "builtin", False):
                continue
            found = self.features(track.path)
            if found is not None and found.tempo > 0:
                scored.append((track, found))
        if len(scored) < MIN_LIBRARY:
            return []
        tempo = np.array([f.tempo for _t, f in scored])
        loud = np.array([f.loudness for _t, f in scored])
        busy = np.array([f.busy for _t, f in scored])

        def z(values):
            spread = values.std()
            return (values - values.mean()) / spread if spread > 1e-9 else values * 0.0

        energy = 0.45 * z(tempo) + 0.35 * z(loud) + 0.2 * z(busy)
        order = np.argsort(energy)
        third = max(1, len(scored) // 3)
        chosen = order[:third] if mood == "calm" else order[-third:]
        picked = [scored[i][0] for i in chosen]
        (rng or random.Random()).shuffle(picked)
        return picked[:count]


def _idle_thread() -> None:
    """This thread at Idle priority: her hearing never waits for the measuring."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        kernel32.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), -15)  # THREAD_PRIORITY_IDLE
    except (OSError, AttributeError):
        pass
