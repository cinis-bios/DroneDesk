"""Whole conversations through the real assistant, engine, program list and local model.

Actions are recorded, never executed; nothing is spoken. Run while Ollama is up:
    .venv\\Scripts\\python.exe scripts\\dialog_check.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dronedesk.ai import LocalAI  # noqa: E402
from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.catalog import Catalog  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings, data_dir  # noqa: E402
from dronedesk.memory import AliasStore  # noqa: E402
from dronedesk.tools import build_registry, yandex_music  # noqa: E402
from dronedesk.tools.base import Result  # noqa: E402


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Speaker:
    speaking = busy = False
    current_text = ""
    ready = True

    def __init__(self):
        self.said = []

    def say(self, text, append=False):
        self.said.append(text)

    def stop(self):
        pass


class Ui:
    def __init__(self):
        self.bubbles = []

    def state_changed(self, state):
        pass

    def bubble(self, text, kind):
        self.bubbles.append((kind, text))


def main() -> int:
    settings = Settings.load()
    d = data_dir()
    catalog = Catalog(AliasStore(d / "aliases.json"), d / "apps-cache.json", Path.home() / "Pictures" / "DroneDesk")
    catalog.refresh_apps()
    engine = Engine(catalog, music="yandex" if yandex_music.installed() else "youtube")
    registry = build_registry(AliasStore(d / "aliases.json"), Path.home() / "Pictures" / "DroneDesk")
    ran = []
    for tool in registry.all():  # record instead of acting
        name = tool.id
        tool.handler = (lambda n: (lambda **p: (ran.append((n, p)), Result.done(f"[{n}]"))[1]))(name)
    ai = LocalAI(settings.ai)
    print("local model:", ai.check())
    clock, speaker, ui = Clock(), Speaker(), Ui()
    a = Assistant(settings, engine, registry, speaker, None, ui, ai=ai, clock=clock, threaded=False)
    a.state = State.WAITING

    problems = []

    def step(kind, text, advance=1.0):
        clock.now += advance
        before_ran, before_said = len(ran), len(speaker.said)
        if kind == "partial":
            a.on_partial(text)
        else:
            a.on_final(text)
        if a.state is State.SPEAKING:
            a.speech_finished()
        new_ran = ran[before_ran:]
        new_said = speaker.said[before_said:]
        print(f"  {kind:7} {text!r:52} -> {a.state.name:9} ran={[r[0] for r in new_ran]} said={new_said[:1]}")
        return new_ran, new_said

    def expect(cond, message):
        if not cond:
            problems.append(message)
            print("     !!", message)

    print("\n1. wake, command, follow-up without the name")
    step("partial", "эй нори")
    expect(ui.bubbles[-1] == ("status", "Слушаю..."), "wake should show only «Слушаю...»")
    r, _ = step("final", "эй нори открой ютуб")
    expect(r and r[0][0] == "web.open", "open youtube")
    r, _ = step("final", "сделай погромче", 2)
    expect(r and r[0][0] == "volume.change", "follow-up command without the name")

    print("\n2. a video talking in the background")
    clock.now += 30  # the follow-up window is long gone
    r, s = step("partial", "потом всю свою жизнь он сыграл свой последний матч")
    r2, s2 = step("final", "потом всю свою жизнь он сыграл свой последний матч за сборную")
    expect(not r and not r2 and not s2, "background speech must be ignored")
    r, s = step("final", "нори открой телеграм", 1)
    r2, s2 = step("final", "а ты видел вчерашний матч там было", 1)  # right after a reply: still not a command
    expect(not r2 and not s2, "background chatter inside the follow-up window must be ignored")

    print("\n3. echo of her own question")
    speaker.said.clear()
    a._speak("Какую папку мне открыть?")
    a.speech_finished()
    r, s = step("final", "открыть", 0.4)
    expect(not r and not s, "her own last word must not become a command")

    print("\n4. sending needs a yes")
    clock.now += 20
    r, s = step("final", "нори напиши в телеграм маме привет")
    expect(not r and s and "Отправить" in s[0], "should ask before sending")
    r, s = step("final", "да", 2)
    expect(r and r[0][0] == "telegram.send", "yes should send")
    r, s = step("final", "нори напиши в телеграм маме пока", 20)
    r, s = step("final", "нет", 2)
    expect(not r, "no should cancel")

    print("\n5. music and video")
    for phrase, tool in [("нори включи imagine dragons", "music.play"), ("нори включи мою волну", "music.wave"),
                         ("нори поставь на паузу", "media.pause"), ("нори включи видео про котов", "web.youtube"),
                         ("нори следующий трек", "media.next")]:
        r, _ = step("final", phrase, 20)
        expect(r and r[0][0] == tool, f"{phrase} -> {tool}")

    print("\n6. conversation goes to the local model and stays short")
    for q in ["нори что такое дерево", "нори как дела", "нори расскажи анекдот"]:
        r, s = step("final", q, 20)
        expect(s and len(s) <= 2, f"{q}: answer should be one or two sentences, got {len(s)}")
        expect(not any(c in " ".join(s) for c in "{}") and "." not in (s[0].split()[0] if s else ""),
               f"{q}: no machine text in the answer")

    print("\n7. stop and sleep")
    r, _ = step("final", "нори стоп", 20)
    r, _ = step("final", "нори иди спать", 2)
    expect(a.state is State.SLEEPING, "should sleep")
    r, _ = step("final", "нори открой ютуб", 2)
    expect(not r, "asleep: nothing runs")

    print(f"\n{'all scenarios as expected' if not problems else str(len(problems)) + ' problem(s)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
