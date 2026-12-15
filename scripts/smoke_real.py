"""Real end-to-end check: real engine, real tools, real Piper voice, real local LLM.

    .venv\\Scripts\\python.exe scripts\\smoke_real.py

Only the microphone is replaced - text is fed where Vosk's final result would
arrive. Everything after that is the production path. Uses only harmless
commands (time, current volume set to itself, what is playing, a screenshot
into the test data folder, one conversational question). You will hear DroneDesk.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DRONEDESK_DATA_DIR", str(Path(tempfile.gettempdir()) / "dronedesk-smoke"))

from dronedesk.ai import LocalAI  # noqa: E402
from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.catalog import Catalog  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings, data_dir  # noqa: E402
from dronedesk.memory import AliasStore  # noqa: E402
from dronedesk.speech.tts import Speaker  # noqa: E402
from dronedesk.tools import build_registry  # noqa: E402
from dronedesk.tools.system import get_volume  # noqa: E402


class Ui:
    def __init__(self):
        self.states, self.bubbles = [], []

    def state_changed(self, state):
        self.states.append((time.perf_counter(), state))

    def bubble(self, text, kind):
        self.bubbles.append((time.perf_counter(), kind, text))


def main() -> int:
    settings = Settings()
    data = data_dir()
    aliases = AliasStore(data / "aliases.json")
    catalog = Catalog(aliases, data / "apps-cache.json", data / "shots")
    registry = build_registry(aliases, data / "shots")
    ui = Ui()
    started = {"t": None}
    ended = threading.Event()
    speaker = Speaker(settings.voice, on_start=lambda: started.__setitem__("t", started["t"] or time.perf_counter()),
                      on_end=lambda _c: ended.set())
    t = time.perf_counter()
    speaker.load()
    print(f"voice load + warm-up: {(time.perf_counter() - t) * 1000:.0f} ms")
    ai = LocalAI(settings.ai)
    print(f"local AI status: {ai.check()}")
    assistant = Assistant(settings, Engine(catalog), registry, speaker, None, ui, ai=ai, threaded=False)
    assistant.state = State.WAITING
    volume = get_volume()

    cases = [
        ("нори который час", False),
        (f"нори громкость на {volume}", False),
        ("нори что сейчас играет", False),
        ("нори сделай скриншот", False),
        ("нори расскажи в двух словах что такое черная дыра", True),
    ]
    failures = 0
    for text, uses_ai in cases:
        started["t"] = None
        ended.clear()
        calls_before = len(ai.history)
        t0 = time.perf_counter()
        assistant.on_final(text)
        handled = time.perf_counter()
        ended.wait(timeout=120)
        first_audio = (started["t"] - t0) * 1000 if started["t"] else None
        said = [b[2] for b in ui.bubbles if b[0] >= t0 and b[1] in ("success", "error", "reply")]
        used_ai = len(ai.history) > calls_before
        ok = used_ai == uses_ai and first_audio is not None
        failures += not ok
        print(f"\n{'OK ' if ok else 'BAD'} {text!r}")
        print(f"    reply: {said[-1] if said else '-'}")
        print(f"    used local LLM: {used_ai} (expected {uses_ai})")
        print(f"    handled in: {(handled - t0) * 1000:.0f} ms   text -> first audio: "
              f"{first_audio:.0f} ms" if first_audio else "    no audio")
        time.sleep(0.3)
        assistant.awake_until = 0
        assistant.state = State.WAITING
    speaker.close()
    print(f"\n{len(cases) - failures}/{len(cases)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
