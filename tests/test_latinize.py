"""English words heard in Russian letters: the guard, the model wrapper, and how the assistant uses them.

MOCKED: the language model (a fake `chat`) and the whole assistant world. Nothing here talks to Ollama;
how the real model answers is measured by hand (see ROADMAP.md).
"""

import difflib

import numpy as np
import pytest

from dronedesk.assistant import Assistant
from dronedesk.commands.engine import Engine
from dronedesk.config import AiConfig, Settings
from dronedesk.latinize import Latinizer, apply, sound_of_latin, sound_of_russian
from dronedesk.speech.doubt import GAP_DOUBTFUL, Doubt, WordDoubt
from dronedesk.tools.base import Param, Registry, Result, Tool

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


def flagged(*words, gap=0.6, latin=None):
    """Words the sound flagged, with the Latin reading it had for each (`latin` = {word: reading})."""
    return {w: Doubt(gap, (latin or {}).get(w, "")) for w in words}


def alike(russian, english):
    return difflib.SequenceMatcher(None, sound_of_russian(russian), sound_of_latin(english)).ratio()


# ------------------------------------------------------------------ sounds alike


@pytest.mark.parametrize("russian,english", [
    ("имэджин драгонс", "Imagine Dragons"), ("айфон ревью", "iPhone review"), ("линкин парк", "Linkin Park"),
    ("билли айлиш", "Billie Eilish"), ("шейп оф ю", "Shape of You"), ("тик ток", "TikTok"), ("дискорд", "Discord"),
    ("свит чайлд о майн", "Sweet Child o' Mine"), ("майнкрафт гайд", "Minecraft guide"),
])
def test_an_english_spelling_sounds_like_the_russian_one(russian, english):
    assert alike(russian, english) >= 0.8


@pytest.mark.parametrize("russian,other", [
    ("эйстра", "Einstürzende Neubauten"), ("блюбук", "Spotify"), ("новая вкладка", "New York"),
])
def test_an_invented_name_does_not(russian, other):
    assert alike(russian, other) < 0.8


# ----------------------------------------------------------------------- guard


@pytest.mark.parametrize("heard,answer,doubtful,expected", [
    ("поставь музыку имэджин драгонс", "поставь музыку Imagine Dragons", flagged("имэджин", "драгонс"),
     "поставь музыку Imagine Dragons"),
    ("найди в ютубе айфон ревью", "найди в ютубе iPhone review", flagged("айфон", "ревью"), "найди в ютубе iPhone review"),
    # the model dropped a Russian word: it stays, the English words are still respelled
    ("включи песню шейп оф ю", "включи Shape of You", flagged("шейп", "оф", "ю"), "включи песню Shape of You"),
    # a Russian word the model rewrote is put back
    ("поставь музыку имэджин драгонс", "поставьте музыку Imagine Dragons", flagged("имэджин", "драгонс"),
     "поставь музыку Imagine Dragons"),
    # case only is not a change
    ("найди погода в ташкенте", "найди погода в Ташкенте", flagged("в"), "найди погода в ташкенте"),
])
def test_the_guard_takes_what_the_model_got_right(heard, answer, doubtful, expected):
    assert apply(heard, answer, doubtful) == expected


@pytest.mark.parametrize("heard,answer,doubtful", [
    ("поставь музыку эйстра", "поставь музыку Einstürzende Neubauten", flagged("эйстра")),  # not Latin-only
    ("поставь музыку эйстра", "поставь музыку Earth", flagged("эйстра")),  # invented, does not sound alike
    ("поставь музыку новая вкладка", "поставь музыку New York", flagged("вкладка", gap=1.2)),
    ("поставь музыку имэджин драгонс", "поставь музыку Imagine Dragons", {}),  # the sound flagged nothing
    ("поставь музыку имэджин драгонс", "поставь музыку Имаджин Драгонс", flagged("имэджин", "драгонс")),  # still Russian
    ("поставь музыку имэджин драгонс", "", flagged("имэджин", "драгонс")),  # no answer
    ("поставь музыку имэджин драгонс", "поставь музыку Imaginator Dragons", flagged("имэджин", "драгонс")),  # one syllable too many
    ("поставь музыку имэджин драгонс", "поставь музыку Imagine Dragons Live 2019", flagged("имэджин", "драгонс")),  # words added
])
def test_the_guard_keeps_what_was_heard(heard, answer, doubtful):
    assert apply(heard, answer, doubtful) == heard


def test_only_the_flagged_words_can_change():
    # "Imagine Dragons" sounds right, but the sound said these two words were Russian
    assert apply("поставь музыку имэджин драгонс", "поставь музыку Imagine Dragons", flagged("ничего")) == \
        "поставь музыку имэджин драгонс"



# ------------------------------------------------- backed by the sound's own Latin reading

def test_a_garbled_name_is_accepted_when_the_sounds_latin_reading_spells_nearly_the_same_letters():
    # "Lose Yourself" was heard as "лу ерсел": two sounds are missing, so the consonant skeleton is too far
    # off, but the Latin reading of the same sound is "lu yersel"
    heard = flagged("эминем", "лу", "ерсел", gap=0.5, latin={"эминем": "eminem", "лу": "lu", "ерсел": "yersel"})
    assert apply("найди эминем лу ерсел", "найди Eminem Lose Yourself", heard) == "найди Eminem Lose Yourself"


def test_an_unknown_name_the_model_could_only_copy_from_the_reading_is_taken():
    assert apply("поставь музыку эйстра", "поставь музыку Astra", flagged("эйстра", gap=1.27, latin={"эйстра": "astra"})) ==         "поставь музыку Astra"


def test_a_name_the_model_made_up_against_the_reading_is_not():
    heard = flagged("деф", "шарп", gap=0.6, latin={"деф": "def", "шарп": "sharp"})
    assert apply("поставь музыку деф шарп", "поставь музыку Def Jux", heard) == "поставь музыку деф шарп"


def test_an_answer_that_loses_a_flagged_word_is_not_accepted():
    heard = flagged("куин", "богемиан", "рапсоди", gap=0.7, latin={"куин": "queen", "богемиан": "bohemian", "рапсоди": "rapsody"})
    assert apply("включи куин богемиан рапсоди", "включи Bohemian Rhapsody", heard) == "включи куин богемиан рапсоди"
    assert apply("включи куин богемиан рапсоди", "включи Queen Bohemian Rhapsody", heard) == "включи Queen Bohemian Rhapsody"


def test_one_word_may_become_two():
    heard = flagged("блюбук", gap=0.7, latin={"блюбук": "blue book"})
    assert apply("такие как блюбук", "такие как Blue Book", heard) == "такие как Blue Book"


def test_a_russian_word_the_sound_was_sure_of_is_not_swallowed():
    heard = flagged("зе", "эвэй", gap=0.7, latin={"зе": "ze", "эвэй": "away"})  # "фар" is not flagged: it was clearly Russian
    assert apply("поставь музыку зе фар эвэй", "поставь музыку Ze Away", heard) == "поставь музыку зе фар эвэй"


# ----------------------------------------------------------------------- model


class Chat:
    def __init__(self, answer="поставь музыку Imagine Dragons"):
        self.answer, self.calls = answer, []

    def __call__(self, messages):
        self.calls.append(messages)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_the_model_sees_the_examples_and_then_the_phrase():
    chat = Chat()
    Latinizer(AiConfig(), chat).fix("поставь музыку имэджин драгонс", flagged("имэджин", "драгонс"))
    roles = [m["role"] for m in chat.calls[0]]
    assert roles[0] == "system" and roles[-1] == "user" and chat.calls[0][-1]["content"] == "поставь музыку имэджин драгонс"


def test_the_sounds_reading_is_shown_only_when_the_first_question_changed_nothing():
    chat = Chat("поставь музыку имэджин драгонс")  # the model has no idea: it gives the phrase back
    heard = flagged("имэджин", "драгонс", latin={"имэджин": "imagin", "драгонс": "dragons"})
    Latinizer(AiConfig(), chat).fix("поставь музыку имэджин драгонс", heard)
    assert len(chat.calls) == 2
    assert chat.calls[0][-1]["content"] == "поставь музыку имэджин драгонс"
    assert chat.calls[1][-1]["content"] == "поставь музыку имэджин драгонс\nслух: имэджин=imagin; драгонс=dragons"


def test_a_first_answer_the_guard_takes_is_the_only_question():
    chat = Chat()
    Latinizer(AiConfig(), chat).fix("поставь музыку имэджин драгонс", flagged("имэджин", "драгонс", latin={"имэджин": "imagin"}))
    assert len(chat.calls) == 1


def test_without_a_reading_there_is_no_second_question():
    chat = Chat("поставь музыку имэджин драгонс")
    Latinizer(AiConfig(), chat).fix("поставь музыку имэджин драгонс", flagged("имэджин", "драгонс"))
    assert len(chat.calls) == 1


def test_flagged_words_that_are_not_in_the_phrase_do_not_start_a_question():
    chat = Chat()
    assert Latinizer(AiConfig(), chat).fix("поставь музыку имэджин драгонс", flagged("нори", "открой")) ==         "поставь музыку имэджин драгонс" and chat.calls == []


def test_a_phrase_is_asked_once():
    chat = Chat()
    latinizer = Latinizer(AiConfig(), chat)
    for _ in range(3):
        assert latinizer.fix("поставь музыку имэджин драгонс", flagged("имэджин", "драгонс")) == "поставь музыку Imagine Dragons"
    assert len(chat.calls) == 1


@pytest.mark.parametrize("text,doubtful", [("поставь музыку имэджин драгонс", {}), ("play some music", flagged("music")),
                                           ("", flagged("a"))])
def test_nothing_to_do_means_no_question(text, doubtful):
    chat = Chat()
    assert Latinizer(AiConfig(), chat).fix(text, doubtful) == text and chat.calls == []


@pytest.mark.parametrize("answer", [TimeoutError("slow"), ConnectionRefusedError("no ollama"), ValueError("bad json")])
def test_no_model_means_the_words_stay_as_heard(answer):
    assert Latinizer(AiConfig(), Chat(answer)).fix("поставь музыку имэджин драгонс", flagged("имэджин")) == \
        "поставь музыку имэджин драгонс"


def test_only_the_first_line_of_an_answer_counts():
    chat = Chat("поставь музыку Imagine Dragons\nЭто английское название группы.")
    assert Latinizer(AiConfig(), chat).fix("поставь музыку имэджин драгонс", flagged("имэджин", "драгонс")) == \
        "поставь музыку Imagine Dragons"


# ------------------------------------------------------------------ the sound

VOCAB = {0: " ", 1: "d", 2: "r", 3: "a", 4: "g", 5: "o", 6: "n", 7: "s", 8: "д", 9: "р", 10: "а", 11: "г", 12: "н", 13: "с",
         14: "п", 15: "<blk>"}
BLANK = 15
LAT = {c: i for i, c in VOCAB.items() if c.isascii() and c.isalpha()}
CYR = {c: i for i, c in VOCAB.items() if not c.isascii() and c != "<blk>"}


def word_frames(word, margin):
    """The model reads `word` in Cyrillic, `margin` more sure of it than of the Latin twin."""
    twins = {"д": "d", "р": "r", "а": "a", "г": "g", "н": "n", "с": "s"}
    rows = []
    for ch in word:
        row = np.full(len(VOCAB), -12.0, np.float32)
        row[CYR[ch]] = -0.5
        row[LAT[twins[ch]]] = -0.5 - margin
        rows.append(row)
    return rows


def space():
    row = np.full(len(VOCAB), -12.0, np.float32)
    row[0] = -0.1
    return row


def test_a_word_the_model_barely_prefers_in_russian_letters_is_flagged_with_its_gap_and_its_latin_reading():
    lp = np.array(word_frames("драгнс", 0.2) + [space()] + word_frames("снагдран", 6.0))
    found = WordDoubt(VOCAB, BLANK).doubtful(lp)
    assert found["драгнс"].gap < 0.6 and found["снагдран"].gap > GAP_DOUBTFUL  # both reported, the caller picks by gap
    assert found["драгнс"].latin == "dragns"  # the same sound, read with Latin letters only


def test_a_word_in_latin_letters_is_not_flagged():
    row = np.full(len(VOCAB), -12.0, np.float32)
    row[LAT["d"]] = -0.1
    assert WordDoubt(VOCAB, BLANK).doubtful(np.array([row, row, row])) == {}


def test_the_threshold_separates_the_two_kinds_of_words():
    lp = np.array(word_frames("драгнс", GAP_DOUBTFUL + 0.5))
    assert WordDoubt(VOCAB, BLANK).doubtful(lp)["драгнс"].gap > GAP_DOUBTFUL


def test_no_audio_no_words():
    assert WordDoubt(VOCAB, BLANK).doubtful(np.zeros((0, len(VOCAB)), np.float32)) == {}


# --------------------------------------------------------------- the assistant


class FakeLatinizer:
    def __init__(self, fixed):
        self.fixed, self.calls = fixed, []

    def fix(self, text, doubtful, everything=False):
        self.calls.append((text, dict(doubtful)))
        return self.fixed


def make(latinizer, music="yandex", diagnostic=False):
    ran = []
    registry = Registry()
    registry.register(Tool("music.play", "music", lambda query: (ran.append(query), Result.done("Включаю."))[1],
                           {"query": Param(str)}))
    settings = Settings()
    settings.stt.diagnostic = diagnostic
    ui = FakeUi()
    assistant = Assistant(settings, Engine(Resolver(), music=music), registry, FakeSpeaker(), FakeListener(), ui, ai=FakeAI(),
                          clock=Clock(), threaded=False, latinizer=latinizer)
    assistant.start()
    return assistant, ran, ui


HEARD = flagged("имэджин", "драгонс", gap=0.5, latin={"имэджин": "imagin", "драгонс": "dragons"})


def test_a_song_said_with_english_words_is_searched_in_latin():
    latinizer = FakeLatinizer("поставь музыку Imagine Dragons")
    assistant, ran, ui = make(latinizer)
    assistant.on_final("нори поставь музыку имэджин драгонс", "", HEARD)
    assert ran == ["Imagine Dragons"]
    assert latinizer.calls == [("поставь музыку имэджин драгонс", HEARD)]  # the same words and readings
    assert ("heard", "поставь музыку Imagine Dragons") in ui.bubbles


def test_without_flagged_words_the_model_is_not_asked():
    latinizer = FakeLatinizer("поставь музыку Imagine Dragons")
    assistant, ran, _ui = make(latinizer)
    assistant.on_final("нори поставь музыку имэджин драгонс", "", {})
    assistant.clock.now += 5  # a second, separate request: the same words twice within 2 s would be one command
    assistant.on_final("нори поставь музыку имэджин драгонс")
    assert ran == ["имэджин драгонс", "имэджин драгонс"] and latinizer.calls == []


def test_a_command_that_is_not_a_search_is_never_slowed_down():
    latinizer = FakeLatinizer("открой Telegram")
    assistant, _ran, _ui = make(latinizer)
    assistant.on_final("нори открой телеграм", "", flagged("телеграм"))
    assert latinizer.calls == []


def test_an_answer_that_changes_the_command_is_ignored():
    assistant, ran, _ui = make(FakeLatinizer("открой Telegram"))
    assistant.on_final("нори поставь музыку имэджин драгонс", "", HEARD)
    assert ran == ["имэджин драгонс"]


def test_without_a_latinizer_nothing_changes():
    assistant, ran, _ui = make(None)
    assistant.on_final("нори поставь музыку имэджин драгонс", "", HEARD)
    assert ran == ["имэджин драгонс"]


def test_the_hearing_check_shows_the_latin_text_and_runs_nothing():
    assistant, ran, ui = make(FakeLatinizer("поставь музыку Imagine Dragons"), diagnostic=True)
    assistant.on_final("нори поставь музыку имэджин драгонс", "", HEARD)
    shown = [text for kind, text in ui.bubbles if kind == "diag"]
    assert ran == [] and shown and "Латиницей: «поставь музыку Imagine Dragons»" in shown[-1]


def test_a_music_search_that_finds_nothing_is_retried_with_every_word_respelled():
    class Retry(FakeLatinizer):
        def fix(self, text, doubtful, everything=False):
            self.calls.append((text, everything))
            return "поставь музыку Astra" if everything else text

    ran = []
    registry = Registry()
    registry.register(Tool("music.play", "music", lambda query: (ran.append(query), Result.done("ok") if query == "Astra" else Result.fail("Ничего не нашла."))[1],
                           {"query": Param(str)}))
    ui = FakeUi()
    assistant = Assistant(Settings(), Engine(Resolver(), music="yandex"), registry, FakeSpeaker(), FakeListener(), ui, ai=FakeAI(),
                          clock=Clock(), threaded=False, latinizer=Retry(None))
    assistant.start()
    assistant.on_final("нори поставь музыку эйстра", "", flagged("эйстра", gap=2.5, latin={"эйстра": "astra"}))
    assert ran == ["эйстра", "Astra"] and ("heard", "поставь музыку Astra") in ui.bubbles
