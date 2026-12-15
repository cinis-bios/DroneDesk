"""Audio -> speech detector -> GigaAM -> DroneDesk's decision, for phrases said in Russian, English or both.

    .venv\\Scripts\\python.exe scripts\\audio_check.py

The same path as a live microphone (100 ms blocks through the same Endpointer and NoiseGate, then the
real GigaAM, assistant and program list). The speech is synthetic (Piper voices); nothing is played or
recorded. Actions are recorded, never executed. For each phrase it prints what was heard, how long the
recognition took after the speaker stopped, and what DroneDesk would do.
"""

import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from piper import PiperVoice, SynthesisConfig  # noqa: E402

from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.catalog import Catalog  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings, data_dir  # noqa: E402
from dronedesk.entities import EntityStore  # noqa: E402
from dronedesk.latinize import Latinizer  # noqa: E402
from dronedesk.memory import AliasStore  # noqa: E402
from dronedesk.speech.stt import BLOCK, RATE, Endpointer, Listener, NoiseGate  # noqa: E402
from dronedesk.tools import build_registry, yandex_music  # noqa: E402
from dronedesk.tools.base import Result  # noqa: E402

# spoken as (russian part, english part), what DroneDesk should do
CASES = [
    ("нори открой", "discord", "apps.open"), ("нори открой ютуб", None, "web.open"),
    ("нори поставь на паузу", None, "media.pause"), ("нори убавь громкость", None, "volume.change"),
    ("нори сделай скриншот", None, "system.screenshot"), ("нори открой телеграм", None, "apps.open"),
    ("нори включи", "imagine dragons", "music.play"), ("нори включи", "believer", "music.play"),
    ("нори найди на ютубе", "iphone review", "web.youtube"), ("нори открой чат с мамой", None, "telegram.open_chat"),
    ("нори закрой дискорд", None, "apps.close"), ("нори включи мою волну", None, "music.wave"),
    ("нори открой", "virtual studio code", "apps.open"),
    ("нори поставь музыку", "imagine dragons", "music.play"), ("нори поставь музыку", "linkin park", "music.play"),
    ("нори найди на ютубе", "minecraft guide", "web.youtube"),
]


def speech(voice, text):
    a = np.concatenate([c.audio_float_array for c in voice.synthesize(text, syn_config=SynthesisConfig())])
    return a[np.linspace(0, len(a) - 1, int(len(a) * 16000 / voice.config.sample_rate)).astype(int)]


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Speaker:
    speaking = busy = False
    current_text = ""
    ready = True

    def say(self, *_a, **_k):
        pass

    def stop(self):
        pass


class Ui:
    def state_changed(self, _s):
        pass

    def bubble(self, *_a):
        pass


def main() -> None:
    settings = Settings.load()
    d = data_dir()
    catalog = Catalog(AliasStore(d / "aliases.json"), d / "apps-cache.json", Path.home() / "Pictures" / "DroneDesk")
    catalog.refresh_apps()
    engine = Engine(catalog, music="yandex" if yandex_music.installed() else "youtube")
    registry = build_registry(AliasStore(d / "aliases.json"), Path.home() / "Pictures" / "DroneDesk")
    entities = None if "--no-entities" in sys.argv else EntityStore(None)  # the built-in names only: the user's file is not read
    engine.entities = entities
    ran: list[str] = []
    for tool in registry.all():
        tool.handler = (lambda n: (lambda **p: (ran.append((n, p.get("query"))), Result.done("ok"))[1]))(tool.id)
    quiet = Settings.load()
    quiet.ai.enabled = False
    quiet.stt.diagnostic = False  # the saved settings may have the hearing check on, which executes nothing

    listener = Listener(settings.stt, lambda _t: None, lambda *_a: None, lambda _l: None, lambda m: print(m))
    listener.load_models()
    readers = {"gigaam": listener._read}
    if "--qwen" in sys.argv:  # Qwen3-ASR-1.7B alone (models/qwen3-asr-17); add --only-qwen to skip GigaAM
        from dronedesk.speech.qwen_asr import QwenAsr

        t0 = time.perf_counter()
        qwen = QwenAsr(settings.stt.qwen_model_path, language=next((a.split("=")[1] for a in sys.argv if a.startswith("--lang=")), ""))
        print(f"qwen loaded in {time.perf_counter() - t0:.1f} s")

        def qwen_read(pcm: bytes):
            return qwen.transcribe(np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0), {}

        qwen_read(np.zeros(16000, np.int16).tobytes())
        readers = {"qwen": qwen_read} if "--only-qwen" in sys.argv else {**readers, "qwen": qwen_read}
    if any(a.startswith("--ov") for a in sys.argv):  # Whisper large-v3-turbo (OpenVINO int8, models/whisper-ov); --ov=GPU or --ov=CPU
        import openvino_genai

        device = next((a.split("=")[1] for a in sys.argv if a.startswith("--ov=")), "GPU")
        t0 = time.perf_counter()
        whisper = openvino_genai.WhisperPipeline(str(ROOT / "models" / "whisper-ov"), device)
        print(f"whisper on {device}: loaded in {time.perf_counter() - t0:.1f} s")

        def whisper_read(pcm: bytes):
            audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
            out = whisper.generate(audio.tolist(), language="<|ru|>", task="transcribe")
            return str(out.texts[0]).strip(), {}

        whisper_read(np.zeros(16000, np.int16).tobytes())
        readers = {f"whisper-{device}": whisper_read} if "--only-ov" in sys.argv else {**readers, f"whisper-{device}": whisper_read}
    ru = PiperVoice.load(settings.voice.model_path)
    en = PiperVoice.load(str(ROOT.parent / "_archive" / "nori" / "resources" / "piper" / "en_US-amy-low.onnx"))
    rng = np.random.default_rng(7)
    right = {name: 0 for name in readers}
    total_time = {name: 0.0 for name in readers}
    for ru_part, en_part, want in CASES:
        a = speech(ru, ru_part)
        if en_part:
            a = np.concatenate([a, np.zeros(1600), speech(en, en_part)])
        a = a / np.max(np.abs(a)) * 0.3
        # a quiet room, a second of silence, the phrase, a second of silence - as the microphone delivers it
        x = np.concatenate([np.zeros(16000), a, np.zeros(16000)]) + rng.normal(0, 0.0003, 32000 + len(a))
        pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
        gate, ep, phrase = NoiseGate(settings.stt.sensitivity), Endpointer(), b""
        for i in range(0, len(pcm) - BLOCK * 2 + 1, BLOCK * 2):
            block = pcm[i:i + BLOCK * 2]
            samples = np.frombuffer(block, np.int16).astype(np.float32) / 32768
            if ep.feed(block, gate.update(float(np.sqrt(np.mean(samples * samples))))) == "end":
                phrase = ep.take()
        print(f"\n{(ru_part + ' ' + (en_part or '')).strip()!r}")
        for name, read in readers.items():
            t = time.perf_counter()
            heard, doubtful = read(phrase)
            took = time.perf_counter() - t
            ran.clear()
            assistant = Assistant(quiet, engine, registry, Speaker(), None, Ui(), ai=None, clock=Clock(), threaded=False,
                                  latinizer=None if "--no-respell" in sys.argv else Latinizer(settings.ai), entities=entities)
            assistant.state = State.WAITING
            assistant.on_final(heard, "", doubtful)
            did = ran[0][0] if ran else None
            query = ran[0][1] if ran and ran[0][1] else ""
            right[name] += did == want
            total_time[name] += took
            print(f"   {name:8} -> {heard!r:50} ({took:.2f}s)  {did} {query!r}  "
                  f"{'ok' if did == want else 'MISS (wanted ' + str(want) + ')'}  doubtful={sorted(doubtful)}")
    print()
    for name in readers:
        print(f"{name}: right decisions {right[name]}/{len(CASES)}, mean recognition {total_time[name] / len(CASES):.2f} s")


if __name__ == "__main__":
    main()
