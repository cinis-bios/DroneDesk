"""Keep one person's voice and remove the others (VoxLock), and tell speech from other sound (Silero VAD).

Used by scripts/voice_test.py only; DroneDesk itself does not use this yet.

VoiceLock follows the streaming code of VoxLock 1.3.1 (github.com/arbazsiddiqui/voxlock, Apache-2.0), reduced to what
a microphone needs, so that no new package is installed. Models: models/voxlock, models/silero-vad.
"""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import onnxruntime as ort

RATE, HOP, NFFT, PAD = 16000, 128, 512, 256
SAMPLE = 3 * RATE  # the network takes a voice sample of exactly 3 s
WINDOW2 = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(NFFT) / NFFT)).astype(np.float32) ** 2
GAIN = -0.5  # the network returns the voice at about -2x; this restores the input level


def _options(threads: int) -> ort.SessionOptions:
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.log_severity_level = 3
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return options


def loudest(audio: np.ndarray, seconds: float = 3.0) -> np.ndarray:
    """The loudest stretch of a recording: the part with the least silence in it."""
    frames = len(audio) // 160
    want = int(seconds * 100)
    if frames <= want:
        raise ValueError("the voice sample is shorter than 3 seconds")
    energy = (audio[: frames * 160].reshape(frames, 160) ** 2).mean(1)
    start = int(np.convolve(energy, np.ones(want), "valid").argmax()) * 160
    return audio[start: start + int(seconds * RATE)].astype(np.float32)


class VoiceLock:
    def __init__(self, folder: Path, threads: int = 1) -> None:
        self._enroll = ort.InferenceSession(str(folder / "enroll.onnx"), _options(threads), providers=["CPUExecutionProvider"])
        self._chunk = ort.InferenceSession(str(folder / "chunk_int8.onnx"), _options(threads), providers=["CPUExecutionProvider"])
        self._state = next(tuple(i.shape) for i in self._chunk.get_inputs() if i.name == "h")
        self._voice: dict | None = None

    def learn(self, recording: np.ndarray) -> None:
        """Remember a voice from a recording of it, 3 s or longer. Kept in memory only.

        The sample is also run through the filter once and every stream goes on from there. Without it a stream that
        hears somebody else first takes them for the main speaker and lets them through. Measured on synthetic voices:
        another voice alone came out unchanged without this, and usually 25 to 40 dB quieter with it (once only 12)."""
        values = self._enroll.run(None, {"enroll": loudest(recording)[None]})
        self._voice = dict(zip(("enroll_n", "k", "v"), values))
        self._first = Stream(self._chunk, self._voice, self._state)
        self._first.push(recording.astype(np.float32))

    def stream(self) -> "Stream":
        if self._voice is None:
            raise RuntimeError("learn() a voice first")
        return self._first.go_on()


class Stream:
    """Sound goes in piece by piece, as a microphone delivers it; the same sound without other voices comes out 24 ms behind."""

    def __init__(self, session: ort.InferenceSession, voice: dict, state: tuple) -> None:
        self._session, self._voice = session, voice
        self._h, self._c = np.zeros(state, np.float32), np.zeros(state, np.float32)
        self._head = np.zeros(0, np.float32)
        self._buffer: np.ndarray | None = None
        self._sum, self._weight = np.zeros(NFFT, np.float32), np.zeros(NFFT, np.float32)
        self._skip = self._in = self._out = 0

    def go_on(self) -> "Stream":
        """A separate stream that has heard everything this one has, and gives out only what it hears from now on."""
        other = copy.copy(self)  # every array is replaced, never changed in place, so sharing them is safe
        other._skip = self._skip + self._in - self._out
        other._in = other._out = 0
        return other

    def _run(self) -> np.ndarray:
        out = []
        while self._buffer is not None and len(self._buffer) >= NFFT:
            count = min(100, 1 + (len(self._buffer) - NFFT) // HOP)
            piece = self._buffer[: (count - 1) * HOP + NFFT]
            frames, self._h, self._c = self._session.run(None, {"wav": piece[None], **self._voice, "h": self._h, "c": self._c})
            total = np.concatenate([self._sum, np.zeros(count * HOP, np.float32)])
            weight = np.concatenate([self._weight, np.zeros(count * HOP, np.float32)])
            for i in range(count):
                total[i * HOP: i * HOP + NFFT] += frames[0, i]
                weight[i * HOP: i * HOP + NFFT] += WINDOW2
            done = count * HOP
            sound = total[:done] / np.where(weight[:done] > 1e-11, weight[:done], 1.0)
            self._sum, self._weight = total[done:], weight[done:]
            self._buffer = self._buffer[done:]
            cut = min(self._skip, len(sound))
            self._skip -= cut
            out.append(sound[cut:] * GAIN)
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def push(self, chunk: np.ndarray) -> np.ndarray:
        self._in += len(chunk)
        if self._buffer is None:
            self._head = np.concatenate([self._head, chunk.astype(np.float32)])
            if len(self._head) <= PAD:
                return np.zeros(0, np.float32)
            self._buffer = np.concatenate([self._head[1: PAD + 1][::-1], self._head])
            self._skip = PAD
        else:
            self._buffer = np.concatenate([self._buffer, chunk.astype(np.float32)])
        sound = self._run()
        self._out += len(sound)
        return sound

    def flush(self) -> np.ndarray:
        if self._buffer is None:
            return np.zeros(0, np.float32)
        rest = np.concatenate([self._buffer, self._buffer[-PAD - 1: -1][::-1]])
        frames = 1 + max(0, len(rest) - NFFT) // HOP
        self._buffer = np.pad(rest, (0, max(0, (frames - 1) * HOP + NFFT - len(rest))))
        sound = np.concatenate([self._run(), self._sum / np.where(self._weight > 1e-11, self._weight, 1.0) * GAIN])
        return sound[: max(0, self._in - self._out)]


def is_the_voice(raw: np.ndarray, clean: np.ndarray, limit_db: float = -8.0) -> bool:
    """Whether the known voice is in a recording: where the filtered sound is loudest, most of the sound must have been
    kept. Recognisers read even a very quiet remainder of somebody else's voice, so removing most of it is not enough."""
    size = RATE // 2
    step = RATE // 10
    starts = range(0, max(1, len(clean) - size + 1), step)
    best = max(starts, key=lambda i: float(np.sum(clean[i: i + size] ** 2)))
    kept = float(np.sum(clean[best: best + size] ** 2)) + 1e-9
    return 10 * np.log10(kept / (float(np.sum(raw[best: best + size] ** 2)) + 1e-9)) >= limit_db


class SpeechDetector:
    """Silero VAD: how sure it is, 0..1, that a 32 ms piece of sound is speech."""

    SIZE, CONTEXT = 512, 64

    def __init__(self, path: Path) -> None:
        self._session = ort.InferenceSession(str(path), _options(1), providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), np.float32)
        self._context = np.zeros(self.CONTEXT, np.float32)

    def scores(self, audio: np.ndarray) -> np.ndarray:
        out = []
        for i in range(0, len(audio) - self.SIZE + 1, self.SIZE):
            piece = np.concatenate([self._context, audio[i: i + self.SIZE]]).astype(np.float32)
            score, self._state = self._session.run(None, {"input": piece[None], "state": self._state, "sr": np.array(RATE, np.int64)})
            self._context = piece[-self.CONTEXT:]
            out.append(float(score[0, 0]))
        return np.array(out, np.float32)
