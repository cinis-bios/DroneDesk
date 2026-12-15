"""A wrong request is taken back with a click (or sleep), and the next one runs at once: it does not wait for the old one.

The worker thread is real here; the tools and the local model are fakes that do not come back until they are told to."""

import http.server
import threading
import time

import pytest

from dronedesk.ai import LocalAI
from dronedesk.assistant import State
from dronedesk.config import AiConfig
from dronedesk.tools.base import Param, Result, Tool

from test_assistant import FakeAI
from test_click_and_sleep_cancel import build


def until(done, seconds=5.0):
    end = time.time() + seconds
    while not done() and time.time() < end:
        time.sleep(0.005)
    assert done()


@pytest.fixture
def slow():
    """A drone whose "open telegram" hangs until `free` is set."""
    started, free = threading.Event(), threading.Event()
    assistant, ran, speaker, mic, ui, clock = build(threaded=True)

    def hang(value, label):
        started.set()
        free.wait(10)
        return Result.done("Открываю Telegram.")

    assistant.registry._tools.pop("apps.open")
    assistant.registry.register(Tool("apps.open", "x", hang, {"value": Param(str), "label": Param(str)}))
    yield assistant, ran, speaker, mic, ui, clock, started, free
    free.set()
    assistant.shutdown()


def test_a_click_takes_the_running_command_back_and_the_next_one_does_not_wait(slow):
    assistant, ran, speaker, mic, ui, _clock, started, free = slow
    assistant.submit("открой телеграм")
    assert started.wait(5)
    assistant.submit("открой ютуб")  # waiting behind it: cancelled too
    assistant.activate()
    assert assistant.state is State.LISTENING and mic.open and not assistant.is_deaf()
    assert ui.bubbles[-1] == ("status", "Отменила. Слушаю...")
    assert ran == []
    assistant.submit("открой ютуб")  # the right one, while the old tool still hangs
    until(lambda: ran == [("web", "https://www.youtube.com")])
    until(lambda: assistant.state is State.SPEAKING)
    said, shown, old = list(speaker.said), list(ui.bubbles), [t for t in threading.enumerate() if t.name == "dronedesk-worker"]
    free.set()
    for thread in old:
        if thread is not assistant._worker:
            thread.join(5)
    assert speaker.said == said and ui.bubbles == shown and assistant.state is State.SPEAKING  # the old result is nobody's


def test_the_same_words_again_right_after_the_click_are_a_new_request(slow):
    assistant, ran, *_rest, free = slow
    assistant._set(State.EXECUTING)
    assistant.submit("открой ютуб")
    until(lambda: len(ran) == 1)
    assistant._set(State.EXECUTING)
    assistant.activate()
    assistant.submit("открой ютуб")
    until(lambda: len(ran) == 2)


def test_sleep_takes_it_back_too_and_after_waking_the_next_one_runs(slow):
    assistant, ran, _speaker, _mic, _ui, _clock, started, _free = slow
    assistant.submit("открой телеграм")
    assert started.wait(5)
    assistant.sleep()
    assert assistant.state is State.SLEEPING
    assistant.wake_up()
    assistant.submit("открой ютуб")
    until(lambda: ran == [("web", "https://www.youtube.com")])


def test_what_the_watchdog_gave_up_on_does_not_hold_the_next_one(slow):
    assistant, ran, _speaker, _mic, _ui, clock, started, _free = slow
    assistant.submit("открой телеграм")
    assert started.wait(5)
    until(lambda: assistant.state is State.EXECUTING)
    clock.now += 61
    assistant.tick()
    clock.now += 5
    assistant.submit("открой ютуб")
    until(lambda: ran == [("web", "https://www.youtube.com")])


def test_a_tool_that_listens_is_told_to_stop(slow):
    assistant, _ran, *_rest = slow
    seen = []
    assistant.registry.register(Tool("web.search2", "x", lambda query, cancel: (seen.append(cancel), cancel.wait(5), Result.done("x"))[2], {"query": Param(str)}))
    from dronedesk.commands.engine import Call

    thread = threading.Thread(target=lambda: assistant._run(Call("web.search2", {"query": "x"})))
    thread.start()
    until(lambda: seen)
    assistant.activate()
    thread.join(2)
    assert not thread.is_alive()


def test_a_late_answer_of_the_model_neither_speaks_nor_keeps_her_deaf():
    started, free = threading.Event(), threading.Event()

    class Slow(FakeAI):
        def ask(self, text, on_sentence, cancel):
            started.set()
            free.wait(10)
            on_sentence("Поздно.")
            return "Поздно."

    assistant, ran, speaker, *_rest = build(threaded=True, ai=Slow())
    assistant.submit("расскажи что-нибудь интересное про космос")
    assert started.wait(5) and assistant.is_deaf()
    old = assistant._worker
    assistant.activate()
    assert not assistant.is_deaf() and assistant.state is State.LISTENING
    free.set()
    old.join(5)
    assert "Поздно." not in speaker.said and assistant.state is State.LISTENING
    assistant.shutdown()


def test_a_click_when_nothing_runs_is_the_switch_it_was():
    assistant, _ran, _speaker, _mic, ui, _clock = build(threaded=True)
    assistant.activate()
    assert assistant.state is State.LISTENING and not any("Отменила" in text for _k, text in ui.bubbles)
    assistant.activate()
    assert assistant.state is State.WAITING
    assistant.shutdown()


def test_the_question_to_the_model_is_broken_off_before_its_first_word():
    """Ollama says nothing until it has read the whole question: the connection itself must be closed, and at once."""
    asked, gone = threading.Event(), threading.Event()

    class Silent(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            asked.set()
            if self.connection.recv(1) == b"":  # the other side hung up
                gone.set()

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Silent)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config = AiConfig()
    config.url = f"http://127.0.0.1:{server.server_port}"
    model, cancel, box = LocalAI(config), threading.Event(), []
    model.status = "ready"
    thread = threading.Thread(target=lambda: box.append(model.ask("привет", box.append, cancel)))
    thread.start()
    assert asked.wait(5)
    began = time.time()
    cancel.set()
    thread.join(3)
    assert box == [None] and time.time() - began < 1.5 and gone.wait(2)
    assert model.status == "ready"  # cancelled is not "unavailable"
    server.shutdown()
