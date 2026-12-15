"""A click must not turn what was said BEFORE it into the command, and "sleep" must cancel the task that is being given or
run: the one being dictated, the ones waiting, the one that is running.

MOCKED: speaker, microphone, local model. The listener's own epoch logic is checked on the real class with stubs.
"""

import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.ai import Proposal  # noqa: E402
from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.speech.stt import Listener  # noqa: E402
from dronedesk.tools.base import Param, Registry, Result, Tool  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402


class Mic(FakeListener):
    def __init__(self):
        super().__init__()
        self.discards = 0

    def discard_heard(self):
        self.discards += 1


def build(threaded=False, ai=None):
    ran = []
    registry = Registry()
    registry.register(Tool("apps.open", "open", lambda value, label: (ran.append(("open", value)), Result.done(f"Открываю {label}."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.open", "site", lambda value, label: (ran.append(("web", value)), Result.done("Открываю."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.search", "search", lambda query: (ran.append(("search", query)), Result.done("Ищу."))[1], {"query": Param(str)}))
    clock = Clock()
    speaker, mic, ui = FakeSpeaker(), Mic(), FakeUi()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, mic, ui, ai=ai or FakeAI(), clock=clock,
                          threaded=threaded)
    assistant.start()
    return assistant, ran, speaker, mic, ui, clock


# ------------------------------------------------------------------ the click

def test_a_click_throws_away_what_was_heard_before_it():
    assistant, _ran, _speaker, mic, _ui, _clock = build()
    assistant.activate()
    assert mic.discards == 1


def test_the_hotkey_is_the_same_as_the_click_and_so_is_a_second_one():
    assistant, _ran, _speaker, mic, *_rest = build()
    assistant.activate()  # listening for a command
    assistant.activate()  # back to waiting for the name: nothing to discard, nothing to open
    assistant.activate()
    assert mic.discards == 2


def test_a_command_half_held_before_the_click_is_not_finished_by_what_comes_after():
    assistant, ran, *_rest = build()
    assistant.on_final("нори поставь музыку")  # a command that may not be over: held for its rest
    assert assistant._held is not None
    assistant.activate()
    assert assistant._held is None


def test_a_listener_without_the_new_method_still_works():
    assistant, *_rest = build()
    assistant.listener = FakeListener()
    assistant.activate()  # an older fake: no discard_heard, no error
    assert assistant.state is State.LISTENING


# ---------------------------------------------------- the real listener's side

def listener_with_stubs(texts):
    heard = []
    listener = Listener.__new__(Listener)
    listener._latest, listener._epoch = 1, 0
    listener.config = Settings().stt
    listener._read = lambda pcm: (texts.pop(0), {})
    listener._second_reading = lambda pcm, text, doubtful: ""
    listener.on_final = lambda text, second="", doubtful=None: heard.append(text)
    listener._reset = threading.Event()
    return listener, heard


PCM = b"\x01\x00" * 8000


def test_a_phrase_read_after_the_click_is_dropped_if_it_was_heard_before_it():
    listener, heard = listener_with_stubs(["открой ютуб"])
    epoch = listener._epoch
    listener.discard_heard()  # the click
    listener._finished(PCM, 1, epoch)
    assert heard == [] and listener._reset.is_set()


def test_a_phrase_that_is_being_read_when_the_click_comes_is_dropped_too():
    listener, heard = listener_with_stubs(["открой ютуб"])
    epoch = listener._epoch
    original = listener._read

    def slow(pcm):  # the click arrives while the recogniser is working (seconds on a processor)
        listener.discard_heard()
        return original(pcm)

    listener._read = slow
    listener._finished(PCM, 1, epoch)
    assert heard == []


def test_a_phrase_said_after_the_click_is_kept():
    listener, heard = listener_with_stubs(["открой ютуб"])
    listener.discard_heard()
    listener._finished(PCM, 1, listener._epoch)
    assert heard == ["открой ютуб"]


def test_the_ordinary_path_without_an_epoch_is_unchanged():
    listener, heard = listener_with_stubs(["привет"])
    listener._finished(PCM, 1)
    assert heard == ["привет"]


# ---------------------------------------------------------------------- sleep

def test_sleep_throws_away_the_task_being_dictated_and_closes_the_microphone():
    assistant, ran, _speaker, mic, *_rest = build()
    assistant.on_final("нори поставь музыку")  # half a command
    assistant.sleep()
    assert mic.discards == 1 and not mic.open and assistant._held is None
    assert assistant.state is State.SLEEPING


def test_sleep_forgets_a_question_waiting_for_its_answer():
    assistant, *_rest = build()
    assistant.on_final("нори напиши в телеграм маме привет")
    assistant.on_final("нори напомни через пять минут")
    assistant.sleep()
    assert assistant._pending_ask is None and assistant._pending_confirm is None


def test_sleep_empties_the_queue_of_commands_waiting_to_run():
    assistant, ran, *_rest = build(threaded=False)
    assistant._jobs.put(("открой телеграм", {}, assistant._job_epoch))
    assistant._jobs.put(("открой ютуб", {}, assistant._job_epoch))
    assistant.sleep()
    assert assistant._jobs.empty() and ran == []


def test_a_command_taken_from_the_queue_just_before_sleep_does_not_run():
    """The worker had already taken it when sleep came (so draining the queue cannot reach it): the epoch stops it."""
    assistant, ran, speaker, *_rest = build()
    assistant._running_epoch = assistant._job_epoch
    assistant.sleep()
    assistant._run(__import__("dronedesk.commands.engine", fromlist=["Call"]).Call("web.open", {"value": "u", "label": "Ютуб"}))
    assert ran == [] and assistant.state is State.SLEEPING


def test_a_command_given_after_the_sleep_runs_as_usual():
    assistant, ran, *_rest = build()
    assistant.sleep()
    assistant.submit("открой ютуб")  # typed in the tray window while she sleeps
    assert ran == [("web", "https://www.youtube.com")]


def test_the_result_of_a_cancelled_command_is_not_said():
    assistant, ran, speaker, _mic, ui, _clock = build()

    def slow_tool(query):
        assistant.sleep()  # the user presses sleep while the command is running
        ran.append(query)
        return Result.done("Нашла.")

    assistant.registry.register(Tool("web.find", "x", slow_tool, {"query": Param(str)}))
    assistant._cancel_ai = threading.Event()
    assistant._running_epoch = assistant._job_epoch
    from dronedesk.commands.engine import Call

    assistant._run(Call("web.find", {"query": "x"}))
    assert ran == ["x"]  # a tool already started cannot be taken back
    assert speaker.said == [] and assistant.state is State.SLEEPING
    assert not any(kind in ("success", "error") for kind, _text in ui.bubbles)


def test_a_compound_command_stops_between_its_parts():
    assistant, ran, speaker, *_rest = build()

    def first(value, label):
        ran.append("first")
        assistant.sleep()
        return Result.done("Раз.")

    assistant.registry._tools.pop("apps.open")
    assistant.registry.register(Tool("apps.open", "x", first, {"value": Param(str), "label": Param(str)}))
    assistant._handle("открой телеграм и открой ютуб")
    assert ran == ["first"] and speaker.said == []


def test_the_model_answering_after_the_sleep_is_not_run_or_spoken():
    class SleepyAI(FakeAI):
        def ask(self, text, on_sentence, cancel):
            assistant.sleep()  # pressed while the model thinks
            return Proposal("web.search", {"query": "погода"})

    assistant, ran, speaker, *_rest = build(ai=SleepyAI())
    assistant.on_final("нори расскажи что-нибудь интересное про космос")
    assert ran == [] and speaker.said == [] and assistant.state is State.SLEEPING


def test_the_model_speaking_sentences_stops_at_the_sleep():
    class Talker(FakeAI):
        def ask(self, text, on_sentence, cancel):
            on_sentence("Первое.")
            assistant.sleep()
            if not cancel.is_set():
                on_sentence("Второе.")
            return "Первое. Второе."

    assistant, ran, speaker, *_rest = build(ai=Talker())
    assistant.on_final("нори расскажи что-нибудь интересное про космос")
    assert "Второе." not in speaker.said and assistant.state is State.SLEEPING


@pytest.mark.parametrize("sleeper", ["tray", "voice", "auto"])
def test_every_way_of_sleeping_cancels(sleeper):
    assistant, _ran, _speaker, mic, *_rest = build()
    assistant._jobs.put(("открой ютуб", {}, assistant._job_epoch))
    if sleeper == "tray":
        assistant.sleep()
    elif sleeper == "voice":
        assistant.on_final("нори спи")
    else:
        assistant.sleep(automatic=True)
    assert assistant._jobs.empty() and mic.discards >= 1 and assistant.state is State.SLEEPING
