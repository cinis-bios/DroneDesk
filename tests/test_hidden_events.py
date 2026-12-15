"""The hidden events (dronedesk/hidden.py, dronedesk/voicelines/hidden.py): the drones' world, the 20 switches, the dialogue chains,
the moments a session creates, the night, J's working day, the opt-in count, and the one gate that keeps all of it rare.

MOCKED: the tools (a fake registry), the speaker, the microphone, the model, the local hour (conftest pins a weekday
afternoon; the tests here set their own). Nothing real is opened or written outside tmp_path.
"""

import datetime as dt
import random
import time

import pytest

from dronedesk import hidden
from dronedesk.characters import BY_ID
from dronedesk.commands.engine import Engine, NoMatch
from dronedesk.config import Settings
from dronedesk.hidden import BODY, CHAINS, Hidden, Usage
from dronedesk.reactions import Reactions
from dronedesk.voicelines import CATEGORIES, lines_for

from test_assistant import Clock, Resolver  # noqa: E402
from test_personality import say, world  # noqa: E402,F401  (fixture)

DRONES = ("uzi", "n", "v", "j", "cyn")
SPOKEN = {"uzi": "узи", "n": "эн", "v": "ви", "j": "джей", "cyn": "син"}

# a phrase for every hidden trigger, as the recogniser writes it
ABOUT = {"uzi": "что ты думаешь об узи", "n": "что ты думаешь об эн", "v": "как ты относишься к ви",
         "j": "расскажи про джей", "cyn": "кто такая син", "solver": "абсолютный солвер", "tessa": "что ты знаешь о тессе",
         "nori": "кто такая нори", "khan": "что ты думаешь о хане", "lizzy": "кто такая лиззи", "thad": "расскажи про теда"}
WORLD = {"humans": "куда делись люди", "copper9": "что такое коппер 9", "colony": "расскажи про колонию",
         "company": "на кого ты работаешь", "drones": "кто такие дроны убийцы"}
TOPIC = {"dogs": "собаки", "pen": "хочешь ручку", "glasses": "твои очки", "basement": "что в подвале",
         "railgun": "рельсотрон", "handshake": "секретное рукопожатие", "sun": "ты боишься солнца", "oil": "хочешь масла",
         "manga": "манга", "prom": "выпускной", "gala": "бал в поместье", "plan": "какой у тебя план"}
UNUSUAL = {"fly": "ты умеешь летать", "food": "свари мне кофе", "selfdestruct": "самоуничтожься",
           "meaning": "в чем смысл жизни"}
CHAIN_START = {"uzi": "расскажи про свой рельсотрон", "n": "ты любишь собак", "v": "что ты скрываешь",
               "j": "отчет за квартал", "cyn": "давай поиграем"}
EVERY_PHRASE = (list(ABOUT.values()) + list(WORLD.values()) + list(TOPIC.values()) + list(UNUSUAL.values())
                + list(CHAIN_START.values()) + ["что такое таймер", "что такое напоминание", "что я чаще всего открываю"])


def director(drone="uzi", hour=14, weekday=2, **ui):
    """A Hidden on its own: a real Reactions for the drone, a fake clock, a pinned local time."""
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
def test_every_hidden_category_is_known_and_every_drone_has_her_chain(drone):
    lines = lines_for(drone)
    for category in lines:
        assert category.split("@")[0] in CATEGORIES, category
    name = CHAINS[drone][0]
    for step in ("1", "2", "3", "no"):
        assert lines.get(f"chain@{name}.{step}"), f"{drone}: chain step {step}"
    assert lines[f"chain@{name}.1"][0].endswith("?") and lines[f"chain@{name}.2"][0].endswith("?")
    assert not lines[f"chain@{name}.3"][0].endswith("?")  # the last step asks nothing: no endless dialogue


def test_all_twenty_switches_have_their_own_lines():
    seen: set[str] = set()
    for new in DRONES:
        for old in DRONES:
            if old == new:
                continue
            options = lines_for(new).get(f"avatar_switch@{old}", ())
            assert len(options) >= 4, f"{old} -> {new}: {len(options)}"
            assert not seen & set(options), f"{old} -> {new}: a line shared with another switch"
            seen |= set(options)
    assert len(seen) >= 80


def test_no_relation_is_invented_where_the_documents_have_none():
    """V's and J's documents give them nothing on Nori; Cyn's nothing on Lizzy or Thad: they claim nothing."""
    for drone, who in (("v", "nori"), ("v", "khan"), ("j", "nori"), ("cyn", "lizzy"), ("cyn", "thad")):
        assert f"about@{who}" not in lines_for(drone)
        h, *_ = director(drone)
        assert h.answer(ABOUT[who]).text in lines_for(drone)["about_unknown"]


# ------------------------------------------------------------------ commands win


@pytest.mark.parametrize("phrase", EVERY_PHRASE)
def test_no_hidden_phrase_is_a_command(phrase):
    assert isinstance(Engine(Resolver(), clock=Clock()).match(phrase), NoMatch), phrase


@pytest.mark.parametrize("phrase", ["открой телеграм", "поставь таймер на 5 минут", "сделай громче", "который час",
                                    "переключись на ви", "найди собак в интернете"])
def test_ordinary_commands_are_not_hidden_phrases(phrase):
    h, *_ = director()
    assert h.answer(phrase) is None or not isinstance(Engine(Resolver(), clock=Clock()).match(phrase), NoMatch)


@pytest.mark.parametrize("drone", DRONES)
def test_every_trigger_gets_her_answer_every_time(drone):
    """A direct phrase is answered, always (no dice for whether), and in her own words."""
    h, clock, _r, _l = director(drone)
    mine = {line for options in lines_for(drone).values() for line in options}
    for table in (ABOUT, WORLD, UNUSUAL):
        for phrase in table.values():
            for _ in range(3):
                clock.now += 1
                beat = h.answer(phrase)
                assert beat is not None and beat.text, f"{drone}: {phrase}"
                assert beat.text in mine or beat.text in lines_for(drone).get("who", ()), f"{drone}: {beat.text}"


def test_the_assistant_answers_a_hidden_phrase_without_the_model(world):
    assistant, ran, speaker, ui, ai, clock = world
    events = []
    assistant.on_event = events.append
    said = say(world, "v", "что ты думаешь об узи")
    assert said in lines_for("v")["about@uzi"] and not ai.calls and not ran
    assert "smirk" in events
    said = say(world, "v", "абсолютный солвер")
    assert said in lines_for("v")["about@solver"] and "glitch" in events and "eyes:wide" in events


def test_a_real_question_still_goes_to_the_model(world):
    assistant, _ran, _speaker, _ui, ai, _clock = world
    say(world, "uzi", "почему собаки виляют хвостом когда радуются")
    assert ai.calls  # a long, real question is not a hidden phrase


# ------------------------------------------------------------------ chains


@pytest.mark.parametrize("drone", DRONES)
def test_a_chain_goes_three_steps_and_stops(world, drone):
    assistant, *_rest, clock = world
    name = CHAINS[drone][0]
    first = say(world, drone, CHAIN_START[drone])
    assert first in lines_for(drone)[f"chain@{name}.1"]
    assert assistant.state.name == "LISTENING"  # her question waits briefly for the answer
    assert say(world, drone, "да") in lines_for(drone)[f"chain@{name}.2"]
    assert say(world, drone, "да") in lines_for(drone)[f"chain@{name}.3"]
    assert assistant.hidden.chain is None  # over: no step four, no endless dialogue


def test_no_ends_a_chain_with_her_own_line(world):
    assistant, *_ = world
    say(world, "n", "ты любишь собак")
    assert say(world, "n", "нет") in lines_for("n")["chain@dogs.no"] and assistant.hidden.chain is None


def test_a_command_interrupts_a_chain_and_runs(world):
    assistant, ran, *_ = world
    say(world, "uzi", "расскажи про свой рельсотрон")
    said = say(world, "uzi", "открой телеграм")
    assert ran[-1] == ("open", "tg") and "Telegram" in said and assistant.hidden.chain is None


def test_an_unrelated_answer_leaves_the_chain_and_is_handled_as_usual(world):
    assistant, _ran, _speaker, _ui, ai, _clock = world
    say(world, "j", "отчет за квартал")
    say(world, "j", "какая погода будет в выходные на даче")
    assert assistant.hidden.chain is None and ai.calls  # no forced continuation: it went to the model


def test_an_unanswered_chain_blocks_nothing_and_expires():
    h, clock, *_ = director("cyn")
    assert h.answer("давай поиграем").question
    clock.now += hidden.CHAIN_TTL_S + 1
    assert h.chain_reply("да") is None and h.chain is None


def test_a_chain_does_not_start_again_soon():
    h, clock, *_ = director("v")
    assert h.answer("что ты скрываешь").question
    h.end_chain()
    clock.now += 60
    again = h.answer("что ты скрываешь")
    assert again is None or not again.question  # within the cooldown it is not started again


# ------------------------------------------------------------------ switching


def test_every_one_of_the_twenty_switches_speaks_of_the_drone_before(monkeypatch):
    monkeypatch.setattr(hidden, "SWITCH_ABOUT_CHANCE", 1.0)
    for old in DRONES:
        for new in DRONES:
            if old == new:
                continue
            h, clock, r, _ = director(old)
            clock.now += 1000
            r.set_character(BY_ID[new])
            h.note_switch(old, new)
            beat = h.switch_line()
            assert beat.text in lines_for(new)[f"avatar_switch@{old}"], f"{old} -> {new}: {beat.text}"
            assert beat.react == BODY[new]


def test_many_switches_in_a_few_minutes_are_noticed_once():
    h, clock, r, _ = director("uzi")
    order = ["n", "v", "j", "cyn", "uzi"]
    texts = []
    previous = "uzi"
    for drone in order * 2:
        clock.now += 20
        r.set_character(BY_ID[drone])
        h.note_switch(previous, drone)
        previous = drone
        texts.append(h.switch_line().text)
    spam = [t for t in texts if any(t in lines_for(d).get("switch_spam", ()) for d in DRONES)]
    assert len(spam) == 1  # once, then the cooldown


def test_coming_back_soon_and_switching_mid_work():
    h, clock, r, _ = director("uzi")
    clock.now += 1000
    r.set_character(BY_ID["n"])
    h.note_switch("uzi", "n")
    clock.now += 120
    r.set_character(BY_ID["uzi"])
    h.note_switch("n", "uzi")
    assert h.switch_line().text in lines_for("uzi")["switch_back"]
    h.after("system.time", {}, True, "Сейчас 14:05.", "Сейчас 14:05.")
    clock.now += 30
    r.set_character(BY_ID["j"])
    h.note_switch("uzi", "j")
    assert h.switch_line().text in lines_for("j")["switch_midwork"]


def test_the_assistant_switch_shows_her_body(world):
    assistant, *_ = world
    events = []
    assistant.on_event = events.append
    say(world, "uzi", "переключись на ви")
    assert assistant.character.id == "v" and ("smirk" in events or "annoyed" in events)


# ------------------------------------------------------------------ the session's moments


def test_the_third_same_command_is_noticed_once():
    h, clock, *_ = director("j")
    out = []
    for _ in range(4):
        clock.now += 5
        out.append(h.after("volume.set", {"level": 40}, True, "Громкость 40 процентов.", "Громкость 40 процентов."))
    remarks = [o for o in out if any(t in o for t in lines_for("j")["repeat_many"])]
    assert len(remarks) == 1 and all(o.startswith("Громкость 40 процентов.") for o in out)


def test_the_third_time_a_program_is_opened():
    h, clock, *_ = director("n")
    out = []
    for _ in range(4):
        clock.now += 700  # apart enough not to be "the same command again"
        out.append(h.after("apps.open", {"value": "tg", "label": "Telegram"}, True, "Открываю Telegram.", "Открываю Telegram."))
    assert sum(any(t in o for t in lines_for("n")["app_again"]) for o in out) == 1 and "Telegram" in out[2]


def test_a_streak_of_five_and_a_return_after_a_pause():
    h, clock, *_ = director("uzi")
    out = []
    h.note_phrase()
    for i in range(5):
        clock.now += 100
        out.append(h.after("system.battery", {"n": i}, True, f"Заряд {i}0 процентов.", f"Заряд {i}0 процентов."))
    assert any(t in out[-1] for t in lines_for("uzi")["streak"])
    clock.now += hidden.WELCOME_BACK_S + 5
    h.note_phrase()
    said = h.after("system.battery", {"n": 9}, True, "Заряд 90 процентов.", "Заряд 90 процентов.")
    assert said.startswith("Заряд 90 процентов.") and any(t in said for t in lines_for("uzi")["welcome_back"])


def test_her_name_called_ten_times_is_remarked_on_with_the_next_answer():
    h, clock, *_ = director("cyn")
    for _ in range(10):
        clock.now += 10
        h.note_called()
    said = h.after("system.battery", {}, True, "Заряд 50 процентов.", "Заряд 50 процентов.")
    assert said.startswith("Заряд 50 процентов.") and any(t in said for t in lines_for("cyn")["called_often"])


def test_only_one_remark_is_ever_added_and_the_fact_stays():
    h, clock, *_ = director("v")
    h.note_phrase()
    clock.now += hidden.WELCOME_BACK_S + 5
    h.note_phrase()
    framed = "Громкость 40 процентов. Так лучше?"  # her manner already added one
    said = h.after("volume.set", {"level": 40}, True, "Громкость 40 процентов.", framed)
    assert said.startswith("Громкость 40 процентов.") and "Так лучше?" not in said and said.count(".") <= 4


def test_a_rare_line_now_and_then_and_never_twice_in_an_hour(monkeypatch):
    monkeypatch.setattr(hidden, "RARE_CHANCE", 1.0)
    h, clock, *_ = director("j")
    first = h.after("keys.press", {}, True, "Готово.", "Сделано.")
    clock.now += 60
    second = h.after("keys.press", {"k": 1}, True, "Готово.", "Сделано.")
    assert first in lines_for("j")["rare"] and second == "Сделано."


def test_a_fact_is_never_replaced_by_a_rare_line(monkeypatch):
    monkeypatch.setattr(hidden, "RARE_CHANCE", 1.0)
    h, *_ = director("uzi")
    assert h.after("system.time", {}, True, "Сейчас 14:05.", "Сейчас 14:05.").startswith("Сейчас 14:05.")


def test_the_time_of_day_after_the_time():
    for hour, part in ((8, "morning"), (14, "day"), (19, "evening")):
        h, *_ = director("n", hour=hour)
        said = h.after("system.time", {}, True, "Сейчас 8:05.", "Сейчас 8:05.")
        assert said.startswith("Сейчас 8:05.") and said[len("Сейчас 8:05. "):] in lines_for("n")[f"time@{part}"]


def test_the_days_summary_counts_the_session():
    h, clock, *_ = director("j")
    h.after("system.battery", {}, True, "Заряд 50 процентов.", "Заряд 50 процентов.")
    h.after("apps.open", {"label": "X"}, False, "Не нашла X.", "Не нашла X.")
    said = h.after("briefing.evening", {}, True, "Итоги дня: выполнено: 0.", "Итоговый отчёт. Итоги дня: выполнено: 0.")
    assert "Итоги дня: выполнено: 0." in said and "За эту сессию команд: 2, из них не получилось: 1." in said
    assert any(t in said for t in lines_for("j")["report_end"])


# ------------------------------------------------------------------ night, startup, J's day


def test_at_night_answers_are_short_and_the_first_one_says_so():
    h, clock, *_ = director("uzi", hour=2)
    first = h.after("volume.set", {"level": 40}, True, "Громкость 40 процентов.", "Громкость 40 процентов. Так лучше?")
    assert first.startswith("Громкость 40 процентов.") and any(t in first for t in lines_for("uzi")["night_first"])
    clock.now += 700
    second = h.after("volume.set", {"level": 50}, True, "Громкость 50 процентов.", "Громкость 50 процентов. Так лучше?")
    assert second == "Громкость 50 процентов."  # the fact only
    assert h.quiet_now() and h.ambient(0, False) is None


def test_at_night_the_idle_remarks_stay_away(world):
    assistant, _ran, _speaker, ui, _ai, clock = world
    assistant.hidden.local_now = lambda: dt.datetime(2026, 11, 4, 2, 0)
    clock.now += 3 * 3600
    assistant._next_idle = 0
    before = len(ui.bubbles)
    assistant.tick()
    assert len(ui.bubbles) == before


def test_the_greeting_follows_the_hour():
    h, *_ = director("v", hour=1)
    assert h.startup() in lines_for("v")["startup_night"]
    h, *_ = director("v", hour=14)
    assert h.startup() == ""


def test_the_rare_greeting(monkeypatch):
    monkeypatch.setattr(hidden, "STARTUP_RARE_CHANCE", 1.0)
    h, *_ = director("cyn")
    assert h.startup() in lines_for("cyn")["startup_rare"]


def test_j_opens_and_closes_the_working_day_once_on_weekdays_only():
    h, clock, _r, local = director("j", hour=9)
    assert h.ambient(10, False).text in lines_for("j")["shift_start"]
    assert h.ambient(10, False) is None  # once a day
    local["now"] = local["now"].replace(hour=18)
    beat = h.ambient(10, False)
    assert beat.text in lines_for("j")["shift_end"] and beat.react == "tie" and beat.voice is False
    weekend, *_ = director("j", hour=18, weekday=5)
    assert weekend.ambient(10, False) is None
    other, *_ = director("uzi", hour=18)
    assert other.ambient(10, False) is None  # J's alone
    away, *_ = director("j", hour=18)
    assert away.ambient(20 * 60, False) is None and away.ambient(10, True) is None  # nobody there


# ------------------------------------------------------------------ the switches of the user


def test_with_the_eggs_off_only_help_remains():
    h, clock, *_ = director("n", easter_eggs=False)
    assert h.answer("ты любишь собак") is None and h.answer("что ты думаешь об узи") is None
    assert "Таймер" in h.answer("что такое таймер").text  # an explanation is help, not an egg
    assert h.after("volume.set", {}, True, "Громкость 40 процентов.", "Громкость 40 процентов.") == "Громкость 40 процентов."
    assert h.startup() == "" and h.quiet_now()


def test_with_the_eggs_off_the_assistant_behaves_as_before(world):
    assistant, _ran, _speaker, _ui, ai, _clock = world
    assistant.settings.ui.easter_eggs = False
    say(world, "uzi", "что ты думаешь об эн")
    assert ai.calls  # not hers to answer any more: the model, as before


def test_the_minimal_mode_answers_but_never_volunteers():
    h, clock, *_ = director("uzi", egg_mode="minimal")
    assert h.answer("что ты думаешь об эн").text in lines_for("uzi")["about@n"]
    for _ in range(4):
        clock.now += 5
        said = h.after("volume.set", {"level": 1}, True, "Громкость 1 процент.", "Громкость 1 процент.")
        assert said == "Громкость 1 процент."
    assert h.quiet_now() and h.ambient(0, False) is None


def test_the_night_quiet_can_be_switched_off():
    h, *_ = director("uzi", hour=2, night_quiet=False)
    assert not h.night() and not h.quiet_now()


# ------------------------------------------------------------------ the opt-in count


def test_nothing_is_counted_unless_switched_on(tmp_path):
    h, clock, *_ = director("uzi")
    h.usage = Usage(tmp_path / "usage.json")
    h.after("apps.open", {"label": "Telegram"}, True, "Открываю Telegram.", "Открываю Telegram.")
    assert not (tmp_path / "usage.json").exists()
    assert "выключен" in h.answer("что я чаще всего открываю").text


def test_the_count_is_kept_and_told_once_a_week(tmp_path):
    h, clock, *_ = director("j", usage_stats=True)
    h.usage = Usage(tmp_path / "usage.json")
    for label in ("Telegram", "Telegram", "Telegram", "браузер", "YouTube"):
        clock.now += 700
        h.after("apps.open", {"label": label}, True, f"Открываю {label}.", f"Открываю {label}.")
    assert Usage(tmp_path / "usage.json").counts == {"Telegram": 3, "браузер": 1, "YouTube": 1}  # names and numbers only
    assert h.answer("что я чаще всего открываю").text == "Чаще всего через меня открывают Telegram: 3 раза. Всего открыто: 5 раз."
    assert h.ambient(0, False) is None  # not a week yet
    clock.now += 8 * 86400
    beat = h.ambient(0, False)
    assert beat is not None and "Telegram: 3 раза." in beat.text
    assert h.ambient(0, False) is None  # told: next week


# ------------------------------------------------------------------ body, speed


def test_every_body_reaction_is_one_the_avatar_has():
    from dronedesk.ui.animation import CLIPS  # the moves the avatar has (they lived in Avatar.react before the state machine)

    for kind in (*BODY.values(), "glitch", "annoyed"):
        assert kind in CLIPS, kind


def test_hidden_phrases_cost_nothing():
    h, clock, *_ = director("n")
    started = time.perf_counter()
    for i in range(300):
        for phrase in EVERY_PHRASE:
            h.answer(phrase)
        h.end_chain()
        h._fired.clear()
    per_phrase = (time.perf_counter() - started) / (300 * len(EVERY_PHRASE))
    assert per_phrase < 0.002  # well under a millisecond or two: no model, no file


def test_the_chain_triggers_belong_to_their_drone_only():
    """Another drone does not start N's dog chain: she answers with her own line about dogs, or nothing."""
    for drone in ("uzi", "v", "j", "cyn"):
        h, *_ = director(drone)
        beat = h.answer("ты любишь собак")
        assert beat is None or not beat.question


def test_n_s_own_lines_keep_their_grammar_and_only_the_tools_words_are_turned(world):
    """N's lines are written as a he already: "она сказала" in his line about V must stay. The tools' feminine verbs about
    the assistant ("Не нашла.") are turned for him."""
    from dronedesk.tools.base import Result

    assistant, _ran, _speaker, ui, _ai, _clock = world
    assistant.set_character(BY_ID["n"])
    line = "Я вместо V! Она бы сказала, что я слишком весёлый. А я и правда весёлый!"
    assistant._finish(Result.done(line), tool=None)
    assert ui.bubbles[-1][1] == line
    assistant._finish(Result.fail("Не нашла такой файл."), tool="files.find")
    assert ui.bubbles[-1][1].startswith("Не нашёл такой файл.")
