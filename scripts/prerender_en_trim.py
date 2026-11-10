"""Cleans finished English lines: cuts what Chatterbox says before or after the text. After a short line it sometimes
mumbles a repeat ("Opening YouTube. opening youtube"), too quiet for the check before RVC, which RVC then voices clearly;
with the dry reference clip it often breathes an "Ah" or "Uh" before the words. Takes it works on: the ones
prerender_en_check.py heard wrong, and the ones heard right but with an extra word at the start or end (the check lets one
extra word through on a long line). A cut is kept only when Whisper then hears the text with nothing before or after it,
ending on its last word. What this does not fix, prerender_en_chatterbox.py --redo-failed makes again.
Run prerender_en_check.py after it.

    .venv/Scripts/python.exe scripts/prerender_en_trim.py
"""
import difflib
import json
import os
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prerender_en_check import BASE, extra, verdict, whisper, words  # noqa: E402  (sets idle priority)


def quiet_frames(audio: np.ndarray, rate: int) -> np.ndarray:
    frame = rate // 50  # 20 ms
    loud = np.sqrt(np.mean(audio[: len(audio) // frame * frame].reshape(-1, frame) ** 2, axis=1))
    return loud < 0.06 * max(1e-6, float(loud.max()))


def pauses(audio: np.ndarray, rate: int) -> list[int]:
    """Where a tail can go: starts of pauses (120 ms and more below 6% of the loudest 20 ms) after the first 0.3 s."""
    frame, cuts, run = rate // 50, [], 0
    for i, q in enumerate(quiet_frames(audio, rate)):
        run = run + 1 if q else 0
        if run == 6 and (i - 5) * frame > 0.3 * rate:
            cuts.append((i - 5) * frame)
    return cuts


def heads(audio: np.ndarray, rate: int) -> list[int]:
    """Where a head can go: the ends of pauses (80 ms and more) in the first 1.5 s, less 40 ms of lead-in."""
    frame, cuts, run = rate // 50, [], 0
    quiet = quiet_frames(audio, rate)
    for i, q in enumerate(quiet[: int(1.5 * 50)]):
        if q:
            run += 1
        elif run >= 4 and any(not x for x in quiet[: i - run]):  # a pause after some sound, not the silence it starts with
            cuts.append(max(0, i * frame - int(0.04 * rate)))
            run = 0
        else:
            run = 0
    return cuts


def clean(written: str, heard: str, head_cut: bool) -> bool:
    """Heard as written, nothing before or after; it ends on the last word ("create a dot" once passed as "create a
    document") and starts on something like the first ("Sin's" for "Cyn's" is Whisper; a word cut in half is not)."""
    a, b = words(written), words(heard)
    if not b or not verdict(written, heard)[0] or any(extra(written, heard)) or b[-1] != a[-1]:
        return False
    return not head_cut or difflib.SequenceMatcher(None, a[0], b[0]).ratio() >= 0.6


def read(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768, w.getframerate()


def write(path: Path, audio: np.ndarray, rate: int) -> None:
    part = path.with_suffix(".part")
    with wave.open(str(part), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    os.replace(part, path)


def piece(audio: np.ndarray, rate: int, start: int, end: int) -> np.ndarray:
    out = audio[start:end].copy()
    fade = min(len(out), int(0.02 * rate))
    out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    if start:
        lead = min(len(out), int(0.015 * rate))
        out[:lead] *= np.linspace(0.0, 1.0, lead, dtype=np.float32)
    return out


def main() -> int:
    qc = json.loads((BASE / "qc.json").read_text(encoding="utf-8"))
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    hear, fixed, tried = whisper(), 0, 0
    for key, entry in qc.items():
        text = entry["text"]
        if not (BASE / f"{key}.wav").exists() or (entry["ok"] and not any(extra(text, entry["heard"]))):
            continue
        tried += 1
        audio, rate = read(BASE / f"{key}.wav")
        starts = [0] + heads(audio, rate)[:3]
        ends = [len(audio)] + [min(len(audio), cut + int(0.06 * rate)) for cut in pauses(audio, rate)[:6]]
        # the least cutting first: only the tail, then only the head, then both
        plans = [(0, e) for e in ends[1:]] + [(s, len(audio)) for s in starts[1:]] + [(s, e) for s in starts[1:] for e in ends[1:]]
        for start, end in plans:
            if end - start < int(0.3 * rate):
                continue
            cut = piece(audio, rate, start, end)
            heard = hear(cut, rate)
            if clean(text, heard, start > 0):
                write(BASE / f"{key}.wav", cut, rate)
                raw, raw_rate = read(BASE / "raw" / f"{key}.wav")  # the same cut on the take, so a later RVC pass agrees
                write(BASE / "raw" / f"{key}.wav", raw[int(start / rate * raw_rate): int(end / rate * raw_rate)], raw_rate)
                os.utime(BASE / f"{key}.wav")  # newer than the take: prerender_en_rvc.py leaves it alone
                fixed += 1
                if key in manifest:  # or --redo-failed takes a "BEST" take it no longer is for one still to make
                    manifest[key].update(ok=True, heard=heard, seconds=round(len(cut) / rate, 2))
                print(f"cut {start / rate:.2f}-{end / rate:.2f}s of {len(audio) / rate:.2f}s: {text!r} heard {heard!r}", flush=True)
                break
        else:
            print(f"no cut works: {text!r} (heard {entry['heard']!r})", flush=True)
    if fixed:
        (BASE / "manifest.json.part").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(BASE / "manifest.json.part", BASE / "manifest.json")
    print(f"cleaned {fixed} of {tried}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
