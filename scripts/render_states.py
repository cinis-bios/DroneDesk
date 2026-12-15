"""Renders the avatar in every UI state to one PNG sheet, offscreen (no window, no audio).

    .venv\\Scripts\\python.exe scripts\\render_states.py out.png [--builtin]

Shows the character installed in DroneDesk's data folder; --builtin forces the drawn placeholder instead.
"""

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dronedesk.assistant import State  # noqa: E402
from dronedesk.config import data_dir  # noqa: E402
from dronedesk.ui.avatar import Avatar  # noqa: E402

app = QApplication([])
args = [a for a in sys.argv[1:] if not a.startswith("--")]
out = Path(args[0] if args else "states.png")
# name, state, loudness 0..1, seconds already spent in the state
cases = [("спит", State.SLEEPING, 0.0, 9), ("ожидание", State.WAITING, 0.0, 9), ("слушаю", State.LISTENING, 0.6, 9),
         ("обработка", State.THINKING, 0.0, 0.2), ("долго думает", State.THINKING, 0.0, 3),
         ("говорю", State.SPEAKING, 0.7, 9), ("ошибка", State.ERROR, 0.0, 9)]
avatar = Avatar(180, "full", None if "--builtin" in sys.argv else data_dir(), next((a.split("=")[1] for a in sys.argv if a.startswith("--avatar=")), "uzi"))
width, height = avatar.width(), avatar.height()
sheet = QImage(width * len(cases), height, QImage.Format_ARGB32)
sheet.fill(QColor("#1d1b24"))
painter = QPainter(sheet)
for i, (_name, state, level, spent) in enumerate(cases):
    avatar.set_state(state)
    avatar._entered = time.perf_counter() - spent
    for _ in range(30):  # let the colour and loudness settle
        avatar.mic_level = avatar.voice_level = level
        avatar._tick()
    painter.drawImage(i * width, 0, avatar.grab().toImage())
painter.end()
sheet.save(str(out))
print("saved", out, f"({'character' if avatar.rig else 'placeholder'}, {width}x{height})", [c[0] for c in cases])
