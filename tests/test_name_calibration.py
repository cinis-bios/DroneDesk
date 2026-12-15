"""The name calibration: the user says "<имя>, который час" three times, the spellings the recogniser gave are learned.

The spellings below are the ones a synthetic voice really produced through Qwen3-ASR (Ви -> "вы"/"для", Эн -> "н"/
"от кого"); the voice of the user was not tested. Nothing is recorded: the calibration only ever sees recognised text.
"""

import pytest

from dronedesk.assistant import State
from dronedesk.calibration import MAX_LEARNED, NameCalibration
from dronedesk.characters import BY_ID
from dronedesk.config import Settings

from test_assistant import world  # noqa: F401  (fixture)


def make(judge=lambda name: "", would_wake=lambda text: False, would_wake_with=None, rejects=lambda form: "", **kw):
    # by default a spelling that is learned makes a phrase wake her when it starts with that spelling
    if would_wake_with is None:
        def would_wake_with(forms, text):
            return any(text.split()[:len(f.split())] == f.split() for f in forms)
    return NameCalibration("V", "Ви", judge=judge, would_wake=would_wake, would_wake_with=would_wake_with, rejects=rejects, **kw)


# ------------------------------------------------------------------- the calibration alone


@pytest.mark.parametrize("heard,status,name", [
    ("вы который час", "new", "вы"),
    ("для какая сегодня дата", "new", "для"),
    ("от кого сколько времени", "new", "от кого"),
    ("для", "new", "для"),  # only the name was written
    ("который час", "no_name", ""),  # the name was lost
    ("сколько времени", "no_name", ""),
    ("", "silent", ""),
    ("погода сегодня очень хорошая вообще", "unclear", ""),
    ("раз два три который час", "unclear", "раз два три"),  # more than a name
])
def test_what_a_phrase_turns_out_to_be(heard, status, name):
    attempt = make().hear(heard)
    assert (attempt.status, attempt.name) == (status, name)


def test_a_different_phrase_is_asked_for_each_time():
    cal = make()
    asked = []
    for said in ("вы который час", "вы какая сегодня дата", "вы сколько времени"):
        asked.append(cal.prompt)
        cal.hear(said)
    assert asked == ["Ви, который час", "Ви, какая сегодня дата", "Ви, сколько времени"] and cal.prompt == ""


def test_a_name_she_already_knows_is_not_new():
    cal = make(judge=lambda name: "strong" if name == "ви" else "")
    assert cal.hear("ви который час").status == "known"


def test_a_spelling_that_may_not_be_learned_says_why():
    cal = make(rejects=lambda form: "это имя другого дрона (N)" if form == "эн" else "")
    attempt = cal.hear("эн который час")
    assert (attempt.status, attempt.why) == ("rejected", "это имя другого дрона (N)")
    assert cal.learnable() == []


def test_it_is_over_after_the_rounds_and_takes_nothing_more():
    cal = make(rounds=3)
    for said in ("вы который час", "для который час", "вы который час"):
        assert not cal.done
        cal.hear(said)
    assert cal.done and cal.hear("ещё раз который час") is None and len(cal.attempts) == 3


def test_a_silent_attempt_counts_but_there_is_a_limit():
    cal = make(rounds=3, max_attempts=3)
    for _ in range(3):
        cal.hear("")
    assert cal.done
    assert "ни разу" in cal.summary()


def test_a_spelling_heard_once_is_a_guess_and_is_not_kept():
    cal = make()
    for said in ("здесь который час", "взя какая сегодня дата", "уззь сколько времени"):  # what a synthetic voice gave for "Узи"
        cal.hear(said)
    assert cal.learnable() == []
    summary = cal.summary()
    assert "Каждый раз написание выходило разным" in summary and "«здесь»" in summary and "кликом" in summary


def test_the_most_often_heard_spelling_comes_first():
    cal = make(rounds=5)
    for said in ("для который час", "вы какая сегодня дата", "для сколько времени", "вы который час", "для который час"):
        cal.hear(said)
    assert cal.learnable() == ["для", "вы"]


def test_a_spelling_that_does_not_make_her_wake_is_not_kept_and_the_summary_says_why():
    """The recogniser glued the name to the next word ("векоторый"): knowing "ве" would not wake her."""
    cal = make(would_wake_with=lambda forms, text: False)
    for said in ("ве который час", "ве какая сегодня дата", "ве сколько времени"):
        cal.hear(said)
    assert cal.repeated() == ["ве"] and cal.learnable() == []
    assert "повторяется, но не помогает" in cal.summary() and "сливает" in cal.summary()


def test_three_tries_without_a_repeat_ask_for_more_up_to_six():
    cal = make()
    for said in ("здесь который час", "узик какая сегодня дата", "уздесь сколько времени"):
        cal.hear(said)
    assert not cal.done and cal.progress.startswith("Попытка 4 из 6")  # new spellings, none twice: more samples may show one
    cal.hear("уздесь который час")  # the fourth repeats the third
    assert cal.done and cal.learnable() == ["уздесь"] and cal.progress == "Готово."


def test_it_stops_at_six_whatever_the_recogniser_does():
    cal = make()
    for i in range(6):
        assert not cal.done
        cal.hear(f"форма{i} который час")
    assert cal.done and cal.learnable() == [] and "Каждый раз написание выходило разным" in cal.summary()


@pytest.mark.parametrize("said", [
    ["ви который час"] * 3,  # already known (the judge says so below)
    ["", "", ""],  # nothing is ever written
    ["который час", "какая сегодня дата", "сколько времени"],  # the name is lost every time
    ["эн который час", "эн какая сегодня дата", "эн сколько времени"],  # not allowed to be a name
])
def test_it_does_not_drag_on_when_more_samples_cannot_help(said):
    cal = make(judge=lambda name: "strong" if name == "ви" else "", rejects=lambda form: "имя другого дрона" if form == "эн" else "")
    for text in said:
        cal.hear(text)
    assert cal.done and len(cal.attempts) == 3


def test_the_summary_counts_what_works_now_and_after_by_the_real_rule():
    woke = {"вы который час"}
    cal = make(would_wake=lambda text: text in woke)
    for said in ("вы который час", "для какая сегодня дата", "для сколько времени"):
        cal.hear(said)
    assert (cal.understood_now, cal.understood_after) == (1, 3)
    summary = cal.summary()
    assert "1 из 3" in summary and "3 из 3" in summary and "«для»" in summary and "перед командой" in summary


def test_the_after_count_is_not_a_promise_the_rule_does_not_keep():
    """Two of the three phrases would wake her with the new spelling, the third (spoken differently) would not."""
    cal = make(would_wake_with=lambda forms, text: text.startswith("для который") or text.startswith("для сколько"))
    for said in ("для который час", "для какая сегодня дата", "для сколько времени"):
        cal.hear(said)
    assert cal.understood_now == 0 and cal.understood_after == 2 and "2 из 3" in cal.summary()


def test_a_name_that_is_understood_only_sometimes_says_so_first():
    cal = make(judge=lambda name: "strong" if name == "узи" else "", would_wake=lambda text: text.split()[0] == "узи", rounds=3)
    for said in ("узи который час", "узел какая сегодня дата", "лозей сколько времени", "узик который час", "узел какая сегодня дата"):
        cal.hear(said)
    assert cal.learnable() == ["узел"]  # heard twice
    cal2 = make(judge=lambda name: "strong" if name == "узи" else "", would_wake=lambda text: text.split()[0] == "узи")
    for said in ("узи который час", "узел какая сегодня дата", "лозей сколько времени", "узик который час", "уздесь какая сегодня дата",
                 "узык сколько времени"):
        cal2.hear(said)
    assert cal2.done and cal2.learnable() == [] and cal2.summary().startswith("Сейчас она откликнулась бы на 1 из 6.")
    assert "Остальные разы написание выходило разным" in cal2.summary()


def test_a_name_that_is_already_understood_has_nothing_to_add():
    cal = make(judge=lambda name: "strong", would_wake=lambda text: True)
    for _ in range(3):
        cal.hear("ви который час")
    assert cal.learnable() == [] and "Добавлять нечего" in cal.summary()


def test_every_attempt_has_a_line_for_the_window():
    cal = make(judge=lambda name: "weak" if name == "вы" else "", rejects=lambda form: "слишком обычное слово" if form == "и" else "",
               rounds=5)
    for said in ("вы который час", "для который час", "и который час", "который час", ""):
        cal.hear(said)
    lines = [cal.describe(a) for a in cal.attempts]
    assert lines == ["«вы»: уже знаю, зовёт перед командой", "«для»: новое написание", "«и»: слишком обычное слово",
                     "«который час»: имя не записалось", "ничего не услышала"]


def test_the_window_is_told_about_every_change():
    cal = make()
    seen = []
    cal.on_change = lambda: seen.append(cal.live or len(cal.attempts))
    cal.partial("вы кото")
    cal.hear("вы который час")
    assert seen == ["вы кото", 1]


# ------------------------------------------------------------- with the assistant


def calibrate(assistant, voice, said):
    cal = assistant.start_name_calibration()
    for text in said:
        assistant.on_final(text)
    return cal


def test_the_calibration_runs_nothing_and_says_nothing(world):
    assistant, ran, speaker, listener, *_ = world
    assistant.set_character(BY_ID["v"])
    cal = assistant.start_name_calibration()
    assert assistant.state is State.LISTENING and listener.open and assistant.calibration is cal
    assistant.on_final("открой телеграм")  # a real command, said by mistake
    assistant.on_final("ви открой телеграм")
    assert ran == [] and speaker.said == []
    assert [a.status for a in cal.attempts] == ["rejected", "unclear"]  # the first one is seen as a command, not a name


def test_it_keeps_the_microphone_open_however_long_it_takes(world):
    assistant, *_rest, clock = world
    assistant.start_name_calibration()
    for _ in range(6):
        clock.now += 30
        assistant.tick()
    assert assistant.state is State.LISTENING


def test_what_was_learned_wakes_her_in_front_of_a_command_and_only_there(world):
    assistant, ran, speaker, listener, *_ = world
    assistant.set_character(BY_ID["v"])
    cal = calibrate(assistant, "v", ["для который час", "для какая сегодня дата", "вы сколько времени"])
    assert [a.status for a in cal.attempts] == ["new", "new", "known"]  # "вы" is a built-in weak form of Ви
    assert (cal.understood_now, cal.understood_after) == (1, 3)  # counted with the real rule: 2 more would wake her
    assistant.on_final("для открой телеграм")
    assert ran == []  # calibration still owns the phrases
    assert assistant.apply_name_calibration(cal) == ["для"]
    assistant.end_name_calibration()
    assert assistant.state is State.WAITING and listener.open and assistant.calibration is None
    assistant.on_final("для открой телеграм")
    assert ran == [("open", "tg")]
    assistant.on_final("для расскажи про чёрную дыру")  # a weak spelling is never enough for a chat
    assistant.on_final("для")
    # one thing said, about the one command that ran; V's own wording, with the fact (what she opens) intact
    assert ran == [("open", "tg")] and len(speaker.said) == 1 and "Telegram" in speaker.said[0]


def test_a_spelling_of_two_words_works_too(world):
    assistant, ran, *_ = world
    assistant.set_character(BY_ID["n"])
    cal = calibrate(assistant, "n", ["от кого который час", "от кого какая сегодня дата", "от кого сколько времени"])
    assistant.apply_name_calibration(cal)
    assistant.end_name_calibration()
    assistant.on_final("от кого открой телеграм")
    assert ran == [("open", "tg")]
    assistant.on_final("от кого")
    assert ran == [("open", "tg")]


def test_it_is_learned_for_the_active_drone_only(world):
    assistant, ran, *_ = world
    assistant.set_character(BY_ID["v"])
    cal = calibrate(assistant, "v", ["для который час", "для какая сегодня дата", "для сколько времени"])
    assistant.apply_name_calibration(cal)
    assistant.end_name_calibration()
    assistant.set_character(BY_ID["j"])
    assistant.on_final("для открой телеграм")
    assert ran == [] and assistant.settings.wake.learned == {"v": ["для"]}


@pytest.mark.parametrize("form,why", [
    ("эн", "другого дрона"), ("джей", "другого дрона"), ("узи", "другого дрона"), ("сын", "другого дрона"),  # "сын" is Син's
    ("открой", "начинает команды"), ("включи", "начинает команды"),
    ("стоп", "команда"), ("и", "одна буква"), ("но", "обычное слово"), ("она", "обычное слово"),
    ("раз два три", "длинное"),
])
def test_what_must_never_become_a_name(world, form, why):
    assistant, *_ = world
    assistant.set_character(BY_ID["v"])
    assert why in assistant._unfit_as_name(form)


@pytest.mark.parametrize("form", ["для", "от кого", "вишня", "уважаемый"])
def test_what_may(world, form):
    assistant, *_ = world
    assistant.set_character(BY_ID["v"])
    assert assistant._unfit_as_name(form) == ""


def test_only_a_few_spellings_are_kept_the_newest(world):
    assistant, *_ = world
    assistant.set_character(BY_ID["v"])
    for i in range(MAX_LEARNED + 3):
        cal = make(rounds=2)
        cal.learnable = lambda i=i: [f"форма{i}"]  # what a finished calibration would offer
        assistant.apply_name_calibration(cal)
    kept = assistant.settings.wake.learned["v"]
    assert len(kept) == MAX_LEARNED and kept[-1] == f"форма{MAX_LEARNED + 2}"


def test_a_calibration_started_while_asleep_gives_the_microphone_back_asleep(world):
    assistant, _ran, _speaker, listener, *_ = world
    assistant.settings.wake.enabled = False  # click-only: the microphone is normally closed
    assistant.sleep()
    assert not listener.open
    assistant.start_name_calibration()
    assert listener.open and assistant.state is State.LISTENING
    assistant.end_name_calibration()
    assert assistant.state is State.SLEEPING and not listener.open


def test_forgetting_removes_what_was_learned(world):
    assistant, *_ = world
    assistant.set_character(BY_ID["v"])
    assistant.apply_name_calibration(calibrate(assistant, "v", ["для который час", "для какая сегодня дата", "для сколько времени"]))
    assistant.end_name_calibration()
    assistant.forget_name_calibration()
    assert assistant.settings.wake.learned == {}


def test_what_was_learned_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    settings.wake.learned = {"v": ["для"], "n": ["от кого"]}
    settings.power.below_percent = 30
    settings.save()
    again = Settings.load()
    assert again.wake.learned == {"v": ["для"], "n": ["от кого"]} and again.power.below_percent == 30
