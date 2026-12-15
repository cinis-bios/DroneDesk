"""Phrases people really say while a video or a song is on: resume, pause, skip - never a web search for the word "видео"."""

import pytest

from dronedesk.commands.engine import Ask, Call, Engine, NoMatch, Reply

from test_commands import FakeResolver


@pytest.fixture
def engine():
    return Engine(FakeResolver())


def tool(engine, phrase):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    return outcome.tool


@pytest.mark.parametrize(
    "phrase",
    ["включи видео", "запусти видео", "включи музыку", "включи ролик", "продолжи", "продолжи видео",
     "воспроизведи видео", "играй", "плей", "нажми на плей", "жми плей", "сними с паузы", "Нори, пожалуйста, включи видео"],
)
def test_resume(engine, phrase):
    assert tool(engine, phrase) == "media.play"


@pytest.mark.parametrize(
    "phrase",
    ["пауза", "поставь на паузу", "поставь видео на паузу", "нажми на паузу", "жми паузу", "останови видео", "останови",
     "выключи музыку", "приостанови воспроизведение", "Нори, поставь пожалуйста видео на паузу"],
)
def test_pause(engine, phrase):
    assert tool(engine, phrase) == "media.pause"


@pytest.mark.parametrize(
    "phrase,expected",
    [("следующий ролик", "media.next"), ("включи следующее видео", "media.next"), ("скипни", "media.next"),
     ("следующий клип", "media.next"), ("предыдущий клип", "media.previous"), ("верни предыдущее видео", "media.previous")],
)
def test_skip(engine, phrase, expected):
    assert tool(engine, phrase) == expected


def test_a_song_name_is_searched_without_the_word_song(engine):
    outcome = engine.match("включи песню believer")
    assert isinstance(outcome, Call) and outcome.tool == "web.youtube"
    assert outcome.params == {"query": "believer", "play": True}


def test_unknown_name_after_vklyuchi_still_plays_it_on_youtube(engine):
    outcome = engine.match("включи imagine dragons")
    assert isinstance(outcome, Call) and outcome.params["query"] == "imagine dragons"


def test_zapusti_muzyku_resumes_when_there_is_no_shortcut_of_that_name():
    class Nothing:
        def resolve(self, name):
            return None

        def has_alias(self, name):
            return False

    outcome = Engine(Nothing()).match("запусти музыку")
    assert isinstance(outcome, Call) and outcome.tool == "media.play"


def test_the_users_music_shortcut_still_wins_for_zapusti(engine):
    outcome = engine.match("запусти музыку")  # FakeResolver has the alias «музыка»
    assert isinstance(outcome, Call) and outcome.tool == "web.open" and outcome.params["label"] == "YouTube Music"


def test_vyklyuchi_zvuk_is_still_mute_and_bare_vyklyuchi_is_nothing(engine):
    assert tool(engine, "выключи звук") == "volume.mute"
    assert isinstance(engine.match("выключи"), NoMatch)


def test_a_pause_phrase_never_asks_which_keys_to_press(engine):
    assert not isinstance(engine.match("нажми на паузу"), Ask)
    assert not isinstance(engine.match("запусти видео"), Reply)
