"""GigaAM-Multilingual (Russian + English, ONNX int8, CPU) on the same phrases as the Whisper/Parakeet benchmarks.

    .venv\\Scripts\\python.exe scripts\\gigaam_bench.py

Synthetic speech
(Piper voices), so it compares the models, not the accuracy on your own voice. Nothing is recorded or played.
"""

import sys
import time
from pathlib import Path

import numpy as np
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import onnx_asr  # noqa: E402
from piper import PiperVoice  # noqa: E402

from dronedesk.config import Settings  # noqa: E402

CASES = [("включи", "imagine dragons", "включи imagine dragons"), ("включи", "believer", "включи believer"),
         ("найди на ютубе", "iPhone review", "найди на ютубе iphone review"), ("открой", "discord", "открой discord"),
         ("включи", "the weeknd blinding lights", "включи the weeknd blinding lights"),
         ("поставь", "linkin park numb", "поставь linkin park numb"), ("найди", "how to cook pasta", "найди how to cook pasta")]


def speech(voice, text):
    from piper import SynthesisConfig

    a = np.concatenate([c.audio_float_array for c in voice.synthesize(text, syn_config=SynthesisConfig())])
    return a[np.linspace(0, len(a) - 1, int(len(a) * 16000 / voice.config.sample_rate)).astype(int)]


def wer(ref, hyp):
    norm = lambda t: " ".join("".join(c.lower() if c.isalnum() or c == " " else " " for c in t).split())  # noqa: E731
    r, h = norm(ref).split(), norm(hyp).split()
    d = [[i + j if i * j == 0 else 0 for j in range(len(h) + 1)] for i in range(len(r) + 1)]
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (r[i - 1] != h[j - 1]))
    return d[-1][-1] / max(1, len(r))


PURE = [("открой ютуб", "ru"), ("поставь на паузу", "ru"), ("убавь громкость", "ru"), ("сделай скриншот", "ru"),
        ("включи мою волну", "ru"), ("открой чат с мамой", "ru"), ("нори открой телеграм", "ru"), ("эй нори", "ru"),
        ("открой пожалуйста ютуб", "ru"), ("закрой дискорд", "ru"),
        ("include imagine dragons", "en"), ("open discord", "en")]


def clips():
    settings = Settings.load()
    ru = PiperVoice.load(settings.voice.model_path)
    en = PiperVoice.load(str(ROOT.parent / "_archive" / "nori" / "resources" / "piper" / "en_US-amy-low.onnx"))
    out = []
    for ru_part, en_part, expected in CASES:
        a = np.concatenate([speech(ru, ru_part), np.zeros(1600), speech(en, en_part)])
        out.append(("mixed", expected, a))
    for text, lang in PURE:
        out.append(("ru" if lang == "ru" else "en", text, speech(ru if lang == "ru" else en, text)))
    result = []
    rng = np.random.default_rng(1)
    for kind, text, a in out:
        a = a / np.max(np.abs(a)) * 0.3
        x = np.concatenate([np.zeros(8000), a, np.zeros(16000)]) + rng.normal(0, 0.0003, 24000 + len(a))
        result.append((kind, text, x.astype(np.float32)))
    return result


def load(name, path, **kw):
    proc = psutil.Process()
    before = proc.memory_info().rss
    t = time.perf_counter()
    model = onnx_asr.load_model(name, str(path), quantization="int8", providers=["CPUExecutionProvider"], **kw)
    print(f"{name}: load {time.perf_counter() - t:.1f}s, +{(proc.memory_info().rss - before) / 2**20:.0f} MB RAM")
    return model


def main() -> None:
    data = clips()
    models = {"GigaAM-ML": load("gigaam-multilingual-ctc", ROOT / "models" / "gigaam-ml")}
    stats = {name: {"mixed": [], "ru": [], "en": [], "t": []} for name in models}
    for name, model in models.items():
        model.recognize(data[0][2], sample_rate=16000)
    for kind, expected, x in data:
        row = f"{kind:5} {expected!r:40}"
        for name, model in models.items():
            t = time.perf_counter()
            hyp = model.recognize(x, sample_rate=16000)
            stats[name]["t"].append(time.perf_counter() - t)
            stats[name][kind].append(wer(expected, hyp))
            row += f"\n         {name:9} -> {hyp!r}"
        print(row)
    print()
    for name, s in stats.items():
        print(f"{name}: word errors mixed {100 * np.mean(s['mixed']):.0f}%, Russian {100 * np.mean(s['ru']):.0f}%, "
              f"English {100 * np.mean(s['en']):.0f}%; {np.mean(s['t']):.2f}s per phrase")


if __name__ == "__main__":
    main()
