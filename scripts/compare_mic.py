"""Say a phrase; see what GigaAM (DroneDesk's recogniser) and Whisper large-v3-turbo (OpenVINO, Iris Xe) each heard.
Live microphone; the audio stays in memory and is never saved or played.

    .venv\\Scripts\\python.exe scripts\\compare_mic.py

Close DroneDesk first (one microphone). Ctrl+C to stop. A phrase ends after 3 s of quiet.
For each phrase: the text and seconds of each model, and what DroneDesk would do with it (recorded, never executed).
"""

import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, ROOT.as_posix())

import openvino_genai  # noqa: E402

from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.catalog import Catalog  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings, data_dir  # noqa: E402
from dronedesk.memory import AliasStore  # noqa: E402
from dronedesk.speech import stt  # noqa: E402
from dronedesk.tools import build_registry, yandex_music  # noqa: E402
from dronedesk.tools.base import Result  # noqa: E402


class Nothing:
    speaking = busy = False
    current_text = ""
    ready = True

    def say(self, *_a, **_k):
        pass

    def stop(self):
        pass

    def state_changed(self, _s):
        pass

    def bubble(self, *_a):
        pass

    def __call__(self):
        return 1000.0


def decider():
    d = data_dir()
    catalog = Catalog(AliasStore(d / "aliases.json"), d / "apps-cache.json", Path.home() / "Pictures" / "DroneDesk")
    catalog.refresh_apps()
    engine = Engine(catalog, music="yandex" if yandex_music.installed() else "youtube")
    registry = build_registry(AliasStore(d / "aliases.json"), Path.home() / "Pictures" / "DroneDesk")
    ran: list = []
    for tool in registry.all():
        tool.handler = (lambda n: (lambda **p: (ran.append((n, p.get("query"))), Result.done("ok"))[1]))(tool.id)
    quiet = Settings.load()
    quiet.ai.enabled = False
    quiet.stt.diagnostic = False

    def decide(text: str) -> str:
        ran.clear()
        helper = Nothing()
        assistant = Assistant(quiet, engine, registry, helper, None, helper, ai=None, clock=helper, threaded=False)
        assistant.state = State.LISTENING  # as if the name was said: judge the command words
        assistant.on_final(text.strip())
        return f"{ran[0][0]} {ran[0][1] or ''}".strip() if ran else "-"

    return decide


class Probe(stt.Listener):
    whisper = None
    decide = None

    def _finished(self, pcm: bytes) -> None:
        audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        if len(audio) < 4800:
            return
        t = time.perf_counter()
        giga = self._recognize(pcm)
        t_giga = time.perf_counter() - t
        print(f"\n[{len(audio) / stt.RATE:.1f} с звука]", flush=True)
        print(f"  GigaAM  ({t_giga:4.1f} с): {giga!r:60} -> {self.decide(giga)}", flush=True)
        t = time.perf_counter()
        try:
            text = str(self.whisper.generate(audio.tolist(), language="<|ru|>", task="transcribe").texts[0]).strip()
        except Exception as error:  # noqa: BLE001
            text = f"(ошибка: {error})"
        print(f"  Whisper ({time.perf_counter() - t:4.1f} с): {text!r:60} -> {self.decide(text)}", flush=True)


def main() -> None:
    settings = Settings.load()
    probe = Probe(settings.stt, on_partial=lambda _t: None, on_final=lambda *_a: None, on_level=lambda _l: None,
                  on_error=lambda m: print("ОШИБКА:", m), on_ready=lambda: None)
    probe._endpointer = stt.Endpointer(end=30)
    probe.decide = decider()
    print("Загружаю Whisper на видеокарту (около 30 с)...", flush=True)
    probe.whisper = openvino_genai.WhisperPipeline(str(ROOT / "models" / "whisper-ov"), "GPU")
    probe.whisper.generate(np.zeros(16000, np.float32).tolist(), language="<|ru|>", task="transcribe")
    print("Загружаю GigaAM...", flush=True)
    probe.start()
    probe.open_mic()
    time.sleep(2)
    print("Готово. Говорите фразы (Ctrl+C - выход).", flush=True)
    try:
        while probe.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        probe.shutdown()


if __name__ == "__main__":
    main()
