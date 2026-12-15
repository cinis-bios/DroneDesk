"""Microphone test: does a filter that keeps only your voice help, and which recogniser reads you best?

    .venv\\Scripts\\python.exe scripts\\voice_test.py              the real test (close DroneDesk first; about 5 minutes)
    .venv\\Scripts\\python.exe scripts\\voice_test.py --selftest   the same steps on synthetic voices, no microphone

You read a short text (the voice sample), then 8 commands in quiet, the same 8 while people talk nearby, and stay silent
for 3 short recordings while they talk. Everything is read twice, as recorded and through the filter, by:
  Qwen    - Qwen3-ASR 1.7B, what DroneDesk uses today
  GigaAM  - GigaAM v3, Russian
  pair    - GigaAM v3, with the title of a song or a search taken from Parakeet v3
Commands are judged by DroneDesk's own name check and command rules, and none of them is executed.

The sound and the voice sample live in memory and are gone when the program ends. The texts are written to
voice-test-result.log in the project folder; git ignores it, but it may contain words of the people around you.
"""

from __future__ import annotations

import gc
import os
import re
import sys
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from voicelock import RATE, SpeechDetector, VoiceLock, is_the_voice  # noqa: E402

from dronedesk.assistant import Assistant  # noqa: E402
from dronedesk.catalog import Catalog  # noqa: E402
from dronedesk.commands.engine import Call, Engine  # noqa: E402
from dronedesk.config import Settings, data_dir  # noqa: E402
from dronedesk.memory import AliasStore  # noqa: E402
from dronedesk.speech.stt import BLOCK, Endpointer, NoiseGate  # noqa: E402
from dronedesk.tools import build_registry, yandex_music  # noqa: E402

MODELS = ROOT / "models"
RESULT = ROOT / "voice-test-result.log"
MAX_SECONDS = 10.0
TITLE_TOOLS = ("music.play", "web.youtube", "web.search")

SAMPLE_TEXT = ("Сегодня хорошая погода, и я проверяю, как программа слышит мой голос. "
               "Открой браузер, включи музыку, сделай звук погромче, а потом напомни мне позвонить домой вечером.")
PHRASES = [
    "Узи, открой ютуб",
    "Узи, сделай погромче",
    "Узи, поставь на паузу",
    "Узи, сделай скриншот",
    "Узи, который час",
    "Узи, поставь песню offense mechanism",
    "Узи, включи Imagine Dragons",
    "Узи, найди на ютубе iPhone review",
]


@dataclass
class Take:
    round: str  # quiet, people, silent
    phrase: str
    raw: np.ndarray
    clean: np.ndarray | None = None
    filter_s: float = 0.0
    mine: bool = True  # the filter found your voice in it
    texts: dict = field(default_factory=dict)  # (reader, "raw" | "clean") -> text
    seconds: dict = field(default_factory=dict)


# ------------------------------------------------------------------ sound


def play_safe_input(prompt: str) -> None:
    try:
        input(prompt)
    except EOFError:
        raise SystemExit("This test needs a terminal window you can press Enter in.") from None


def record(device, seconds: float, until_enter: bool) -> np.ndarray:
    """Microphone to memory. Ends after `seconds`, or a moment after Enter."""
    import threading

    import sounddevice as sd

    blocks: list[np.ndarray] = []
    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK, device=device,
                        callback=lambda data, *_: blocks.append(data[:, 0].copy())):
        time.sleep(0.3)
        print("     >>> SPEAK NOW <<<" if until_enter else "     >>> recording <<<", flush=True)
        if until_enter:
            pressed = threading.Event()
            threading.Thread(target=lambda: (sys.stdin.readline(), pressed.set()), daemon=True).start()
            if pressed.wait(seconds):
                time.sleep(0.6)  # the end of the last word, and some room after it
            else:
                print("     (time is up - press Enter to go on)", flush=True)
                pressed.wait()
        else:
            time.sleep(seconds)
    audio = np.concatenate(blocks) if blocks else np.zeros(0, np.int16)
    return audio[: int((seconds + 1.5) * RATE)].astype(np.float32) / 32768.0


def microphone(name: str | None):
    import sounddevice as sd

    if name:
        for index, device in enumerate(sd.query_devices()):
            if device["name"] == name and device["max_input_channels"] > 0:
                return index
    return None


def ask_takes(device) -> tuple[np.ndarray, list[Take]]:
    print("\n1) VOICE SAMPLE. Quiet room. Read this aloud in your normal voice:\n")
    print(f"   {SAMPLE_TEXT}\n")
    while True:
        play_safe_input("   Press Enter, then read. Press Enter again when you finish. ")
        sample = record(device, 25.0, True)
        peak = float(np.max(np.abs(sample))) if len(sample) else 0.0
        if len(sample) >= 5 * RATE and peak > 0.01:
            break
        print("   That was too short or too quiet. Let's do it again.")
    takes: list[Take] = []

    def commands(kind: str) -> None:
        for number, phrase in enumerate(PHRASES, 1):
            play_safe_input(f"\n   {number}/{len(PHRASES)}  {phrase}\n     Enter = start, say it, Enter = stop. ")
            takes.append(Take(kind, phrase, record(device, MAX_SECONDS, True)))

    print("\n2) QUIET. Say each command normally.")
    commands("quiet")
    print("\n3) PEOPLE TALKING. Now have people talk near you for the rest of the test,\n"
          "   or play a video of people talking on your PHONE, a metre or two away (not on this laptop).")
    play_safe_input("   Press Enter when they are talking. ")
    commands("people")
    print("\n4) STAY SILENT while they keep talking. Three recordings of 5 seconds.")
    for number in range(1, 4):
        play_safe_input(f"   {number}/3  Press Enter and say nothing. ")
        takes.append(Take("silent", "", record(device, 5.0, False)))
    print("\nDone speaking. You can relax now; the rest takes a few minutes.")
    return sample, takes


def synthetic_takes() -> tuple[np.ndarray, list[Take]]:
    """One Piper voice as "you", the ready Russian lines of another character as the people nearby, almost as loud."""
    import wave

    from piper import PiperVoice

    def speak(voice, text: str) -> np.ndarray:
        audio = np.concatenate([c.audio_float_array for c in voice.synthesize(text)])
        size = int(len(audio) * RATE / voice.config.sample_rate)
        audio = np.interp(np.linspace(0, len(audio) - 1, size), np.arange(len(audio)), audio)
        return (audio / np.max(np.abs(audio)) * 0.2).astype(np.float32)

    ru = PiperVoice.load(str(MODELS / "piper" / "ru_RU-dmitri-medium.onnx"))
    others: list[np.ndarray] = []
    for path in sorted((MODELS / "voices" / "uzi" / "lines_ru").rglob("*.wav"))[:60]:
        with wave.open(str(path)) as file:
            x = np.frombuffer(file.readframes(file.getnframes()), np.int16).astype(np.float32) / 32768.0
            x = x.reshape(-1, file.getnchannels()).mean(1)
            others.append(np.interp(np.linspace(0, len(x) - 1, int(len(x) * RATE / file.getframerate())), np.arange(len(x)), x))
    if not others:
        raise SystemExit("No Russian voice lines found for the background voice.")
    crowd = np.concatenate(others).astype(np.float32)
    crowd *= 0.02 / np.sqrt(np.mean(crowd ** 2))  # a little quieter than "you" (about 0.03), as from a metre or two away
    rng = np.random.default_rng(3)

    takes, at = [], 0
    for kind in ("quiet", "people"):
        for phrase in PHRASES:
            said = np.concatenate([np.zeros(RATE // 2), speak(ru, phrase), np.zeros(RATE)]).astype(np.float32)
            said += rng.normal(0, 0.0005, len(said)).astype(np.float32)
            if kind == "people":
                said += crowd[at: at + len(said)]
                at += len(said)
            takes.append(Take(kind, phrase, said))
    for _ in range(3):
        takes.append(Take("silent", "", crowd[at: at + 5 * RATE].copy()))
        at += 5 * RATE
    return speak(ru, SAMPLE_TEXT), takes


# --------------------------------------------------------------- judging


class Judge:
    """What DroneDesk would do with a text: was her name heard, and which command is it."""

    def __init__(self, settings: Settings) -> None:
        folder, pictures = data_dir(), Path.home() / "Pictures" / "DroneDesk"
        catalog = Catalog(AliasStore(folder / "aliases.json"), folder / "apps-cache.json", pictures)
        catalog.refresh_apps()
        self.engine = Engine(catalog, music="yandex" if yandex_music.installed() else "youtube")
        registry = build_registry(AliasStore(folder / "aliases.json"), pictures)
        settings.ai.enabled = False
        settings.ui.character = "uzi"  # the test phrases call Uzi, whichever drone is on now

        class Quiet:
            speaking = busy = False
            current_text = ""
            ready = True

            def __getattr__(self, _name):
                return lambda *_a, **_k: None

        self.assistant = Assistant(settings, self.engine, registry, Quiet(), None, Quiet(), ai=None,
                                   clock=lambda: 1000.0, threaded=False)

    def command(self, text: str) -> tuple[bool, str, str]:
        """(her name was heard, tool, its query)"""
        strength, rest = self.assistant._strip_wake(text)
        call = self.engine.match(rest if strength else text)
        if not isinstance(call, Call):
            return strength == "strong", "", ""
        return strength == "strong", call.tool, str(call.params.get("query") or "")


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w ]", " ", text.lower().replace("ё", "е")).split())


def title_right(want: str, got: str) -> bool:
    return SequenceMatcher(None, plain(want), plain(got)).ratio() >= 0.85


def with_title(judge: Judge, russian: str, parakeet: str) -> str:
    """The Russian reading with its song or search words replaced by the Latin words Parakeet ended with, when there are any."""
    _name, tool, query = judge.command(russian)
    tail = re.search(r"[A-Za-z][A-Za-z0-9' .,&-]*$", parakeet.strip())
    if tool not in TITLE_TOOLS or not query or not tail:
        return russian
    title = tail.group(0).strip(" .,")
    start = plain(russian).rfind(plain(query))
    if len(title) < 3 or start < 0:
        return russian
    return f"{plain(russian)[:start]}{title}".strip()


# --------------------------------------------------------------- reading


def filter_all(takes: list[Take], sample: np.ndarray) -> float:
    lock = VoiceLock(MODELS / "voxlock", threads=1)
    lock.learn(sample)
    lock.stream().push(np.zeros(RATE, np.float32))  # the first call is slow
    worked = heard = 0.0
    for take in takes:
        stream, out, started = lock.stream(), [], time.perf_counter()
        for i in range(0, len(take.raw), BLOCK):  # 100 ms at a time, as DroneDesk gets it from the microphone
            out.append(stream.push(take.raw[i: i + BLOCK]))
        out.append(stream.flush())
        take.filter_s = time.perf_counter() - started
        take.clean = np.concatenate(out)[: len(take.raw)]
        take.mine = is_the_voice(take.raw, take.clean)
        worked += take.filter_s
        heard += len(take.raw) / RATE
    return worked / heard


def read_all(takes: list[Take], name: str, read) -> None:
    read(np.zeros(RATE, np.float32) + 1e-4)  # the first call is slow
    for take in takes:
        for kind, audio in (("raw", take.raw), ("clean", take.clean)):
            started = time.perf_counter()
            if kind == "clean" and not take.mine:  # not your voice: never reaches a recogniser
                take.texts[name, kind], take.seconds[name, kind] = "", 0.0
                continue
            try:
                take.texts[name, kind] = str(read(audio) or "").strip()
            except Exception as error:  # noqa: BLE001 - one bad reading must not lose the recordings
                take.texts[name, kind] = ""
                print(f"   {name} failed on one recording: {type(error).__name__}: {error}")
            take.seconds[name, kind] = time.perf_counter() - started


def read_with_models(takes: list[Take], settings: Settings) -> None:
    """One model in memory at a time."""
    import onnx_asr
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.log_severity_level = 3
    for name, kind, folder in (("GigaAM", "gigaam-v3-e2e-rnnt", "gigaam-v3"), ("Parakeet", "nemo-parakeet-tdt-0.6b-v3", "parakeet-v3")):
        print(f"   {name}...", flush=True)
        model = onnx_asr.load_model(kind, str(MODELS / folder), quantization="int8", sess_options=options,
                                    providers=["CPUExecutionProvider"])
        read_all(takes, name, lambda audio, m=model: m.recognize(audio, sample_rate=RATE))
        del model
        gc.collect()
    print("   Qwen (the slow one)...", flush=True)
    from dronedesk.speech.qwen_asr import QwenAsr

    qwen = QwenAsr(settings.stt.qwen_model_path, threads=max(1, settings.stt.qwen_threads), language="Russian")
    read_all(takes, "Qwen", qwen.transcribe)


def how_cut(takes: list[Take], sensitivity: int) -> dict:
    """How the phrase would have been found: by loudness (today), and by speech detection on the filtered sound."""
    detector = SpeechDetector(MODELS / "silero-vad" / "silero_vad_16k_op15.onnx")
    found = {}
    for take in takes:
        for way in ("today", "new"):
            cutter, gate, count = Endpointer(max_blocks=int(MAX_SECONDS * 10), drop_long=True), NoiseGate(sensitivity), 0
            sound = take.raw if way == "today" else take.clean
            detector.reset()
            scores = detector.scores(sound) if way == "new" else None
            for block in range(len(sound) // BLOCK):
                piece = sound[block * BLOCK: (block + 1) * BLOCK]
                if scores is None:
                    loud = gate.update(float(np.sqrt(np.mean(piece ** 2))))
                else:
                    near = scores[block * BLOCK // 512: (block + 1) * BLOCK // 512 + 1]
                    loud = bool(len(near)) and float(near.max()) > 0.5
                event = cutter.feed(b"", loud)
                if event in ("end", "drop", "long"):
                    cutter.take()
                    count += event == "end"
            found[id(take), way] = (count, cutter.active)  # phrases found, and whether one was still open at the end
    return found


# ---------------------------------------------------------------- report


def report(takes: list[Take], judge: Judge, found: dict, speed: float, synthetic: bool) -> str:
    readers = ("Qwen", "GigaAM", "pair")
    for take in takes:
        for kind in ("raw", "clean"):
            take.texts["pair", kind] = with_title(judge, take.texts["GigaAM", kind], take.texts["Parakeet", kind])
            titled = judge.command(take.texts["GigaAM", kind])[1] in TITLE_TOOLS
            take.seconds["pair", kind] = take.seconds["GigaAM", kind] + (take.seconds["Parakeet", kind] if titled else 0.0)
    wanted = {phrase: judge.command(phrase) for phrase in PHRASES}
    right: dict = {}
    details = []
    for take in takes:
        details.append(f"\n[{take.round}] {take.phrase or '(you were silent)'}")
        for reader in readers:
            for kind in ("raw", "clean"):
                text = take.texts[reader, kind]
                key = (take.round, reader, kind)
                score = right.setdefault(key, {"both": 0, "command": 0, "name": 0, "title": 0, "words": 0})
                if take.round == "silent":
                    score["words"] += len(plain(text).split())
                    mark = ""
                else:
                    name, tool, query = judge.command(text)
                    _n, want_tool, want_query = wanted[take.phrase]
                    ok = tool == want_tool
                    score["name"] += name
                    score["both"] += name and ok
                    score["command"] += ok
                    titled = want_tool in TITLE_TOOLS and bool(want_query)
                    score["title"] += bool(titled and ok and title_right(want_query, query))
                    mark = f"  -> {'name ok' if name else 'NAME MISSED'}, {'command ok' if ok else 'WRONG COMMAND'}"
                details.append(f"   {reader:7} {'filtered' if kind == 'clean' else 'as heard':8} "
                               f"{take.seconds[reader, kind]:4.1f} s  {text!r}{mark}")
    titles = sum(1 for p in PHRASES if wanted[p][1] in TITLE_TOOLS and wanted[p][2])
    lines = ["VOICE TEST" + (" (SELF-CHECK ON SYNTHETIC VOICES: says nothing about your voice)" if synthetic else ""), ""]
    for kind, title in (("quiet", "Quiet room"), ("people", "People talking nearby")):
        lines += [title, f"  {'':8} {'':9} {'name+command':>13} {'command':>8} {'name':>6} {'titles':>7} {'middle time':>12}"]
        for reader in readers:
            for way in ("raw", "clean"):
                score = right[kind, reader, way]
                middle = float(np.median([t.seconds[reader, way] for t in takes if t.round == kind]))
                lines.append(f"  {reader:8} {'filtered' if way == 'clean' else 'as heard':9} {score['both']:>11}/{len(PHRASES)} {score['command']:>6}/{len(PHRASES)} "
                             f"{score['name']:>4}/{len(PHRASES)} {score['title']:>5}/{titles} {middle:>10.1f} s")
        for way, label in (("today", "phrase found by loudness (today)"), ("new", "phrase found by speech, filtered")):
            exact = sum(found[id(t), way] == (1, False) for t in takes if t.round == kind)
            lines.append(f"  {label}: exactly one, closed in time: {exact}/{len(PHRASES)}")
        lines.append(f"  recordings the filter took for yours: {sum(t.mine for t in takes if t.round == kind)}/{len(PHRASES)}")
        lines.append("")
    lines.append("You silent, others talking: words written down by mistake in 3 recordings (fewer is better)")
    for reader in ("Qwen", "GigaAM"):
        lines.append(f"  {reader:8} as heard {right['silent', reader, 'raw']['words']:>3}   filtered {right['silent', reader, 'clean']['words']:>3}")
    lines.append(f"  recordings the filter took for yours (should be 0): {sum(t.mine for t in takes if t.round == 'silent')}/3")
    lines.append("")
    lines.append(f"Filter speed: {speed:.2f} s of work per second of sound on one core "
                 f"({'keeps up with live speech' if speed < 0.9 else 'TOO SLOW for live speech as it is'}).")
    return "\n".join(lines) + "\n\nEVERY READING" + "\n".join(details) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    synthetic = "--selftest" in sys.argv
    needed = [MODELS / "voxlock" / "chunk_int8.onnx", MODELS / "silero-vad" / "silero_vad_16k_op15.onnx",
              MODELS / "gigaam-v3" / "v3_e2e_rnnt_encoder.int8.onnx", MODELS / "parakeet-v3" / "encoder-model.int8.onnx"]
    missing = [str(p.relative_to(ROOT)) for p in needed if not p.is_file()]
    if missing:
        raise SystemExit("Missing model files: " + ", ".join(missing))
    settings = Settings.load()
    if synthetic:
        sample, takes = synthetic_takes()
    else:
        print("Close DroneDesk first: both would use the microphone and the processor.")
        sample, takes = ask_takes(microphone(settings.stt.input_device))
    print("\nFiltering...", flush=True)
    speed = filter_all(takes, sample)
    print("Reading:", flush=True)
    read_with_models(takes, settings)
    found = how_cut(takes, settings.stt.sensitivity)
    text = report(takes, Judge(settings), found, speed, synthetic)
    print("\n" + text.split("EVERY READING")[0])
    target = RESULT.with_name("voice-test-selfcheck.log") if synthetic else RESULT
    target.write_text(text, encoding="utf-8")
    print(f"Every reading is in {target}")
    sys.stdout.flush()
    os._exit(0)  # some libraries leave threads that keep the window open


if __name__ == "__main__":
    main()
