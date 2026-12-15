"""The browser is opened only when asked, and never in a flood: the same page twice, or three in a row, are refused.

MOCKED: the browser. What happened in the real log: three phrases in a row that were no commands (a video talking into the
microphone) became three Google tabs through the local model.
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.ai import Proposal  # noqa: E402
from dronedesk.assistant import Assistant  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.tools import desktop  # noqa: E402
from dronedesk.tools.base import Param, Registry, Result, Tool  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402


@pytest.fixture
def browser(monkeypatch):
    opened = []
    monkeypatch.setattr(desktop, "_browse", opened.append)
    monkeypatch.setattr(desktop, "_opened", [])
    return opened


def test_the_same_page_is_not_opened_twice_in_a_row(browser):
    assert desktop.search("рецепт борща").ok
    again = desktop.search("рецепт борща")
    assert again.say == "Это уже открыто." and len(browser) == 1


def test_a_page_may_be_opened_again_later(browser, monkeypatch):
    t = [100.0]
    monkeypatch.setattr(desktop.time, "monotonic", lambda: t[0])
    desktop.open_url("https://www.youtube.com", "YouTube")
    t[0] += desktop.SAME_PAGE_S + 1
    desktop.open_url("https://www.youtube.com", "YouTube")
    assert len(browser) == 2


def test_a_flood_of_different_pages_is_stopped(browser, monkeypatch):
    t = [100.0]
    monkeypatch.setattr(desktop.time, "monotonic", lambda: t[0])
    results = [desktop.search(f"запрос {i}") for i in range(6)]
    assert [r.ok for r in results] == [True, True, True, False, False, False]
    assert "много вкладок" in results[3].say and len(browser) == 3
    t[0] += desktop.BURST[1] + 1  # a quiet while: allowed again
    assert desktop.search("ещё запрос").ok and len(browser) == 4


def test_youtube_search_and_play_share_the_limit(browser, monkeypatch):
    monkeypatch.setattr(desktop, "_first_youtube_video", lambda q: "abcdefghijk")
    assert desktop.youtube("кошки", play=True).ok
    assert desktop.youtube("кошки", play=True).say == "Это уже открыто."
    assert len(browser) == 1


def test_a_refusal_does_not_count_as_an_opening(browser):
    desktop.search("а")
    for _ in range(5):
        desktop.search("а")  # refused as "already open"
    desktop.search("б")
    desktop.search("в")
    assert len(browser) == 3  # one "а", "б", "в": the refused ones did not use up the limit


def build(answer):
    ran = []
    registry = Registry()
    for name in ("web.search", "web.youtube", "web.open"):
        registry.register(Tool(name, "x", lambda ran=ran, name=name, **kw: (ran.append(name), Result.done("Ок."))[1],
                               {"query": Param(str, required=False), "value": Param(str, required=False), "label": Param(str, required=False),
                                "play": Param(bool, required=False)}))

    class AI(FakeAI):
        def ask(self, text, on_sentence, cancel):
            return answer

    clock = Clock()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, FakeSpeaker(), FakeListener(), FakeUi(), ai=AI(), clock=clock,
                          threaded=False)
    assistant.start()
    return assistant, ran


@pytest.mark.parametrize("tool,params", [("web.search", {"query": "погода"}), ("web.youtube", {"query": "кошки", "play": True}),
                                         ("web.open", {"value": "https://youtube.com", "label": "YouTube"})])
@pytest.mark.parametrize("said", ["нори какая сегодня погода", "нори мне грустно", "нори вот это да как интересно", "нори что там происходит"])
def test_the_model_does_not_open_the_browser_for_chatter(tool, params, said):
    assistant, ran = build(Proposal(tool, params))
    assistant.on_final(said)
    assert ran == []
    assert "найди" in assistant.speaker.said[-1]  # and says how to ask


@pytest.mark.parametrize("said", ["нори расскажи про кошек в интернете", "нори что там в сети про космос",
                                  "нори а теперь покажи в браузере что-нибудь смешное", "нори а ты можешь погуглить это слово"])
def test_when_asked_for_the_web_the_model_may_open_it(said):
    assistant, ran = build(Proposal("web.search", {"query": "x"}))
    assistant.on_final(said)
    assert ran == ["web.search"]


def test_what_the_engine_understands_itself_is_not_the_models_business():
    assistant, ran = build(Proposal("web.youtube", {"query": "никогда"}))
    assistant.on_final("нори найди рецепт борща")  # the engine's own rule: a search, as before
    assert ran == ["web.search"]


def test_other_proposals_are_not_affected_by_the_gate():
    registry_ran = []
    assistant, _ran = build(Proposal("volume.set", {"level": 40}))
    assistant.registry.register(Tool("volume.set", "v", lambda level: (registry_ran.append(level), Result.done("Ок."))[1],
                                     {"level": Param(int, minimum=0, maximum=100)}))
    assistant.on_final("нори сделай так чтобы было слышно")
    assert registry_ran == [40]
