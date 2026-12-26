"""Performance tiers: which voice engines and chat model this PC gets (docs/VOICE_TIERS_PLAN.md, 2026-12-22).

Light  - fast voices: Piper with the drone's RVC model, in both languages. Chatterbox and XTTS never load.
Medium - expressive voices: Chatterbox Turbo + RVC in English, XTTS in Russian.
High   - the same voices on an NVIDIA card, and the bigger chat model.

Every tier keeps the drones' own voices (RVC) and the lines rendered ahead of time. This module is the one place that knows
what a tier uses; the rest of the program asks it and never looks at the hardware itself.

A tier is applied once, when it changes (performance.applied remembers the last one): a voice the user picks by hand
afterwards (the tray menu) stays theirs until the tier is changed again.
"""

from __future__ import annotations

import ctypes
import logging
from dataclasses import dataclass

from . import hardware

log = logging.getLogger("dronedesk.tiers")

NAMES = ("light", "medium", "high")
CHOICES = ("auto", *NAMES)
MEDIUM_RAM_GB = 24  # this laptop has 16 GB and could not hold Chatterbox, RVC, XTTS, the recogniser and the chat model at once


@dataclass(frozen=True)
class Tier:
    name: str
    voice_backend: str  # VoiceConfig.backend: "rvc" = Piper + the drone's RVC model, "xtts" = XTTS in Russian, RVC in English
    chatterbox: str  # VoiceConfig.chatterbox: "off" | "new"
    llm: str


TIERS = {
    "light": Tier("light", "rvc", "off", hardware.SMALL_LLM),
    "medium": Tier("medium", "xtts", "new", hardware.SMALL_LLM),
    "high": Tier("high", "xtts", "new", hardware.BIG_LLM),
}


def ram_gb() -> float:
    """Installed memory in GB (0 when Windows does not say)."""

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong), ("page_avail", ctypes.c_ulonglong),
                    ("virtual_total", ctypes.c_ulonglong), ("virtual_avail", ctypes.c_ulonglong),
                    ("extended", ctypes.c_ulonglong)]

    try:
        status = Status()
        status.length = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.total / 2**30
    except (AttributeError, OSError):
        pass
    return 0.0


MEDIUM_CPU_CORES = 8  # without an NVIDIA card the expressive voices run on the processor: memory alone is not enough
# (measured 2026-12: Chatterbox Turbo on a 4-core i7-1185G7 took 6-30 s per reply even with memory to spare)


def cores() -> int:
    """Physical processor cores; 0 when unknown (then memory alone decides, as before)."""
    try:
        import psutil

        return psutil.cpu_count(logical=False) or 0
    except Exception:  # noqa: BLE001
        return 0


def pick(ram: float, gpu: hardware.Gpu | None, cpu_cores: int = 0) -> str:
    """The tier for this much memory, this NVIDIA card (None: no card) and this many physical cores (0: unknown)."""
    if gpu is not None and gpu.vram_mb >= hardware.BIG_LLM_VRAM_MB:
        return "high"
    if gpu is not None and gpu.vram_mb >= hardware.MIN_VRAM_MB:
        return "medium"
    if ram >= MEDIUM_RAM_GB and (cpu_cores == 0 or cpu_cores >= MEDIUM_CPU_CORES):
        return "medium"
    return "light"


def detect() -> str:
    gpu, ram, count = hardware.detect(), ram_gb(), cores()
    chosen = pick(ram, gpu, count)
    log.info("this PC: %.0f GB memory, %s cores, %s -> %s", ram, count or "?",
             f"{gpu.name} {gpu.vram_mb} MB" if gpu else "no NVIDIA card", chosen)
    return chosen


def resolve(settings, detect_impl=detect) -> str:
    """The tier in force: the user's choice, or (auto) what this PC was found to be. Detection runs once and is kept."""
    perf = settings.performance
    if perf.tier in NAMES:
        return perf.tier
    if perf.detected not in NAMES:
        perf.detected = detect_impl()
    return perf.detected


def voice_ok(settings, backend: str) -> bool:
    """Is this voice engine installed (its environment and models)? A tier never switches to one that is not: a new
    install without the drone voices would otherwise be left silent (check_voice refuses, and nothing speaks)."""
    import copy

    from .speech.tts import VoiceError, check_voice

    trial = copy.copy(settings.voice)
    trial.backend = backend
    try:
        check_voice(trial)
        return True
    except (VoiceError, OSError):
        return False


def apply(settings, name: str, voice_ok=voice_ok) -> list[str]:
    """Put a tier into the settings; returns what changed. A chat model the user picked themselves is left alone, and
    a voice engine that is not installed is never chosen: the next lighter one that is (in the end plain Piper)."""
    tier, changed = TIERS[name], []
    voice = settings.voice
    if voice.backend != "piper" and voice.backend != tier.voice_backend:  # "piper" (no drone voice) is the user's own choice
        wanted = next((b for b in dict.fromkeys((tier.voice_backend, "rvc")) if voice_ok(settings, b)), "piper")
        if wanted != voice.backend:
            voice.backend = wanted
            changed.append("voice.backend")
    if voice.chatterbox != tier.chatterbox:
        voice.chatterbox = tier.chatterbox
        changed.append("voice.chatterbox")
    if settings.ai.model in (hardware.SMALL_LLM, hardware.BIG_LLM) and settings.ai.model != tier.llm:
        settings.ai.model = tier.llm
        changed.append("ai.model")
    if settings.performance.applied != name:
        settings.performance.applied = name
        changed.append("performance.applied")
    return changed


def settle(settings, detect_impl=detect, voice_ok=voice_ok) -> tuple[str, list[str]]:
    """At start: the tier in force, applied if it is not the one applied last time. (tier, what changed)."""
    name = resolve(settings, detect_impl)
    if settings.performance.applied == name:
        return name, []
    changed = apply(settings, name, voice_ok)
    log.info("performance tier %s applied: %s", name, ", ".join(changed) or "nothing to change")
    return name, changed


LABELS = {"auto": ("Авто", "Auto"), "light": ("Лёгкий", "Light"), "medium": ("Средний", "Medium"), "high": ("Высокий", "High")}


def label(name: str) -> tuple[str, str]:
    """(Russian, English) name of a tier or of "auto"."""
    return LABELS.get(name, (name, name))


def lower(name: str) -> str | None:
    index = NAMES.index(name)
    return NAMES[index - 1] if index else None
