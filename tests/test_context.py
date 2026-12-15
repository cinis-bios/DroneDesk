"""A phrase that leans on the last command (dronedesk/commands/context.py and Engine._follow_up).

    «открой ютуб» -> «теперь найди Imagine Dragons» -> «включи первый»
"""

import pytest

from dronedesk.assistant import Assistant
from dronedesk.commands.context import TTL_S, ActionContext, place_of
from dronedesk.commands.engine import Call, Engine, NoMatch, Target
from dronedesk.commands.names import candidates
from dronedesk.config import Settings
from dronedesk.tools.base import Param, Registry, Result, Tool


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Resolver:
    table = {"ютуб": Target("url", "https://www.youtube.com", "YouTube"), "телеграм": Target("app", "tg", "Telegram")}

    def resolve(self, name):
        for c in candidates(name):
            if c in self.table:
                return self.table[c]
        return None

    def has_alias(self, name):
        return False


@pytest.fixture
def engine():
    clock = Clock()
    e = Engine(Resolver(), clock=clock)
    e.clock_ = clock
    return e


def on_youtube(engine):
    engine.context.note("web.open", {"value": "https://www.youtube.com", "label": "YouTube"}, True)


# ------------------------------------------------------------------ the context itself

def test_where_a_command_took_the_user():
    assert place_of("web.youtube", {"query": "x"}) == "youtube"
    assert place_of("web.open", {"value": "https://www.youtube.com", "label": "YouTube"}) == "youtube"
    assert place_of("web.open", {"value": "https://example.com", "label": "Example"}) == ""
    assert place_of("music.play", {"query": "x"}) == "music"
    assert place_of("volume.set", {"level": 30}) == ""


def test_it_keeps_the_last_place_for_a_few_minutes_and_no_values_in_the_history():
    clock = Clock()
    context = ActionContext(clock)
    assert context.recent() is None
    context.note("web.youtube", {"query": "imagine dragons"}, True)
    context.note("volume.set", {"level": 30}, True)  # the volume takes the user nowhere: still on YouTube
    context.note("web.search", {"query": "x"}, False)  # a command that failed changes nothing
    assert context.recent().place == "youtube" and context.recent().params == {"query": "imagine dragons"}
    assert [(tool, ok) for _at, tool, ok in context.history] == [("web.youtube", True), ("volume.set", True), ("web.search", False)]
    clock.now += TTL_S + 1
    assert context.recent() is None
    context.note("apps.open", {"value": "tg", "label": "Telegram"}, True)  # another program: no longer on YouTube
    assert context.recent().place == ""
    context.clear()
    assert context.recent() is None and not context.history


# ------------------------------------------------------------------ the rules

def test_now_find_means_the_place_she_just_opened(engine):
    on_youtube(engine)
    assert engine.match("теперь найди имэджин драгонс") == Call("web.youtube", {"query": "имэджин драгонс"}, "web.youtube")
    assert engine.match("а теперь включи believer") == Call("web.youtube", {"query": "believer", "play": True}, "web.youtube.play")
    assert engine.match("найди там котиков") == Call("web.youtube", {"query": "котиков"}, "web.youtube")
    assert engine.match("найди котиков там") == Call("web.youtube", {"query": "котиков"}, "web.youtube")


def test_play_the_first_one_plays_the_first_result_of_that_search(engine):
    on_youtube(engine)
    engine.context.note("web.youtube", {"query": "imagine dragons"}, True)
    for phrase in ("включи первый", "включи первый результат", "теперь открой первое видео", "поставь самый первый ролик"):
        assert engine.match(phrase) == Call("web.youtube", {"query": "imagine dragons", "play": True}, "web.youtube.play"), phrase


def test_without_a_word_that_says_so_nothing_changes(engine):
    on_youtube(engine)
    assert engine.match("найди рецепт плова") == Call("web.search", {"query": "рецепт плова"}, "web.search")
    assert engine.match("открой телеграм").tool == "apps.open"


def test_a_command_of_its_own_wins_over_the_context(engine):
    on_youtube(engine)
    assert engine.match("теперь сделай скриншот").tool == "system.screenshot"  # not a follow-up at all
    assert engine.match("теперь включи музыку") == engine.match("включи музыку")
    assert engine.match("теперь найди в гугле рецепт плова").tool == "web.search"  # she was told where
    assert engine.match("теперь найди рецепт в интернете").tool == "web.search"


def test_old_context_is_not_used_and_the_phrase_still_works(engine):
    assert engine.match("теперь найди рецепт плова") == Call("web.search", {"query": "рецепт плова"}, "web.search")
    on_youtube(engine)
    engine.clock_.now += TTL_S + 1
    assert engine.match("теперь найди рецепт плова") == Call("web.search", {"query": "рецепт плова"}, "web.search")
    assert isinstance(engine.match("теперь расскажи анекдот"), NoMatch)  # not a command: the model answers, as before


def test_in_the_music_app_now_play_means_there(engine):
    engine.context.note("music.play", {"query": "thunder"}, True)
    assert engine.match("теперь включи believer") == Call("music.play", {"query": "believer"}, "music.play")


@pytest.mark.parametrize("phrase,params", [
    ("now search for Imagine Dragons", {"query": "imagine dragons"}),
    ("then find Imagine Dragons", {"query": "imagine dragons"}),
    ("find Imagine Dragons there", {"query": "imagine dragons"}),
    ("search there Imagine Dragons", {"query": "imagine dragons"}),
    ("now play Believer", {"query": "believer", "play": True}),
    ("play the first result", {"query": "imagine dragons", "play": True}),
    ("now open the first video", {"query": "imagine dragons", "play": True}),
    ("play the first one", {"query": "imagine dragons", "play": True}),
])
def test_english_follow_ups_use_the_same_local_context(engine, phrase, params):
    from dronedesk import i18n

    i18n.set_language("en")
    engine.context.note("web.youtube", {"query": "imagine dragons"}, True)
    result = engine.match(phrase)
    assert isinstance(result, Call)
    assert (result.tool, result.params) == ("web.youtube", params)


def test_english_context_does_not_capture_independent_commands(engine):
    from dronedesk import i18n

    i18n.set_language("en")
    on_youtube(engine)
    assert engine.match("search for recipes").tool == "web.search"
    assert engine.match("now play my music").tool == "player.album"
    assert engine.match("now search google for recipes").tool == "web.search"
    engine.clock_.now += TTL_S + 1
    assert engine.match("now search for recipes").tool == "web.search"
    engine.context.clear()
    from dronedesk.commands.engine import Reply

    assert isinstance(engine.match("play the first result"), Reply)


# ------------------------------------------------------------------ the whole way through the assistant

class Ui:
    def __init__(self):
        self.bubbles = []

    def state_changed(self, state):
        pass

    def bubble(self, text, kind):
        self.bubbles.append((kind, text))


class Speaker:
    speaking = False
    current_text = ""

    def say(self, text, append=False):
        pass

    def stop(self):
        pass


def test_open_youtube_then_find_then_play_the_first():
    ran = []
    registry = Registry()
    registry.register(Tool("web.open", "site", lambda value, label: (ran.append(("open", value)), Result.done("Открываю."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.youtube", "youtube",
                           lambda query, play=False: (ran.append(("youtube", query, play)), Result.done("Ищу на YouTube."))[1],
                           {"query": Param(str), "play": Param(bool, required=False)}))
    registry.register(Tool("web.search", "search", lambda query: (ran.append(("search", query)), Result.done("Ищу."))[1],
                           {"query": Param(str)}))
    clock = Clock()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, Speaker(), None, Ui(), clock=clock, threaded=False)
    for phrase in ("открой ютуб", "теперь найди imagine dragons", "включи первый"):
        clock.now += 5
        assistant.submit(phrase)
    assert ran == [("open", "https://www.youtube.com"), ("youtube", "imagine dragons", False), ("youtube", "imagine dragons", True)]
    clock.now += 5
    assistant.submit("найди рецепт плова")  # an ordinary search stays an ordinary search
    assert ran[-1] == ("search", "рецепт плова")
