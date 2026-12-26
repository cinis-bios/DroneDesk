"""EXPERIMENT (2026-12-20): Uzi's English voice made live by Chatterbox on the Intel GPU, with an emotion per phrase.

The server is chatterbox.cpp (a C++/Vulkan port) built in ../chatterbox-cpp with a small DroneDesk addition,
src/src/dd_server.cpp, that speaks the same pipe protocol as scripts/xtts_worker.py; so this client is the XTTS client
with another command line, no Russian respelling and no cache (a cache would hide how long a phrase takes to make).

Off by default: settings voice.chatterbox = "off". "new" makes live only what is not rendered ahead of time; "all" makes
every sentence live, which is what the speed test needs. Only Uzi has the conditioning folders (chatterbox-cpp/voices).

A tone is one of the four of scripts/uzi_tone_layout.py: a reference clip of her real voice plus exaggeration / cfg /
temperature. Live text has no line group, so the tone comes from her current mood (reactions.py) and the text itself.
"""

from __future__ import annotations

import logging
import os
import re
import struct
import subprocess
import time
from pathlib import Path
from typing import Iterator

import numpy as np

from .xtts_client import XttsClient, XttsError

log = logging.getLogger("dronedesk.chatterbox")
RATE = 24000
PHRASE_TIMEOUT = 180

# name: (conditioning folder under chatterbox-cpp/voices, exaggeration, cfg weight, temperature) - as uzi_tone_layout.py
# The folders are the last 4 s of each clip (*_4s): the voice decoder re-reads its sample for every piece, and 4 s instead of
# 10 s measured ~1 s faster a piece; her RVC model sets the timbre afterwards anyway.
TONES = {
    "bodraya": ("uzi_B_4s", 0.6, 0.5, 0.8),     # everyday, quick, a bit proud (the variant K the user chose)
    "suhaya": ("uzi_D_4s", 0.5, 0.5, 0.8),      # slow, deadpan: sarcasm, grumbling
    "goryachaya": ("uzi_B_4s", 1.0, 0.3, 0.8),  # intense: anger, triumph, alarm
    "shirokaya": ("uzi_C_4s", 0.8, 0.5, 0.8),   # wide range: the personal and the soft
}
# The decoder's time grows much faster than the length (Iris Xe, 2026-12-20: 105 speech tokens 2.3 s, 152 tokens 6.9 s,
# 194 tokens 11 s), so a long sentence is made in pieces of at most this many characters, cut at a comma or a "but".
PIECE_CHARS = 48
# One loaded model instead of three (2026-12-20): with a copy per clip the Iris Xe kept ~0.5 GB free and the chat model,
# which lives there too, took 27-34 s per answer instead of ~2 s. The shared model swaps the voice clip per request
# (--shared 1). The clip is what makes the tone audible: measured the same night, exaggeration and cfg alone gave
# byte-identical audio for most lines with a 4 s clip.
DRONES = {"uzi"}  # who has conditioning folders

_MOOD_TONE = {"annoyed": "goryachaya", "excited": "goryachaya", "sarcastic": "suhaya", "confused": "suhaya",
              "concerned": "shirokaya", "happy": "bodraya", "focused": "bodraya", "neutral": "bodraya"}
_HOT = re.compile(r"\b(seriously|ugh|stop|no way|again|hate|furious|alarm|battery|warning|now!)\b", re.I)
_DRY = re.compile(r"\b(whatever|sure|fine|great|wow|obviously|cool|i guess|yeah,? right)\b", re.I)
_SOFT = re.compile(r"\b(miss|sorry|thank|dad|father|family|love|remember|n\b|alone|sad)\b", re.I)


def tone_for(text: str, emotion: str = "neutral") -> str:
    """Her mood decides first; a neutral mood leaves it to the words: "!" with a hot word is heated, sarcasm words are
    dry, the personal words soft, the rest her everyday voice."""
    tone = _MOOD_TONE.get(emotion, "bodraya")
    if tone != "bodraya":
        return tone
    if _SOFT.search(text):
        return "shirokaya"
    if _DRY.search(text) and "!" not in text:
        return "suhaya"
    if "!" in text and _HOT.search(text):
        return "goryachaya"
    return "bodraya"


_CUTS = re.compile(r"(?<=[,;:—])\s+|\s+(?=(?:but|and|so|because|or|which|when|while)\b)", re.I)


MIN_PIECE_CHARS = 12


def pieces(sentence: str, limit: int = PIECE_CHARS) -> list[str]:
    """A sentence in pieces of at most `limit` characters, cut where a speaker would pause; a stretch with no such place
    is cut at the space nearest its middle. Nothing is lost, and a short sentence stays whole."""
    sentence = sentence.strip()
    if len(sentence) <= limit:
        return [sentence] if sentence else []
    parts = [p.strip() for p in _CUTS.split(sentence) if p and p.strip()]
    out: list[str] = []
    for part in parts:
        if out and len(out[-1]) + 1 + len(part) <= limit:
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    final: list[str] = []
    for part in out:
        while len(part) > limit:
            middle = len(part) // 2
            cut = min((i for i, ch in enumerate(part) if ch == " "), key=lambda i: abs(i - middle), default=-1)
            if cut <= 0:
                break
            final.append(part[:cut])
            part = part[cut + 1:]
        final.append(part)
    # A scrap ("Ugh,", "ya know?") goes with its neighbour even past the limit: each piece costs the model ~2 s
    # whatever its length, and half a second of speech on its own sounds chopped (measured 2026-12-20).
    merged: list[str] = []
    for part in final:
        if merged and (len(part) < MIN_PIECE_CHARS or len(merged[-1]) < MIN_PIECE_CHARS):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged


# The model's memory for one piece (tokens): voice prompt (~135) + text (~50 for 48 characters) + the take (cap
# 6 + 2.2 a character, ~110) is ~300; 512 leaves room. At 1000 tokens and F32 this cache alone was 491 MB, at 512 and
# F16 it is 126 MB: the graphics chip shares the laptop's 16 GB, and with the chat model loaded too free memory fell
# to under 0.5 GB (2026-12-20), which slowed everything. Environment variables, for measuring only.
CONTEXT = int(os.environ.get("DD_CBX_CTX", "512"))
KV_F16 = os.environ.get("DD_CBX_KV_F16", "1")


def trim_tail(audio: np.ndarray, chars: int, rate: int = RATE, pause_s: float = 0.08, per_char_s: float = 0.045) -> np.ndarray:
    """Cut the mumble after the line. The C++ port has no alignment tracking, so a take seldom stops by itself and goes
    on to the length cap ("Opening YouTube. Mm."). The cut is the first pause of pause_s or more that starts after she
    could have said the text at her fastest (per_char_s a character); no such pause: the take is kept whole. A short
    fade closes it. Tuned 2026-12-20 on 33 typical pieces scored by Whisper (chatterbox-cpp/tune_trim.py): 0.08 s and
    0.045 s a character left 30 clean, the old 0.12 s and 0.055 s 23."""
    if len(audio) == 0:
        return audio
    hop = rate // 100  # 10 ms frames
    frames = len(audio) // hop
    if frames < 10:
        return audio
    energy = np.sqrt(np.mean(audio[:frames * hop].reshape(frames, hop) ** 2, axis=1))
    quiet = energy < max(0.008, 0.06 * float(np.percentile(energy, 95)))
    earliest = int(chars * per_char_s * 100)
    run = 0
    for i in range(frames):
        run = run + 1 if quiet[i] else 0
        if run >= max(1, round(pause_s * 100)) and i - run + 1 >= earliest:
            end = (i - run + 1 + 4) * hop  # keep 40 ms of the pause
            out = audio[:end].copy()
            fade = min(len(out), rate // 100 * 3)
            out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=out.dtype)
            return out
    return audio


# Which Chatterbox: "turbo" (chosen by the user 2026-12-21 after an 8-model comparison: first sound 1.5-2.3 s and x1.2-1.7
# real time on the Iris Xe, against 2-4 s and x2-3.4) or "mtl", the multilingual model used before. Turbo has its own
# voice folders (turbo_*), made from the same clips by its own Python code; the server tells the two apart by the file.
MODELS = ("turbo", "mtl")


def folder(tone: str, model: str = "turbo") -> str:
    name = TONES.get(tone, TONES["bodraya"])[0]
    return f"turbo_{name}" if model == "turbo" else name


def trim_silence(audio: np.ndarray, rate: int = RATE) -> np.ndarray:
    """Only the quiet after the last sound goes (40 ms of it stays), with a short fade; the speech itself is untouched."""
    hop = rate // 100
    frames = len(audio) // hop
    if frames < 10:
        return audio
    energy = np.sqrt(np.mean(audio[:frames * hop].reshape(frames, hop) ** 2, axis=1))
    loud = np.nonzero(energy >= max(0.008, 0.06 * float(np.percentile(energy, 95))))[0]
    if not len(loud):
        return audio
    end = min(len(audio), (int(loud[-1]) + 1 + 4) * hop)
    out = audio[:end].copy()
    fade = min(len(out), rate // 100 * 3)
    out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=out.dtype)
    return out


def server_paths(root: str | Path, model: str = "turbo") -> dict[str, Path]:
    root = Path(root)
    tag = "turbo" if model == "turbo" else "mtl"
    return {"exe": root / "src" / "build" / "dd-chatterbox-server.exe",
            "t3": root / "src" / "models" / f"t3-{tag}-q8_0.gguf",
            "s3gen": root / "src" / "models" / f"s3gen-{tag}-q8_0.gguf",
            "voices": root / "voices"}


def available(root: str | Path, model: str = "turbo") -> bool:
    p = server_paths(root, model)
    return all(p[k].exists() for k in ("exe", "t3", "s3gen")) and all((p["voices"] / folder(t, model)).is_dir() for t in TONES)


class ChatterboxClient(XttsClient):
    model = "turbo"

    def __init__(self, root: str | Path, log_path: Path | None = None, cfm_steps: int = 5, gpu: bool = True,
                 one_voice: bool = True, model: str = "turbo") -> None:
        super().__init__("", "", "", cache_dir=None, log_path=log_path, startup_timeout=300.0)
        self.model = model if model in MODELS else "turbo"
        self.paths = server_paths(root, self.model)
        self.cfm_steps, self.gpu, self.one_voice = cfm_steps, gpu, one_voice
        self.last_timing: dict = {}
        self.loaded = False  # True once the model answered RDY1; while it loads, DroneDesk speaks in the usual voice

    @property
    def ready_now(self) -> bool:
        return self.loaded and self.alive

    def _kill(self) -> None:
        self.loaded = False
        super()._kill()

    def voice_spec(self, tone: str) -> str:
        _, ex, cfg, temp = TONES.get(tone, TONES["bodraya"])
        return f"{self.paths['voices'] / folder(tone, self.model)}|{ex}|{cfg}|{temp}"

    def _start_locked(self) -> None:
        if self.alive:
            return
        p = self.paths
        self._log_file = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL
        folders = [folder("bodraya", self.model)] if self.one_voice else sorted({folder(t, self.model) for t in TONES})
        command = [str(p["exe"]), "--t3", str(p["t3"]), "--s3gen", str(p["s3gen"]), "--gpu", "99" if self.gpu else "0",
                   "--cfm-steps", str(self.cfm_steps), "--ctx", str(CONTEXT), "--threads", "4",
                   "--shared", "1" if self.one_voice else "0",
                   *[x for f in folders for x in ("--preload", str(p["voices"] / f))]]
        started = time.perf_counter()
        try:
            self._proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log_file,
                                          cwd=str(p["exe"].parent), env={**os.environ, "DD_KV_F16": KV_F16},
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                          | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        except OSError as error:
            raise XttsError("Chatterbox could not start.") from error
        try:
            ready = self._read(4, self.startup_timeout)
        except ValueError:
            ready = b""
        if ready != b"RDY1":
            self._kill()
            raise XttsError("Chatterbox did not load. See chatterbox.log.")
        self.last_used = time.monotonic()
        log.info("chatterbox ready in %.1f s (pid %s)", time.perf_counter() - started, self._proc.pid)
        self.loaded = True

    def load_voice(self, folder: str) -> None:  # all tones are loaded at start
        return

    def speak(self, text: str, voice: str, speed: float = 1.0) -> Iterator[np.ndarray]:
        """Chunks of float32 mono audio at 24 kHz. `voice` is a spec from voice_spec(). Nothing is cached."""
        text = text.strip()
        if not text:
            return
        started = time.perf_counter()
        first = None
        made = 0
        with self._lock:
            if not self.alive:
                log.info("chatterbox is not running; starting it")
                self._start_locked()
            proc = self._proc
            raw_voice, raw_text = voice.encode("utf-8"), text.encode("utf-8")
            try:
                proc.stdin.write(b"TTS1" + struct.pack("<II", int(speed * 1000), len(raw_voice)) + raw_voice
                                 + struct.pack("<I", len(raw_text)) + raw_text)
                proc.stdin.flush()
                got = []
                while True:
                    status = self._read(4, PHRASE_TIMEOUT)
                    if status == b"CHK1":
                        count = struct.unpack("<I", self._read(4, 10))[0]
                        got.append(np.frombuffer(self._read(count * 4, 60), np.float32).copy())
                    elif status == b"END1":
                        self.last_used = time.monotonic()
                        break
                    elif status == b"ERR1":
                        count = struct.unpack("<I", self._read(4, 10))[0]
                        message = self._read(count, 10).decode("utf-8", "replace")
                        if "cancelled" in message:  # a STOP of ours reached it in the middle: nothing to say, no error
                            self.last_used = time.monotonic()
                            got = []
                            break
                        raise XttsError("Chatterbox failed: " + message)
                    else:
                        self._kill()
                        raise XttsError("Chatterbox answered something unexpected.")
            except GeneratorExit:
                self.cancel()
                self._drain()
                raise
            except (OSError, struct.error, ValueError) as error:
                self._kill()
                raise XttsError("Chatterbox stopped answering.") from error
        # the server sends the take whole (batch mode), so the mumble is cut before anything plays
        # Turbo stops by itself: the trim tuned for the multilingual model cut its last words in 15 of 42 takes and
        # untrimmed they were all clean (2026-12-21, chatterbox-cpp/turbo_trim_check.py), so it loses only its silence.
        cut = trim_tail if self.model == "mtl" else (lambda a, _chars: trim_silence(a))
        audio = cut(np.concatenate(got), len(text)) if got else np.zeros(0, np.float32)
        first = time.perf_counter() - started
        made = len(audio)
        if made:
            yield audio
        self.last_timing = {"chars": len(text), "first_s": first, "total_s": time.perf_counter() - started,
                            "audio_s": made / RATE, "cut_s": sum(len(g) for g in got) / RATE - made / RATE}
