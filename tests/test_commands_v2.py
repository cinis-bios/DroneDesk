"""Music app, Telegram chats, misheard verbs, and the speech/UI fixes of 2026-10-28.

MOCKED: resolver, speaker, microphone. The Yandex Music and Telegram tools themselves drive real
windows and are checked by hand (see the final report), not here.
"""

import pytest

from dronedesk.assistant import State
from dronedesk.commands.engine import Call, Engine
from dronedesk.tools.telegram import _stem

from test_assistant import world  # noqa: F401  (fixture)
from test_commands import FakeResolver


@pytest.fixture
def yandex():
    return Engine(FakeResolver(), music="yandex")


@pytest.fixture
def youtube():
    return Engine(FakeResolver(), music="youtube")


def call(engine, phrase):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    return outcome


@pytest.mark.parametrize(
    "phrase,query",
    [("включи believer в яндекс музыке", "believer"), ("включи в яндекс музыке кино группа крови", "кино группа крови"),
     ("поставь на яндекс музыке imagine dragons", "imagine dragons"), ("найди в яндекс музыке рамштайн", "рамштайн"),
     ("включи песню believer в яндекс музыке", "believer")],
)
def test_explicit_yandex_music(youtube, phrase, query):
    outcome = call(youtube, phrase)  # said explicitly: the app, whatever the default
    assert outcome.tool == "music.play" and outcome.params == {"query": query}


@pytest.mark.parametrize(
    "phrase,query",
    [("поставь музыку имэджин драгонс", "имэджин драгонс"), ("поставь мне песню believer", "believer"),
     ("сыграй трек thunder", "thunder"), ("запусти песню группа крови", "группа крови"), ("давай музыку линкин парк", "линкин парк")],
)
def test_any_verb_plays_a_named_song(yandex, youtube, phrase, query):
    assert call(yandex, phrase).tool == "music.play" and call(yandex, phrase).params == {"query": query}
    assert call(youtube, phrase).tool == "web.youtube" and call(youtube, phrase).params == {"query": query, "play": True}


@pytest.mark.parametrize(
    "phrase,tool",
    [("поставь музыку", "media.play"), ("запусти музыку снова", "media.play"), ("поставь музыку погромче", "volume.change"),
     ("поставь музыку потише", "volume.change"), ("поставь музыку на паузу", "media.pause")],
)
def test_resuming_and_adjusting_the_music_is_not_a_song_title(yandex, phrase, tool):
    assert call(yandex, phrase).tool == tool


def test_my_wave(yandex):
    assert call(yandex, "включи мою волну").tool == "music.wave"
    assert call(yandex, "запусти мою волну в яндекс музыке").tool == "music.wave"


def test_default_music_service_decides_where_a_song_goes(yandex, youtube):
    assert call(yandex, "включи imagine dragons").tool == "music.play"
    assert call(youtube, "включи imagine dragons").tool == "web.youtube"


def test_a_video_always_goes_to_youtube(yandex):
    outcome = call(yandex, "включи видео про котов")
    assert outcome.tool == "web.youtube" and outcome.params == {"query": "про котов", "play": True}
    assert call(yandex, "найди на ютубе обзор айфона").params == {"query": "обзор айфона"}


@pytest.mark.parametrize(
    "phrase,chat",
    [("открой чат с мамой", "мамой"), ("открой в телеграме чат саша", "саша"), ("зайди в телеграм к диме", "диме"),
     ("покажи переписку с петей в телеграме", "петей")],
)
def test_open_telegram_chat(yandex, phrase, chat):
    outcome = call(yandex, phrase)
    assert outcome.tool == "telegram.open_chat" and outcome.params == {"chat": chat}


def test_sending_still_needs_its_own_rule(yandex):
    assert call(yandex, "напиши в телеграм маме привет").tool == "telegram.send"


@pytest.mark.parametrize("word,stem", [("мамой", "мам"), ("диме", "дим"), ("саша", "саш"), ("петей", "пет"), ("олег", "олег")])
def test_chat_names_are_reduced_to_what_telegram_matches(word, stem):
    assert _stem(word) == stem


@pytest.mark.parametrize("phrase,tool", [("рот ютуб", "web.open"), ("делать скриншот", "system.screenshot"),
                                         ("делает скриншот", "system.screenshot")])
def test_misheard_verbs(yandex, phrase, tool):
    assert call(yandex, phrase).tool == tool


# ------------------------------------------------------------- speech and the bubble


def test_the_wake_name_is_not_shown_as_the_request(world):  # noqa: F811
    assistant, _r, _s, _l, ui, _ai, _c = world
    assistant.on_partial("эй нори")
    assert assistant.state is State.LISTENING
    assert ("partial", "эй нори") not in ui.bubbles
    assert ui.bubbles[-1] == ("status", "Слушаю...")
    assistant.on_partial("эй нори открой")
    assert ui.bubbles[-1] == ("partial", "открой")
    assert ui.bubbles.count(("status", "Слушаю...")) == 1


def test_a_long_answer_is_not_cut_at_30_seconds(world):  # noqa: F811
    assistant, _r, speaker, _l, _ui, _ai, clock = world
    assistant.on_final("нори открой телеграм")
    assert assistant.state is State.SPEAKING
    speaker.busy = True
    clock.now += 45
    assistant.tick()
    assert assistant.state is State.SPEAKING  # still talking: stays SPEAKING
    speaker.busy = False
    clock.now += 1
    assistant.tick()
    assert assistant.state is not State.SPEAKING
