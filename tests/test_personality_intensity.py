"""ui.personality (0..100): how much of her character shows around the facts. The facts themselves never change."""

import random

from dronedesk.characters import BY_ID
from dronedesk.reactions import Reactions


def reactions(intensity):
    r = Reactions(lambda: 1000.0, rng=random.Random(7), tail_chance=1.0)
    r.set_character(BY_ID["uzi"])
    r.intensity = intensity
    return r


def test_at_zero_only_the_tools_own_sentence_is_said():
    r = reactions(0.0)
    for tool, params, ok, say in (("apps.open", {"label": "Telegram"}, True, "Открываю Telegram."),
                                  ("volume.set", {"level": 30}, True, "Громкость 30 процентов."),
                                  ("system.screenshot", {}, False, "Скриншот не сохранился."),
                                  ("web.search", {"query": "x"}, True, "Ищу.")):
        assert r.present(tool, params, ok, say) == say
    assert r.lead("confusion", "На сколько поставить таймер?") == "На сколько поставить таймер?"
    assert r.emotion()  # she still feels something about it: her eyes show it, her words do not


def test_at_full_she_adds_her_remark_and_the_fact_stays_whole():
    r = reactions(1.0)
    said = r.present("volume.set", {"level": 30}, True, "Громкость 30 процентов.")
    assert said.startswith("Громкость 30 процентов.") and len(said) > len("Громкость 30 процентов.")


def test_half_means_about_half_as_often():
    r = reactions(0.5)
    r.rng = random.Random(3)
    with_remark = 0
    for level in range(200):
        r._last_call = None  # each one a new command, not a repeat of the last
        with_remark += r.present("volume.set", {"level": level % 100}, True, "Готово, тише.") != "Готово, тише."
    assert 60 <= with_remark <= 140


def test_the_avatar_does_no_idle_numbers_at_zero(monkeypatch):
    from dronedesk.assistant import State
    from dronedesk.ui import avatar as module

    clock = [500.0]
    monkeypatch.setattr(module, "_now", lambda: clock[0])
    monkeypatch.setattr(module, "_hour", lambda: 14)
    a = module.Avatar(150, "enhanced")
    a.set_motion(BY_ID["uzi"].motion)
    a.set_state(State.WAITING)
    a.personality = 0.0
    clock[0] += 600
    a.anim.stop_clip()
    a._react = ("", 0.0, 0.0)
    a._idle_act()
    assert a._react[0] == ""
    a.personality = 1.0
    a._idle_act()
    assert a._react[0] in ("roll", "yawn", "peek", "stretch", "look")  # her own number, or one any drone does
