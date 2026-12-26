"""docs/IDEAS_PLAN.md item 9: drones talk to each other on a switch. Rare, gated like the hidden events, and only with
the drone's own recorded goodbye (her voice from her folder) followed by the new drone's own line about her."""

from __future__ import annotations

import random
import wave

import numpy as np
import pytest

from dronedesk import hidden as hidden_mod
from dronedesk.characters import BY_ID
from dronedesk.voicelines import lines_for
from test_hidden_events import director
from test_productivity_acceptance import world  # noqa: F401 - the fixture

ANY = lambda drone, line: True  # noqa: E731 - every goodbye counts as recorded


def _always(monkeypatch):
    monkeypatch.setattr(hidden_mod, "SWITCH_TALK_CHANCE", 1.01)


def test_the_new_drone_answers_the_old_ones_goodbye(monkeypatch):
    _always(monkeypatch)
    h, clock, reactions, _local = director("uzi")
    reactions.previous_id = "n"
    goodbye, reply = h.switch_talk("n", ANY)
    assert goodbye in lines_for("n")["farewell"]
    assert reply in lines_for("uzi")["avatar_switch@n"]


def test_only_a_recorded_goodbye_is_used(monkeypatch):
    _always(monkeypatch)
    h, *_ = director("uzi")
    assert h.switch_talk("n", lambda drone, line: False) == ("", "")
    only = lines_for("n")["farewell"][1]
    goodbye, _reply = h.switch_talk("n", lambda drone, line: drone == "n" and line == only)
    assert goodbye == only


@pytest.mark.parametrize("ui", [{"easter_eggs": False}, {"egg_mode": "minimal"}])
def test_the_gate_keeps_it_away(monkeypatch, ui):
    _always(monkeypatch)
    h, *_ = director("uzi", **ui)
    assert h.switch_talk("n", ANY) == ("", "")


def test_not_at_night_and_not_twice_in_half_an_hour(monkeypatch):
    _always(monkeypatch)
    h, clock, _r, local = director("uzi", hour=2)
    assert h.switch_talk("n", ANY) == ("", "")
    local["now"] = local["now"].replace(hour=14)
    assert h.switch_talk("n", ANY)[0]
    clock.now += 600
    assert h.switch_talk("n", ANY) == ("", "")
    clock.now += 1300
    assert h.switch_talk("n", ANY)[0]


def test_rare_by_default():
    h, clock, *_ = director("uzi")
    h.rng = random.Random(11)
    talks = 0
    for _ in range(200):
        clock.now += 1801
        talks += bool(h.switch_talk("n", ANY)[0])
    assert 25 < talks < 80  # about one switch in four


def _wav(path, seconds=0.2):
    from dronedesk.speech.rvc_client import OUT_RATE

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(OUT_RATE)
        w.writeframes((np.ones(int(OUT_RATE * seconds)) * 1000).astype(np.int16).tobytes())


def test_the_speaker_finds_a_drones_line_in_her_own_folder(tmp_path, monkeypatch):
    from dronedesk import config
    from dronedesk.speech.tts import Speaker, ru_line_key

    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    line = lines_for("n")["farewell"][0]
    _wav(tmp_path / "voices" / "n" / "lines_ru" / f"{ru_line_key(line)}.wav")
    assert Speaker.recorded_line("n", line) is not None
    assert Speaker.recorded_line("uzi", line) is None  # another drone's folder: not hers
    assert Speaker.recorded_line("n", "Этой строки никто не записывал.") is None


class TalkingSpeaker:
    """The test speaker, able to play a recorded line of another drone."""

    def __init__(self, recorded=True):
        self.said, self.played, self.recorded = [], [], recorded
        self.speaking, self.current_text, self.stops = False, "", 0

    def say(self, text, append=False):
        self.said.append((text, append))

    def stop(self):
        self.stops += 1

    def has_recorded(self, drone, text):
        return self.recorded

    def say_recorded(self, drone, text):
        if self.recorded:
            self.played.append((drone, text))
        return self.recorded


def _switch(w, to):
    from dronedesk.commands.engine import Call

    w.assistant.run_call(Call("assistant.character", {"id": to}, intent="assistant.character"))


def test_the_switch_plays_her_goodbye_then_the_new_drone_answers(world, monkeypatch):
    _always(monkeypatch)
    w = world
    speaker = w.assistant.speaker = TalkingSpeaker()
    chats = []
    w.ui.chat = chats.append
    w.assistant.set_character(BY_ID["n"])
    w.settings.ui.night_quiet = False
    _switch(w, "uzi")
    assert w.assistant.character.id == "uzi"
    assert len(speaker.played) == 1 and speaker.played[0][0] == "n"
    assert speaker.played[0][1] in lines_for("n")["farewell"]
    reply, appended = speaker.said[-1]
    assert reply in lines_for("uzi")["avatar_switch@n"] and appended  # behind the goodbye, not over it
    assert any(c.get("text", "").startswith("N: ") for c in chats)


def test_without_a_recording_the_switch_is_plain(world, monkeypatch):
    _always(monkeypatch)
    w = world
    speaker = w.assistant.speaker = TalkingSpeaker(recorded=False)
    w.assistant.set_character(BY_ID["n"])
    w.settings.ui.night_quiet = False
    _switch(w, "uzi")
    assert speaker.played == [] and speaker.said and speaker.said[-1][1] is False


def test_no_exchange_in_quiet_mode(world, monkeypatch):
    _always(monkeypatch)
    w = world
    speaker = w.assistant.speaker = TalkingSpeaker()
    w.settings.voice.quiet = True
    w.assistant.set_character(BY_ID["n"])
    _switch(w, "uzi")
    assert speaker.played == []
