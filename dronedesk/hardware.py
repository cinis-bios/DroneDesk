"""What this PC can run: the NVIDIA card, if there is one, and the choice that goes with it.

The choice is made by the card's memory, not its name (the same name is sold with different amounts). No NVIDIA card means
the program stays exactly as it was built: everything on the processor. Only the chat model and the drones' voices move to
a card; speech recognition stays on the processor.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

SMALL_LLM, BIG_LLM = "granite4.1:3b", "granite4.1:8b"
MIN_VRAM_MB = 3800  # a "4 GB" card reports 4096 MB, a laptop one sometimes a little less
BIG_LLM_VRAM_MB = 7600  # an "8 GB" card reports about 8188 MB


@dataclass(frozen=True)
class Gpu:
    name: str
    vram_mb: int


@dataclass(frozen=True)
class Plan:
    gpu: Gpu | None
    llm: str
    llm_download_gb: float
    voice_on_gpu: bool


def _nvidia_smi() -> str | None:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    fixed = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
    return str(fixed) if fixed.is_file() else None


def parse(listing: str) -> Gpu | None:
    """The largest card in "name, memory in MB" lines, as nvidia-smi prints them."""
    cards = []
    for line in listing.splitlines():
        name, _, memory = line.rpartition(",")
        if name.strip() and memory.strip().isdigit():
            cards.append(Gpu(name.strip(), int(memory.strip())))
    return max(cards, key=lambda card: card.vram_mb, default=None)


def detect() -> Gpu | None:
    """The NVIDIA card with the most memory, or None. Never raises: no card, no driver and a broken driver look alike."""
    program = _nvidia_smi()
    if not program:
        return None
    try:
        done = subprocess.run([program, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return parse(done.stdout) if done.returncode == 0 else None


def plan(gpu: Gpu | None) -> Plan:
    if gpu is None or gpu.vram_mb < MIN_VRAM_MB:
        return Plan(gpu, SMALL_LLM, 2.1, False)
    if gpu.vram_mb < BIG_LLM_VRAM_MB:
        return Plan(gpu, SMALL_LLM, 2.1, True)
    return Plan(gpu, BIG_LLM, 5.4, True)


def apply(settings, chosen: Plan) -> list[str]:
    """Put a plan into the settings; returns what changed. A chat model the user picked themselves is left alone."""
    changed = []
    if settings.ai.model in (SMALL_LLM, BIG_LLM) and settings.ai.model != chosen.llm:
        settings.ai.model = chosen.llm
        changed.append("ai.model")
    device = "auto" if chosen.voice_on_gpu else "cpu"
    if chosen.gpu is not None and settings.voice.device != device:
        settings.voice.device = device
        changed.append("voice.device")
    return changed
