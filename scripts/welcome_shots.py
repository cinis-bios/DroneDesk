"""Screenshots of every welcome-setup page, as a new user on this laptop would see them. Nothing is downloaded and the
real settings are never touched: a temporary data folder, a fake installer and a fake "what is installed".

    .venv\\Scripts\\python.exe scripts\\welcome_shots.py [out folder]   (default docs/welcome-evidence)
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DRONEDESK_DATA_DIR"] = tempfile.mkdtemp(prefix="dronedesk-welcome-")

from PySide6.QtWidgets import QApplication  # noqa: E402

from dronedesk import hardware  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.setup import catalog, installer, pc  # noqa: E402
from dronedesk.ui import welcome  # noqa: E402


def laptop() -> pc.Pc:
    return pc.Pc(cpu="11th Gen Intel(R) Core(TM) i7-1185G7 @ 3.00GHz", cores=4, threads=8, ram_gb=15.8,
                 graphics=["Intel(R) Iris(R) Xe Graphics"], nvidia=None, disk_free_gb=41.0, tier="light")


def gamer() -> pc.Pc:
    return pc.Pc(cpu="AMD Ryzen 7 7800X3D 8-Core Processor", cores=8, threads=16, ram_gb=32,
                 graphics=["NVIDIA GeForce RTX 4070"], nvidia=hardware.Gpu("NVIDIA GeForce RTX 4070", 12282), disk_free_gb=620, tier="high")


class FakeInstaller:
    """Pretends to download: progress for each file-backed part, Ollama missing for the chat model."""

    def __init__(self, parts, on_event, cancel=None, **_):
        self.parts, self.on_event, self.cancel = catalog.needs(parts), on_event, cancel

    def run(self):
        results = {}
        for part_id in self.parts:
            part = catalog.BY_ID[part_id]
            if part.kind == "ollama":
                self.on_event(installer.Event(part_id, "failed", text=("Ollama не установлена.", "Ollama isn't installed. Install it from ollama.com and press Retry."), code="no_ollama"))
                results[part_id] = "failed"
                continue
            total = part.download_mb * 2**20
            for step in range(1, 6):
                time.sleep(0.05)
                self.on_event(installer.Event(part_id, "working", total * step // 5, total, (part.files[0].target.split("/")[-1],) * 2 if part.files else ("", "")))
            self.on_event(installer.Event(part_id, "done"))
            results[part_id] = "done"
        return results


def settle(app: QApplication, seconds: float = 1.6) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def shoot(app, out: Path, prefix: str, look, language: str, pages, installed=lambda part, root=None: False,
          size=(1080, 720)) -> None:
    settings = Settings()
    settings.ui.language = language
    window = welcome.Welcome(settings, look=look, make_installer=FakeInstaller, installed=installed)
    window._mic_on = lambda on: None  # never opens the real microphone
    if window.answers.language != language:
        window.lang.setCurrentIndex(0 if language == "ru" else 1)
    window.resize(*size)
    window.show()
    settle(app, 2.0)
    for page in pages:
        if page == welcome.YOU:
            window.name_edit.setText("Alex")
            window._named()
        window._go(page)
        settle(app, 2.4 if page == welcome.INSTALL else 1.6)
        window.grab().save(str(out / f"{prefix}-{page}-{welcome.STEPS[min(page, 5)][1].lower().replace(' ', '-') if page < 6 else 'done'}.png"))
    window.close()


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "welcome-evidence"
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    pages = range(7)
    shoot(app, out, "en-laptop", laptop, "en", pages)
    shoot(app, out, "ru-laptop", laptop, "ru", (welcome.PC, welcome.PACKAGE))
    shoot(app, out, "en-gamer", gamer, "en", (welcome.PC, welcome.PACKAGE),
          installed=lambda part, root=None: part.id == "rvc_voices")
    # a 1366x768 laptop at 125 %: what is left after the taskbar
    shoot(app, out, "small-laptop", laptop, "ru", (welcome.YOU, welcome.PC, welcome.PACKAGE), size=(1060, 560),
          installed=lambda part, root=None: part.id == "stt_qwen")
    print("saved to", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
