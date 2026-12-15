"""Reads back each finished English line (models/voices/uzi/lines_en/<key>.wav) with Whisper on the graphics chip
(OpenVINO), and notes in qc.json whether what is heard is what was written. A take that fails is redone later by
prerender_en_chatterbox.py --redo-failed. Idle priority; runs alongside the renderer and stops when it has finished.

Run from dronedesk with .venv:  .venv/Scripts/python.exe scripts/prerender_en_check.py
"""
import ctypes
import difflib
import json
import os
import re
import sys
import time
import wave
from pathlib import Path

_k = ctypes.windll.kernel32  # IDLE_PRIORITY_CLASS; the handle must be pointer-sized or the call silently fails
_k.GetCurrentProcess.restype = ctypes.c_void_p
_k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
assert _k.SetPriorityClass(_k.GetCurrentProcess(), 0x40), "could not lower the priority"

import numpy as np  # noqa: E402
import openvino_genai  # noqa: E402
import soxr  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "models" / "voices" / os.environ.get("DRONEDESK_CHAR", "uzi") / "lines_en"
WHISPER = ROOT / "models" / "whisper-ov"
NUMBERS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight",
           "9": "nine", "10": "ten", "15": "fifteen", "20": "twenty", "30": "thirty", "60": "sixty"}


def say(text: str) -> str:
    """What the voice is given: the drone's letter said as a name (N is left as it is: "En" is heard as the word "in"). Chatterbox reads a bare "J" as "G" ("Serial Designation G")."""
    return re.sub(r"\bJ\b", "Jay", text)


def words(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("-", " ")
    return [NUMBERS.get(w, {"j": "jay", "j's": "jay's"}.get(w, w)) for w in re.sub(r"[^\w' ]", " ", text).split()]  # "J" is read as "Jay"


def verdict(written: str, heard: str) -> tuple[bool, float]:
    """Pass when most of it was heard and nothing much more: an extra phrase or a lost word is a failed take."""
    a, b = words(written), words(heard)
    ratio = difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
    slack = 1 if len(a) > 6 else 0  # a long line may differ by a word the recogniser split or joined; a short one may not
    least = 0.8 if len(a) > 2 else 0.6  # a word or two alone is often misheard ("Yeah?" as "Yael?"); a repeat still fails
    return ratio >= least and abs(len(b) - len(a)) <= slack, round(ratio, 3)


def extra(written: str, heard: str) -> tuple[bool, bool]:
    """(more heard before the text, more heard after it): an "Ah" breathed before it, a word mumbled after it."""
    ops = difflib.SequenceMatcher(None, words(written), words(heard)).get_opcodes()
    if not ops:
        return False, False
    first, last = ops[0], ops[-1]
    more = lambda op: op[0] == "insert" or (op[0] == "replace" and op[4] - op[3] > op[2] - op[1])  # noqa: E731
    return more(first) and first[3] == 0, more(last)


def strict(written: str, heard: str) -> tuple[bool, float]:
    """verdict, and nothing more heard before or after the text: on a long line verdict lets one extra word through,
    and with the dry reference clip that word was often an "Ah" before it, or a word mumbled after it."""
    ok, ratio = verdict(written, heard)
    return ok and not any(extra(written, heard)), ratio


def whisper():
    """Whisper on the graphics chip (OpenVINO), on the processor when the chip is not there."""
    for device in ("GPU", "CPU"):
        try:
            pipe = openvino_genai.WhisperPipeline(str(WHISPER), device)
            print("whisper on", device, flush=True)
            break
        except Exception as error:  # noqa: BLE001
            print("no", device, error, flush=True)
    config = pipe.get_generation_config()
    config.language, config.task = "<|en|>", "transcribe"
    def hear(audio: np.ndarray, rate: int) -> str:
        # with silence around it: on a clip that stops right on the last word Whisper invents more ("Is done. Is done.")
        audio = np.concatenate([np.zeros(int(0.2 * rate), np.float32), audio.astype(np.float32), np.zeros(int(0.4 * rate), np.float32)])
        return pipe.generate(soxr.resample(audio, rate, 16000).astype(np.float32).tolist(), config).texts[0].strip()
    return hear


def main() -> int:
    hear = whisper()
    qc_path = BASE / "qc.json"
    qc = json.loads(qc_path.read_text(encoding="utf-8")) if qc_path.exists() else {}
    for entry in qc.values():  # what was heard is kept: judged again by today's rule without listening again
        entry["ok"] = strict(entry["text"], entry["heard"])[0]
    first = True
    while True:
        finished = (BASE / "STAGE1_DONE").exists()
        manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
        todo = [k for k in manifest if (BASE / f"{k}.wav").exists()
                and qc.get(k, {}).get("mtime") != os.path.getmtime(BASE / f"{k}.wav")]
        for key in todo:
            path = BASE / f"{key}.wav"
            with wave.open(str(path)) as w:
                rate = w.getframerate()
                audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
            heard = hear(audio, rate)
            ok, ratio = strict(manifest[key]["text"], heard)
            qc[key] = {"text": manifest[key]["text"], "heard": heard, "ok": ok, "ratio": ratio, "mtime": os.path.getmtime(path)}
            if not ok:
                print(f"FAILED {ratio}: {manifest[key]['text']!r} heard {heard!r}", flush=True)
        if todo or first:
            first = False
            (BASE / "qc.json.part").write_text(json.dumps(qc, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(BASE / "qc.json.part", qc_path)
            bad = sum(not v["ok"] for v in qc.values())
            print(f"checked {len(qc)}, failed {bad}", flush=True)
        if finished and not todo:
            return 0
        time.sleep(60)


if __name__ == "__main__":
    sys.exit(main())
