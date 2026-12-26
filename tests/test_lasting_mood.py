"""IDEAS_PLAN item 3: a lasting mood per drone that drifts with how she is treated and fades back in about 10 minutes. It
only chooses among recorded lines (a mood-tagged variant where one exists) and never touches a fact."""

import random
from types import SimpleNamespace

from dronedesk import i18n
from dronedesk.reactions import LASTING_HALF_LIFE_S, LastingMood, Reactions
from dronedesk.voicelines import base


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_praise_warms_and_a_streak_of_it_fires_her_up():
    clock = Clock()
    mood = LastingMood(clock)
    assert mood.mood("uzi") == "neutral"
    assert mood.treat("uzi", "compliment") == "warm"
    clock.now += 30
    assert mood.treat("uzi", "compliment") == "hyped"


def test_rudeness_cools_her():
    mood = LastingMood(Clock())
    assert mood.treat("n", "criticism") == "cold"


def test_it_fades_back_to_neutral_in_about_ten_minutes():
    clock = Clock()
    mood = LastingMood(clock)
    for _ in range(4):
        mood.treat("v", "compliment")  # as warm as she gets (capped)
    assert mood.mood("v") == "hyped"
    clock.now += 5 * 60
    assert mood.mood("v") in ("warm", "hyped")  # still there after five minutes
    clock.now += 7 * 60
    assert mood.mood("v") == "neutral"  # gone by twelve
    assert abs(mood.score("v")) < 0.4


def test_decay_is_halving_and_the_score_is_capped():
    clock = Clock()
    mood = LastingMood(clock)
    for _ in range(10):
        mood.treat("j", "criticism")
    assert mood.score("j") == -3.0
    clock.now += LASTING_HALF_LIFE_S
    assert abs(mood.score("j") + 1.5) < 1e-9


def test_kindness_after_rudeness_meets_in_the_middle():
    mood = LastingMood(Clock())
    mood.treat("cyn", "criticism")
    mood.treat("cyn", "compliment")
    assert mood.mood("cyn") == "neutral"


def test_each_drone_keeps_her_own_mood():
    mood = LastingMood(Clock())
    mood.treat("uzi", "compliment")
    assert mood.mood("uzi") == "warm" and mood.mood("n") == "neutral"


def test_unknown_treatment_changes_nothing():
    mood = LastingMood(Clock())
    assert mood.treat("uzi", "who") == "neutral" and mood.score("uzi") == 0.0


def reactions(lines):
    clock = Clock()
    r = Reactions(clock, rng=random.Random(1))
    r.set_character(SimpleNamespace(id="uzi", lines=lines))
    r.lines = dict(lines)
    return r, clock


def test_a_mood_tagged_line_is_picked_where_one_exists():
    r, _clock = reactions({"success": ("Готово.",), "success~warm": ("Для тебя — легко.",)})
    assert r.pick("success") == "Готово."
    r.treat("compliment")
    assert r.pick("success") == "Для тебя — легко."


def test_without_a_tagged_line_the_mood_is_ignored():
    r, _clock = reactions({"success": ("Готово.",)})
    r.treat("criticism")
    assert r.lasting_mood() == "cold"
    assert r.pick("success") == "Готово."


def test_a_tagged_slot_line_still_keeps_the_fact():
    r, _clock = reactions({"app_launch": ("Открываю {label}.",), "app_launch~warm": ("Уже открываю {label}!", "Без слота.")})
    r.treat("compliment")
    for _ in range(5):
        assert r.pick("app_launch", label="Telegram") == "Уже открываю Telegram!"


def test_the_tagged_line_fades_with_the_mood():
    r, clock = reactions({"success": ("Готово.",), "success~warm": ("Для тебя — легко.",)})
    r.treat("compliment")
    clock.now += 15 * 60
    assert r.pick("success") == "Готово."


def test_a_result_fact_survives_any_mood():
    r, _clock = reactions({"success": ("Готово.",), "failure~cold": ("Ну и ладно.",), "failure": ("Бывает.",)})
    r.treat("criticism")
    said = r.present("files.find", {}, False, "Не нашла файл отчёт.docx.")
    assert said.startswith("Не нашла файл отчёт.docx.")


def test_tagged_categories_count_as_their_base():
    assert base("success~warm") == "success" and base("avatar_switch@n") == "avatar_switch"


def test_tray_words():
    clock = Clock()
    mood = LastingMood(clock)
    assert mood.words("uzi") == ""
    mood.treat("uzi", "compliment")
    assert mood.words("uzi") == "тёплое настроение"
    i18n.set_language("en", "auto")
    assert mood.words("uzi") == "in a warm mood"


# ---------------------------------------------------------------- in the assistant

from test_assistant import world  # noqa: E402,F401 - the fixture


def test_praise_and_insults_through_the_assistant(world):
    assistant, _ran, _speaker, _listener, _ui, _ai, clock = world
    assistant.on_final("нори ты молодец")
    assert assistant.reactions.lasting_mood() in ("warm", "hyped")
    assistant.speech_finished()
    for _ in range(3):
        clock.now += 5  # the same phrase twice within 2 s is taken once
        assistant.on_final("нори ты тупая")
        assistant.speech_finished()
    assert assistant.reactions.lasting_mood() == "cold"


def test_an_unanswered_idle_remark_counts_as_ignored(world):
    assistant, *_rest, clock = world
    assistant._remark_at = clock.now
    assistant._last_activity = clock.now - 10
    assistant._maybe_idle_remark(clock.now + 121)
    assert assistant.reactions.lasting.score(assistant.reactions.character_id) < 0
    assert assistant._remark_at is None


def test_an_answered_idle_remark_is_not_ignored(world):
    assistant, *_rest, clock = world
    assistant._remark_at = clock.now
    assistant._last_activity = clock.now + 30
    assistant._maybe_idle_remark(clock.now + 121)
    assert assistant.reactions.lasting.score(assistant.reactions.character_id) == 0
