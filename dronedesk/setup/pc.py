"""What this PC is, in the words the welcome window shows: processor, memory, graphics, free disk. Never raises."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .. import hardware, tiers


@dataclass
class Pc:
    cpu: str = ""
    cores: int = 0  # physical
    threads: int = 0
    ram_gb: float = 0.0
    graphics: list[str] = field(default_factory=list)  # every video adapter Windows lists
    nvidia: hardware.Gpu | None = None
    disk_free_gb: float = 0.0  # on the drive the program (and its models) is on
    tier: str = "light"

    @property
    def summary(self) -> str:
        return f"{self.cpu or 'CPU'} · {self.ram_gb:.0f} GB · {', '.join(self.graphics) or '-'}"


def _cpu_name() -> str:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return " ".join(str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).split())
    except OSError:
        return ""


def _cores() -> tuple[int, int]:
    threads = os.cpu_count() or 0
    try:
        import psutil

        return psutil.cpu_count(logical=False) or threads, threads
    except ImportError:
        return threads, threads


def _graphics() -> list[str]:
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-Command",
                               "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name | ConvertTo-Json"],
                              capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        names = json.loads(done.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    names = [names] if isinstance(names, str) else names
    # virtual adapters (remote desktop, display mirroring) say nothing about what the PC can run
    return [n for n in names if isinstance(n, str) and not any(w in n.lower() for w in ("basic display", "remote", "virtual", "mirror"))]


def look(folder: Path | None = None, graphics=_graphics, nvidia=hardware.detect) -> Pc:
    folder = folder or Path(__file__).resolve().parents[2]
    pc = Pc(cpu=_cpu_name(), ram_gb=round(tiers.ram_gb(), 1), graphics=graphics(), nvidia=nvidia())
    pc.cores, pc.threads = _cores()
    try:
        pc.disk_free_gb = shutil.disk_usage(folder).free / 2**30
    except OSError:
        pass
    pc.tier = tiers.pick(pc.ram_gb, pc.nvidia, pc.cores)
    return pc
