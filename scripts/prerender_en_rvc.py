"""Puts the drone's English RVC model (models/rvc/en/uzi) over each Chatterbox take in models/voices/uzi/lines_en/raw/,
writing <key>.wav next to it: the file the app plays.

    .venv/Scripts/python.exe scripts/prerender_en_rvc.py          # alongside prerender_en_chatterbox.py, until it finishes
    .venv/Scripts/python.exe scripts/prerender_en_rvc.py --once   # whatever is waiting, then stop

It works in batches (every BATCH_MINUTES, and at the end) and closes the RVC worker in between: the worker holds ~3.7 GB,
and DroneDesk itself, kept running, must not be pushed out to the page file - that made her slow to hear.
Idle priority; the worker inherits it.
"""
import ctypes
import os
import sys
import time
import wave
from pathlib import Path

_k = ctypes.windll.kernel32  # IDLE_PRIORITY_CLASS; the handle must be pointer-sized or the call silently fails
_k.GetCurrentProcess.restype = ctypes.c_void_p
_k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
assert _k.SetPriorityClass(_k.GetCurrentProcess(), 0x40), "could not lower the priority"

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nori.config import APP_DIR, MODELS_DIR, VoiceConfig  # noqa: E402
from nori.speech.rvc_client import OUT_RATE, RvcClient  # noqa: E402

BASE = ROOT / "models" / "voices" / "uzi" / "lines_en"
BATCH_MINUTES = 20


def pending() -> list[str]:
    return [f[:-4] for f in os.listdir(BASE / "raw") if f.endswith(".wav") and not (BASE / f).exists()]


def convert(keys: list[str]) -> int:
    client = RvcClient(VoiceConfig().rvc_python, str(MODELS_DIR / "rvc" / "en" / "uzi"), str(APP_DIR), 0, 2, None)
    client.start()
    made = 0
    try:
        for key in keys:
            raw = BASE / "raw" / f"{key}.wav"
            try:
                with wave.open(str(raw)) as w:
                    rate = w.getframerate()
                    audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
            except (OSError, EOFError, wave.Error):
                continue  # replaced while being read: the next batch takes it
            out = client.convert(audio, rate)
            part = BASE / f"{key}.part"
            with wave.open(str(part), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(OUT_RATE)
                w.writeframes((np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes())
            if raw.exists() and raw.stat().st_mtime <= part.stat().st_mtime:
                os.replace(part, BASE / f"{key}.wav")
                made += 1
            else:
                part.unlink(missing_ok=True)  # a newer take came while this one was converted
    finally:
        client.close()
    return made


def main(argv: list[str]) -> int:
    once = "--once" in argv
    last = 0.0
    while True:
        finished = (BASE / "STAGE1_DONE").exists()
        keys = pending()
        if keys and (once or finished or time.time() - last >= BATCH_MINUTES * 60):
            started = time.perf_counter()
            made = convert(keys)
            last = time.time()
            print(f"rvc: {made} lines in {time.perf_counter() - started:.0f} s, "
                  f"{sum(f.endswith('.wav') for f in os.listdir(BASE))} ready", flush=True)
            continue
        if once or (finished and not keys):
            return 0
        time.sleep(60)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
