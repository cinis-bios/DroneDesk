"""The same ten requests to all five drones, side by side: are they really five different characters?

    .venv\\Scripts\\python.exe scripts\\compare_characters.py [--llm] [--runs N] [--out docs\\character_comparison.md]

Runs the real assistant (engine, personality, reactions) with FAKE tools: nothing is opened, played or changed on this
computer. Without --llm the language model is reported unavailable, so the dynamic request ("расскажи что-нибудь
интересное") shows her offline line; with --llm it goes to the local Ollama model in her persona (slow on a processor).
The check that matters: cover the names, and you should still know who is talking.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REQUESTS = ("Привет.", "Открой YouTube.", "Ты кто?", "Спасибо.", "Ты сегодня странная.", "Почему команда не работает?",
            "Мне скучно.", "Расскажи что-нибудь интересное.", "Включи музыку.", "Пока.")
CALL = {"uzi": "узи", "n": "эн", "v": "ви", "j": "джей", "cyn": "син"}


class Clock:
    def __init__(self) -> None:
        self.now = 1_793_800_000.0

    def __call__(self) -> float:
        return self.now


class Speaker:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.speaking = False

    def say(self, text: str, append: bool = False) -> None:
        if append and self.said:
            self.said[-1] += " " + text
        else:
            self.said.append(text)

    def stop(self) -> None:
        pass


class Ui:
    def state_changed(self, _state) -> None:
        pass

    def bubble(self, _text: str, _kind: str) -> None:
        pass


class Mic:
    def __init__(self) -> None:
        self.open = False

    def open_mic(self) -> None:
        self.open = True

    def close_mic(self) -> None:
        self.open = False

    def reset(self) -> None:
        pass


class OfflineAI:
    status = "unavailable"
    persona = ""

    def check(self) -> str:
        return self.status

    def warm_up(self) -> None:
        pass


def build(drone: str, use_llm: bool, model: str = ""):
    from dronedesk.assistant import Assistant
    from dronedesk.characters import BY_ID
    from dronedesk.commands.engine import Engine
    from dronedesk.config import Settings
    from dronedesk.tools.base import Param, Registry, Result, Tool

    class Resolver:
        def resolve(self, name):
            from dronedesk.catalog import Target

            return Target("url", "https://www.youtube.com", "YouTube") if "ютуб" in name or "youtube" in name else None

        def has_alias(self, _name):
            return False

    registry = Registry()
    fake = lambda say: (lambda **_kw: Result.done(say))  # noqa: E731
    any_params = {name: Param(str, required=False) for name in ("value", "label", "query")}
    registry.register(Tool("web.open", "x", lambda value, label: Result.done(f"Открываю {label}."),
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("apps.open", "x", lambda value, label: Result.done(f"Открываю {label}."),
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.youtube", "x", lambda query="", play=False: Result.done("Включаю." if play else "Ищу на YouTube."),
                           {"query": Param(str, required=False), "play": Param(bool, required=False)}))
    registry.register(Tool("music.play", "x", fake("Включаю."), any_params))
    registry.register(Tool("media.play", "x", lambda: Result.fail("Сейчас ничего не играет.", "нет активного плеера")))
    clock = Clock()
    speaker = Speaker()
    settings = Settings()
    ai = None
    if use_llm:
        from dronedesk.ai import LocalAI

        if model:
            settings.ai.model = model
        ai = LocalAI(settings.ai)
        ai.check()
    assistant = Assistant(settings, Engine(Resolver(), clock=clock), registry, speaker, Mic(), Ui(), ai=ai or OfflineAI(),
                          clock=clock, threaded=False)
    assistant.reactions.rng = random.Random()
    assistant.set_character(BY_ID[drone])
    if ai is not None:
        ai.persona = BY_ID[drone].persona()
    assistant.start()
    return assistant, speaker, clock


def answers(drone: str, use_llm: bool, model: str = "", only: tuple[str, ...] = REQUESTS) -> list[str]:
    from dronedesk.commands.normalize import normalize

    assistant, speaker, clock = build(drone, use_llm, model)
    out = []
    for request in only:
        before = len(speaker.said)
        clock.now += 40
        if assistant.state.name == "SLEEPING":
            assistant.start()
        assistant.on_final(f"{CALL[drone]} {normalize(request)}")
        for _ in range(4):  # "включи музыку" may wait a moment for more words
            clock.now += 1.0
            assistant.tick()
        assistant.speech_finished()
        said = speaker.said[before:]
        out.append(" / ".join(said) if said else "(молчит)")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--out", default="")
    parser.add_argument("--model", default="", help="Ollama model for --llm (default: the settings file's)")
    parser.add_argument("--only", default="", help="comma-separated request numbers, 1-based")
    args = parser.parse_args()
    drones = list(CALL)
    rows = ["| Запрос | " + " | ".join(d.upper() for d in drones) + " |", "|---" * (len(drones) + 1) + "|"]
    for run in range(args.runs):
        picked = tuple(REQUESTS[int(n) - 1] for n in args.only.split(",")) if args.only else REQUESTS
        table = {d: answers(d, args.llm, args.model, picked) for d in drones}
        for i, request in enumerate(picked):
            cells = [table[d][i].replace("|", "/") for d in drones]
            rows.append(f"| {request}{f' ({run + 1})' if args.runs > 1 else ''} | " + " | ".join(cells) + " |")
    text = "\n".join(rows)
    if args.out:
        Path(args.out).write_text("# Пять дронов, одни и те же запросы\n\n" + text + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
