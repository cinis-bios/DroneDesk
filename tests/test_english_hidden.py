"""The hidden events in English (stage two): the same groups, the same canon gating and the same rules as in Russian
(tests/test_hidden_events.py), with English phrases and English lines.

MOCKED: tools, speaker, microphone, model, the local hour (pinned here).
"""

import datetime as dt
import random
import re

import pytest

from dronedesk import i18n
from dronedesk.characters import BY_ID
from dronedesk.commands.engine import Engine, NoMatch
from dronedesk.config import Settings
from dronedesk.hidden import CHAINS_EN, Hidden, Usage
from dronedesk.reactions import Reactions
from dronedesk.voicelines import CATEGORIES, lines_for

from test_assistant import Clock
from test_english import CYRILLIC, SHOW_QUOTES, Resolver, en, english_world, settle  # noqa: F401 (fixtures)

DRONES = ("uzi", "n", "v", "j", "cyn")
ABOUT = {"uzi": "what do you think about Uzi", "n": "tell me about N", "v": "what do you think of V", "j": "who is J",
         "cyn": "tell me about Cyn", "solver": "the absolute solver", "tessa": "what do you know about Tessa",
         "nori": "who is Nori", "khan": "what do you think about Khan", "lizzy": "who is Lizzy", "thad": "tell me about Thad"}
WORLD = {"humans": "where are all the humans", "copper9": "what is copper 9", "colony": "tell me about the colony",
         "company": "who do you work for", "drones": "what are murder drones"}
TOPIC = {"dogs": "dogs", "pen": "do you want a pen", "glasses": "your glasses", "basement": "what is in the basement",
         "railgun": "the railgun", "handshake": "secret handshake", "sun": "are you afraid of the sun", "oil": "do you want some oil",
         "manga": "do you draw manga", "prom": "tell me about prom", "gala": "the gala", "plan": "what's your plan"}
UNUSUAL = {"fly": "can you fly", "food": "make me a coffee", "selfdestruct": "self destruct",
           "meaning": "what is the meaning of life"}
CHAIN_START = {"uzi": "tell me about your railgun", "n": "do you like dogs", "v": "what are you hiding",
               "j": "how is the quarter going", "cyn": "let's play"}
EVERY_PHRASE = (list(ABOUT.values()) + list(WORLD.values()) + list(TOPIC.values()) + list(UNUSUAL.values())
                + list(CHAIN_START.values()) + ["what is a timer", "what is a reminder", "what do I open the most"])


@pytest.fixture(autouse=True)
def _english():
    i18n.set_language("en", "auto")


def director(drone="uzi", hour=14, weekday=2, **ui):
    settings = Settings()
    for key, value in ui.items():
        setattr(settings.ui, key, value)
    clock = Clock()
    reactions = Reactions(clock, rng=random.Random(3))
    reactions.set_character(BY_ID[drone])
    local = {"now": dt.datetime(2026, 11, 2 + weekday, hour, 5)}  # 2 Nov 2026 is a Monday
    h = Hidden(settings, reactions, clock, local_now=lambda: local["now"], rng=random.Random(5), usage=Usage(None))
    return h, clock, reactions, local


# ------------------------------------------------------------------ the library

@pytest.mark.parametrize("drone", DRONES)
def test_the_english_library_has_every_hidden_group_the_russian_one_has(drone):
    """Same canon gating: an English about@ line exists exactly where a Russian one does (where the documents give a
    relation), and every other hidden group is there too."""
    i18n.set_language("ru")
    russian = {k for k in lines_for(drone) if not k.startswith(("egg@",))}
    i18n.set_language("en")
    english = set(lines_for(drone, "en"))
    hidden_ru = {k for k in russian if k.split("@")[0] in ("about", "about_unknown", "world", "topic", "unusual", "explain",
                                                          "chain", "repeat_many", "app_again", "streak", "welcome_back",
                                                          "called_often", "night_first", "time", "startup_morning",
                                                          "startup_night", "startup_rare", "rare", "report_end",
                                                          "usage_week", "shift_start", "shift_end", "switch_spam",
                                                          "switch_back", "switch_midwork")}
    assert hidden_ru - english == set(), sorted(hidden_ru - english)
    assert {k for k in english if k.startswith("about@")} == {k for k in russian if k.startswith("about@")}


@pytest.mark.parametrize("drone", DRONES)
def test_english_hidden_lines_are_clean(drone):
    lines = lines_for(drone, "en")
    for category, options in lines.items():
        assert category.split("@")[0] in CATEGORIES or category.startswith("egg@"), category
        for line in options:
            assert not CYRILLIC.search(line), (drone, line)
            assert not any(q in line.lower() for q in SHOW_QUOTES), (drone, line)
    name = CHAINS_EN[drone][0]
    assert lines[f"chain@{name}.1"][0].endswith("?") and lines[f"chain@{name}.2"][0].endswith("?")
    assert not lines[f"chain@{name}.3"][0].endswith("?")
    assert lines.get(f"chain@{name}.no")


def test_all_twenty_switches_have_four_lines():
    for new in DRONES:
        for old in DRONES:
            if old != new:
                assert len(lines_for(new, "en").get(f"avatar_switch@{old}", ())) >= 4, (old, new)


def test_no_relation_is_invented_where_the_documents_have_none():
    for drone, who in (("v", "nori"), ("v", "khan"), ("j", "nori"), ("cyn", "lizzy"), ("cyn", "thad")):
        assert not lines_for(drone, "en").get(f"about@{who}"), (drone, who)
        h, *_ = director(drone)
        beat = h.answer(ABOUT[who].lower())
        assert beat is not None and beat.text in lines_for(drone, "en")["about_unknown"], (drone, who)


# ------------------------------------------------------------------ phrases

@pytest.mark.parametrize("phrase", EVERY_PHRASE)
def test_no_hidden_phrase_is_a_command(phrase):
    assert isinstance(Engine(Resolver()).match(phrase), NoMatch), phrase


@pytest.mark.parametrize("phrase", ["open YouTube", "set a timer for 5 minutes", "what time is it", "play imagine dragons",
                                    "take a note buy milk"])
def test_ordinary_commands_are_not_hidden_phrases(phrase):
    h, *_ = director()
    assert h.answer(phrase.lower()) is None


@pytest.mark.parametrize("drone", DRONES)
def test_every_trigger_gets_her_answer(drone):
    h, *_ = director(drone)
    lines = lines_for(drone, "en")
    for group, table in (("world", WORLD), ("topic", TOPIC), ("unusual", UNUSUAL)):
        for key, phrase in table.items():
            beat = h.answer(phrase.lower())
            if lines.get(f"{group}@{key}"):
                assert beat is not None and beat.text in lines[f"{group}@{key}"], (drone, phrase, beat)
            else:
                assert beat is None or beat.text, (drone, phrase)
    for who, phrase in ABOUT.items():
        beat = h.answer(phrase.lower())
        assert beat is not None and beat.text, (drone, phrase)
        assert not CYRILLIC.search(beat.text)


def test_apostrophes_and_politeness_do_not_hide_a_phrase():
    h, *_ = director("uzi")
    from dronedesk.commands.normalize import normalize

    assert h.answer(normalize("Hey, what's your plan?")).text in lines_for("uzi", "en")["topic@plan"]
    assert h.answer(normalize("So, tell me about Thad.")).text in lines_for("uzi", "en")["about@thad"]


def test_explanations_and_the_count_are_english():
    h, *_ = director("j")
    beat = h.answer("what is a timer")
    assert "A timer is a countdown" in beat.text and beat.text.split(" A timer")[0] in lines_for("j", "en")["explain"]
    assert h.answer("what do i open the most").text.startswith("I'm not counting anything")
    h.ui.usage_stats = True
    assert h.answer("what do i open the most").text == "Nothing has been opened through me yet."
    h.usage.record("YouTube", 1.0)
    h.usage.record("YouTube", 2.0)
    assert h.answer("what do i open the most").text == "The most opened through me is YouTube: twice. Opened in total: twice."


# ------------------------------------------------------------------ chains

@pytest.mark.parametrize("drone", DRONES)
def test_a_chain_goes_three_steps_and_stops(drone):
    h, clock, *_ = director(drone)
    name = CHAINS_EN[drone][0]
    lines = lines_for(drone, "en")
    first = h.answer(CHAIN_START[drone].lower().replace("'", " "))
    assert first.question and first.text in lines[f"chain@{name}.1"]
    second = h.chain_reply("yes")
    assert second.question and second.text in lines[f"chain@{name}.2"]
    third = h.chain_reply("sure")
    assert not third.question and third.text in lines[f"chain@{name}.3"]
    assert h.chain is None


def test_no_ends_a_chain_and_an_unanswered_one_expires():
    h, clock, *_ = director("v")
    h.answer("what are you hiding")
    assert h.chain_reply("no thanks").text in lines_for("v", "en")["chain@secret.no"]
    h2, clock2, *_ = director("n")
    h2.answer("do you like dogs")
    clock2.now += 60
    assert h2.chain_reply("yes") is None


def test_a_chain_belongs_to_its_drone():
    h, *_ = director("uzi")
    beat = h.answer("let us play")
    assert beat is None or not beat.question  # Cyn's dollhouse is not Uzi's


def test_the_assistant_runs_a_chain_and_a_command_interrupts_it(english_world):
    assistant, ran, speaker, ui, clock = english_world
    assistant.on_final("uzi tell me about your railgun")
    assert speaker.said[-1] in lines_for("uzi", "en")["chain@railgun.1"]
    assistant.on_final("yes")
    assert speaker.said[-1] in lines_for("uzi", "en")["chain@railgun.2"]
    assistant.on_final("take a screenshot")
    assert any(t == "system.screenshot" for t, _ in ran)
    assert assistant.hidden.chain is None


# ------------------------------------------------------------------ the session's moments

def test_switch_moments_in_english():
    h, clock, reactions, _ = director("uzi")
    reactions.previous_id = "n"
    for _ in range(4):
        h.note_switch("n", "uzi")
    beat = h.switch_line()
    assert beat.text in lines_for("uzi", "en")["switch_spam"]


def test_the_third_same_command_and_a_streak():
    h, clock, *_ = director("n")
    out = ""
    for _ in range(3):
        clock.now += 10
        out = h.after("volume.set", {"level": 40}, True, "Громкость 40 процентов.", "Громкость 40 процентов.")
    assert any(line in out for line in lines_for("n", "en")["repeat_many"])
    assert out.startswith("Громкость 40 процентов.")  # the fact stays (localize turns it into English later)
    assert i18n.localize(out).startswith("Volume 40 percent.")


def test_the_time_of_day_after_the_time():
    h, clock, _r, local = director("v", hour=20)
    out = h.after("system.time", {}, True, "Сейчас 20:05.", "Сейчас 20:05.")
    assert i18n.localize(out) == f"It's 8:05 PM. {lines_for('v', 'en')['time@evening'][0]}"


def test_the_days_summary_counts_the_session_in_english():
    h, clock, *_ = director("j")
    h.after("volume.set", {"level": 40}, True, "Громкость 40 процентов.", "Громкость 40 процентов.")
    out = h.after("briefing.evening", {}, True, "Итоги дня.", "Итоги дня.")
    assert "Commands this session: 1, of them failed: 0." in out


def test_night_and_morning_greetings():
    h, *_ = director("cyn", hour=2)
    assert h.startup() in lines_for("cyn", "en")["startup_night"]
    out = h.after("volume.set", {"level": 40}, True, "Громкость 40 процентов.", "Громкость 40 процентов.")
    assert any(line in out for line in lines_for("cyn", "en")["night_first"])


def test_j_opens_the_working_day_in_english():
    h, clock, _r, local = director("j", hour=9, weekday=1)
    beat = h.ambient(10, False)
    assert beat is not None and beat.text in lines_for("j", "en")["shift_start"]
    local["now"] = local["now"].replace(hour=18)
    assert h.ambient(10, False).text in lines_for("j", "en")["shift_end"]


def test_the_weekly_count_is_told_in_english():
    h, clock, *_ = director("uzi", usage_stats=True)
    for i in range(6):
        h.usage.record("YouTube", 1.0 + i)
    clock.now = 10 * 86400
    beat = h.ambient(10, False)
    assert beat is not None and "The most opened through me is YouTube: 6 times." in beat.text
    assert not CYRILLIC.search(beat.text)


def test_with_the_eggs_off_only_help_remains():
    h, *_ = director("uzi", easter_eggs=False)
    assert h.answer("what do you think about n") is None
    assert "A timer is a countdown" in h.answer("what is a timer").text


def test_russian_phrases_do_not_trigger_in_english_and_back():
    h, *_ = director("uzi")
    assert h.answer("что ты думаешь об эн") is None
    i18n.set_language("ru")
    h2, *_ = director("uzi")
    assert h2.answer("what do you think about n") is None
    assert h2.answer("что ты думаешь об эн").text in lines_for("uzi")["about@n"]


@pytest.mark.parametrize("drone", DRONES)
def test_every_hidden_phrase_through_the_assistant(drone):
    from dronedesk.assistant import Assistant
    from test_assistant import FakeAI, FakeListener, FakeSpeaker, FakeUi
    from test_english import NOW, russian_tools

    registry, _ran = russian_tools()
    settings = Settings()
    settings.ui.character = drone
    clock = Clock()
    clock.now = NOW
    speaker = FakeSpeaker()
    assistant = Assistant(settings, Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), FakeUi(),
                          ai=FakeAI("MODEL"), clock=clock, threaded=False)
    assistant.on_character = lambda _id: None
    assistant.set_character(BY_ID[drone])
    assistant.start()
    name = BY_ID[drone].en_wake_words[0]
    lines = lines_for(drone, "en")
    theirs = {phrase for d, phrase in CHAIN_START.items() if d != drone}  # another drone's chain is not hers
    theirs |= {TOPIC[k] for k in TOPIC if not lines.get(f"topic@{k}")}  # the documents give her nothing to say on it
    for phrase in EVERY_PHRASE:
        if phrase in theirs:
            continue  # as in Russian: such a phrase is a question for the model
        before = len(speaker.said)
        assistant.on_final(f"{name} {phrase}")
        assistant.hidden.end_chain()
        clock.now += 10
        assert len(speaker.said) > before, (drone, phrase)
        said = speaker.said[-1]
        assert said != "MODEL", (drone, phrase)  # answered by her library, not the model
        assert not CYRILLIC.search(said), (drone, phrase, said)
