"""Renders the drone's English lines ahead of time: Chatterbox in her real voice, each of her own lines in the tone of its
situation (scripts/uzi_tone_layout.py: reference clip + exaggeration/cfg/temperature), everything else in variant K. prerender_en_rvc.py then puts her RVC model over each, and the app plays the result instead of
synthesising the sentence (dronedesk/speech/tts.py, ready_line).

    .venv/Scripts/python.exe scripts/prerender_en_lines.py                 # the list: command replies first, then her lines
    .venv-chatterbox/Scripts/python.exe scripts/prerender_en_chatterbox.py  # this
    .venv/Scripts/python.exe scripts/prerender_en_rvc.py                   # alongside: RVC over each finished take

Each take is read back by Whisper on the graphics chip; one that says more or less than was written (Chatterbox repeats the
end of a short line: "Done. Done.") is made again, up to TAKES times, and the best is kept. Resumable: what is done and was
heard right is skipped. --redo-failed also redoes what prerender_en_check.py heard wrong after RVC.
--batch-only (with --redo-failed): only the lines the last normal run voiced (its batch.json). Without it every line heard
wrong is redone, also older ones the user kept: that re-recorded 9 of N's, V's, J's and Cyn's on 2026-12-25.
Runs at idle priority: whatever DroneDesk needs (her hearing above all) takes the processor first."""
import ctypes
import json
import os
import sys
import time
import wave
from pathlib import Path

os.environ.setdefault("TQDM_DISABLE", "1")  # its progress bar for every line filled the log
sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a line with "é" in it stopped the night run (cp1251 log)
_k = ctypes.windll.kernel32  # IDLE_PRIORITY_CLASS; the handle must be pointer-sized or the call silently fails
_k.GetCurrentProcess.restype = ctypes.c_void_p
_k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
assert _k.SetPriorityClass(_k.GetCurrentProcess(), 0x40), "could not lower the priority"

import numpy as np  # noqa: E402
import torch  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prerender_en_check import say, strict, verdict, whisper, words  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import importlib  # noqa: E402

CHAR = os.environ.get("DRONEDESK_CHAR", "uzi")  # which drone: her tone layout, her folders
_layout = importlib.import_module(f"{CHAR}_tone_layout")
BODRAYA, TONES, tone_of_filled = _layout.BODRAYA, _layout.TONES, _layout.tone_of_filled

torch.set_num_threads(4)
from chatterbox.mtl_tts import ChatterboxMultilingualTTS  # noqa: E402

BASE = str(Path(__file__).resolve().parents[1] / "models" / "voices" / CHAR / "lines_en") + "/"
REFS = Path(__file__).resolve().parents[2] / "voice-data" / f"{CHAR}_en" / "refs"
TAKES = 3
# lines Chatterbox cannot say: no audio at all ("When?", "What."), or "Hi!" that RVC turns into "Bye."; and one with a
# Russian word filled in by mistake. The app says them live.
SKIP = {"When?", "What.", "Hi!", "Opening браузер."}
TONE = tone_of_filled()  # her own lines in the tone of their situation (scripts/uzi_tone_layout.py); the rest: bodraya

lines = json.load(open(BASE + "lines.json", encoding="utf-8"))
mpath = BASE + "manifest.json"
manifest = json.load(open(mpath, encoding="utf-8")) if os.path.exists(mpath) else {}
# kept: takes that were heard right when they were made (the first ones of the night were not read back at all)
tone_of = {item["key"]: TONE.get(item["text"], BODRAYA) for item in lines}
# kept: takes in the tone the layout wants (the first night's ones, without "tone", are all bodraya: variant K)
manifest = {k: v for k, v in manifest.items() if v.get("ok") and "heard" in v and os.path.exists(BASE + f"raw/{k}.wav")
            and v.get("tone", BODRAYA) == tone_of.get(k, BODRAYA)}
REDO = "--redo-failed" in sys.argv
old = {}
BATCH_ONLY = "--batch-only" in sys.argv
batch = set(json.load(open(BASE + "batch.json", encoding="utf-8"))) if BATCH_ONLY and os.path.exists(BASE + "batch.json") else set()
if REDO and os.path.exists(BASE + "qc.json"):
    failed = {k for k, v in json.load(open(BASE + "qc.json", encoding="utf-8")).items() if not v["ok"]}
    if BATCH_ONLY:
        failed &= batch  # the others keep their takes and their manifest entries
    old = {k: manifest.pop(k) for k in failed if k in manifest}  # kept when no new take is heard right either
    print(f"redoing {len(failed)} takes heard wrong after RVC", flush=True)
SEED = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 17 if REDO else 7  # --seed: other takes than last time

hear = whisper()
model = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
_conds = {"tone": None}


def use_tone(tone: str) -> None:
    """Her reference clip for this tone, prepared only when the tone changes (the lines are sorted by tone)."""
    if _conds["tone"] != tone:
        ref, exaggeration, _, _ = TONES[tone]
        model.prepare_conditionals(str(REFS / ref), exaggeration=exaggeration)
        _conds["tone"] = tone


_inference = model.t3.inference
_cap = {"tokens": 1000, "hit": False}


def _capped(**kw):
    """Chatterbox asks for up to 1000 speech tokens (40 s) for any line; on a short one it can wander that long. The cap
    follows the text, and a take that reaches it is a failed take, not a line."""
    kw["max_new_tokens"] = _cap["tokens"]
    out = _inference(**kw)
    _cap["hit"] = out.shape[-1] >= _cap["tokens"] - 1
    return out


model.t3.inference = _capped


def fits(seconds: float, text: str) -> bool:
    """Long enough to hold the words, short enough to be nothing else: ~0.085 s a character, with room for a short line."""
    n = len(text)
    return 0.04 * n + 0.2 <= seconds <= 0.13 * n + 0.9


def pauses(audio: np.ndarray, rate: int) -> list[int]:
    """Where the take could be cut: the starts of pauses (120 ms and more of near silence) after its first 0.3 s."""
    frame = rate // 50  # 20 ms
    loud = np.sqrt(np.mean(audio[: len(audio) // frame * frame].reshape(-1, frame) ** 2, axis=1))
    quiet = loud < 0.06 * max(1e-6, float(loud.max()))
    cuts, run = [], 0
    for i, q in enumerate(quiet):
        run = run + 1 if q else 0
        if run == 6 and (i - 5) * frame > 0.3 * rate:  # 6 frames = 120 ms
            cuts.append((i - 5) * frame)
    return cuts


def trimmed(audio: np.ndarray, text: str):
    """The take cut at the first pause after which it says just the text (Chatterbox repeats the end of a short line:
    "Done. Done."), with a short fade; None when no cut does."""
    rate = model.sr
    for cut in pauses(audio, rate)[:5]:
        end = min(len(audio), cut + int(0.06 * rate))
        piece = audio[:end].copy()
        fade = min(len(piece), int(0.02 * rate))
        piece[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        if not fits(len(piece) / rate, text):
            continue
        heard = hear(piece, rate)
        if verdict(text, heard)[0] and words(heard)[-1:] == words(text)[-1:]:  # a cut must keep the last word
            return piece, heard
    return None


def take(text: str, seed: int, tone: str, retake: bool = False):
    """(audio, heard, ok, badness) for one take, or None when the model gave nothing. The first take is variant K as
    chosen by ear; a retake samples cooler (temperature 0.6: fewer repeats) under a tighter cap, so a line that wanders
    costs less time."""
    torch.manual_seed(seed)
    _, exaggeration, cfg, temperature = TONES[tone]
    # 25 speech tokens a second
    _cap["tokens"] = int(25 * (0.10 * len(text) + 0.8)) + 10 if retake else int(25 * (0.13 * len(text) + 1.2)) + 10
    try:
        audio = model.generate(say(text), language_id="en", exaggeration=exaggeration, cfg_weight=cfg,
                               temperature=temperature - 0.2 if retake else temperature).squeeze(0).cpu().numpy()
    except Exception as error:  # noqa: BLE001 - an empty token stream: a failed take
        print("   take failed:", type(error).__name__, flush=True)
        return None
    if audio.size < 2400 or float(np.abs(audio).max()) <= 0.05:
        return None
    seconds = len(audio) / model.sr
    heard = hear(audio, model.sr)
    right, ratio = strict(text, heard)
    capped = _cap["hit"]
    if not (right and fits(seconds, text) and not capped):
        cut = trimmed(audio, text)  # the words, then a pause, then a repeat or wandering: keep the words
        if cut is not None:
            audio, heard = cut
            seconds, right, ratio, capped = len(audio) / model.sr, True, 1.0, False
    ok = right and fits(seconds, text) and not capped
    badness = 0.0 if ok else (1 - ratio) + (0 if fits(seconds, text) else 0.5) + (10 if capped else 0)
    return audio, heard, ok, badness


def save(key: str, text: str, audio: np.ndarray, heard: str, ok: bool, tries: int, tone: str) -> None:
    tmp = BASE + f"raw/{key}.part"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(model.sr)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    if os.path.exists(BASE + f"{key}.wav"):
        os.remove(BASE + f"{key}.wav")  # the older take after RVC: prerender_en_rvc.py makes it again from this one
    os.replace(tmp, BASE + f"raw/{key}.wav")
    manifest[key] = {"text": text, "seconds": round(len(audio) / model.sr, 2), "ok": ok, "tries": tries, "heard": heard, "tone": tone}
    json.dump(manifest, open(mpath + ".part", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for attempt in range(60):  # on Windows the replace fails while the RVC or check script has the manifest open for reading
        try:
            os.replace(mpath + ".part", mpath)
            break
        except PermissionError:
            time.sleep(0.5)
    else:
        os.replace(mpath + ".part", mpath)


if os.path.exists(BASE + "STAGE1_DONE"):
    os.remove(BASE + "STAGE1_DONE")
started, done = time.perf_counter(), 0
order = list(TONES)
todo = sorted((item for item in lines if item["key"] not in manifest and item["text"] not in SKIP
               and (not BATCH_ONLY or item["key"] in batch)),
              key=lambda item: order.index(tone_of[item["key"]]))
if not REDO:  # what this run voices: the batch a later --redo-failed --batch-only may redo
    json.dump([item["key"] for item in todo], open(BASE + "batch.json", "w", encoding="utf-8"))
print(f"{len(lines)} lines, {len(todo)} to voice:", {t: sum(tone_of[i["key"]] == t for i in todo) for t in order}, flush=True)
for n, item in enumerate(todo, 1):
    key, text = item["key"], item["text"]
    tone = tone_of[key]
    use_tone(tone)
    best, tries = None, 0
    for attempt in range(TAKES):
        tries = attempt + 1
        result = take(text, SEED + attempt, tone, retake=attempt > 0)
        if result is not None and (best is None or result[3] < best[3]):
            best = result
        if best is not None and best[2]:
            break
    if REDO and key in old and (best is None or not best[2]):
        manifest[key] = old[key]
        print(f"[{n}/{len(todo)}] KEPT the old take, no new one heard right: {text}", flush=True)
        continue
    if best is None:
        print(f"[{n}/{len(todo)}] SKIPPED, no audio in {TAKES} takes: {text}", flush=True)
        continue
    audio, heard, ok, _ = best
    save(key, text, audio, heard, ok, tries, tone)
    done += 1
    spent = time.perf_counter() - started
    flag = "ok  " if ok else "BEST"
    print(f"[{n}/{len(todo)}] {flag} {tone[:4]} takes={tries} {len(audio) / model.sr:.1f}s  {spent / 60:.0f} min, about "
          f"{(len(todo) - n) * spent / done / 60:.0f} min left | {text[:48]}" + ("" if ok else f"  (heard {heard[:40]!r})"),
          flush=True)
open(BASE + "STAGE1_DONE", "w").close()
print("STAGE1 DONE", flush=True)
