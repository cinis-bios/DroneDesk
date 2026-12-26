"""docs/V3_PLAN.md Part A: how the user talks (io.input) and how she answers (io.output), voice / text / both each, and
memory that follows the mode. MOCKED: speaker, recogniser and model workers are fakes; the app runs offscreen with a
temporary data folder (never the user's settings)."""

import datetime as dt
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from dronedesk import io_mode
from dronedesk.assistant import Assistant, State
from dronedesk.commands.engine import Engine
from dronedesk.config import IoConfig, Settings
from dronedesk.speech.stt import Listener
from dronedesk.speech.tts import Speaker
from dronedesk.tools.base import Registry

from test_assistant import Clock, FakeAI, FakeListener as AssistantListener, FakeSpeaker, FakeUi, Resolver

COMBOS = [(i, o) for i in io_mode.MODES for o in io_mode.MODES]


def settings_with(inp="both", out="voice", night=False):
    s = Settings()
    s.io = IoConfig(inp, out, night)
    return s


# ---------------------------------------------------------------- the settings

def test_defaults_keep_todays_behaviour():
    s = Settings()
    assert (s.io.input, s.io.output, s.io.night_text) == ("both", "voice", False)
    assert io_mode.hears(s) and io_mode.types(s) and io_mode.voice_wanted(s) and io_mode.speaks(s)


def test_the_io_section_is_saved_and_read_back(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    s = Settings()
    s.io = IoConfig("text", "both", True)
    s.save()
    back = Settings.load()
    assert (back.io.input, back.io.output, back.io.night_text) == ("text", "both", True)


def test_an_unknown_value_falls_back():
    s = settings_with("shout", "sing")
    assert io_mode.input_mode(s) == "both" and io_mode.output_mode(s) == "voice"


@pytest.mark.parametrize("inp,out", COMBOS)
def test_all_nine_combinations(inp, out):
    s = settings_with(inp, out)
    assert io_mode.hears(s) is (inp != "text")
    assert io_mode.types(s) is (inp != "voice")
    assert io_mode.voice_wanted(s) is (out != "text")
    assert io_mode.speaks(s) is (out != "text")
    assert io_mode.summary(s).count("·") == 1


def at(hour):
    return lambda: dt.datetime(2026, 12, 24, hour, 30).timestamp()


def test_night_text_only_at_night_and_only_with_night_quiet():
    s = settings_with("both", "voice", night=True)
    assert not io_mode.speaks(s, at(23)) and not io_mode.speaks(s, at(3))
    assert io_mode.speaks(s, at(12))
    assert io_mode.voice_wanted(s)  # night text never unloads the voice
    s.ui.night_quiet = False
    assert io_mode.speaks(s, at(23))


# ---------------------------------------------------------------- the assistant

def make(inp="both", out="voice", night=False, listener=True, hour=12):
    s = settings_with(inp, out, night)
    speaker, ui, clock = FakeSpeaker(), FakeUi(), Clock()
    a = Assistant(s, Engine(Resolver()), Registry(), speaker, AssistantListener() if listener else None, ui, ai=FakeAI(),
                  clock=clock, threaded=False)
    a.wall = at(hour)
    a.start()
    return a, speaker, ui


@pytest.mark.parametrize("inp,out", COMBOS)
def test_she_speaks_only_when_the_output_says_so_and_the_bubble_always_has_it(inp, out):
    a, speaker, ui = make(inp, out)
    a.submit("расскажи про чёрные дыры")
    assert bool(speaker.said) is (out != "text")
    assert any(kind == "reply" for kind, _t in ui.bubbles)


def test_text_output_says_nothing_even_for_a_timer():
    a, speaker, _ui = make(out="text")
    a._speak("Таймер!", force=True)
    assert speaker.said == []


def test_night_text_keeps_timers_aloud_but_not_answers():
    a, speaker, _ui = make(night=True, hour=23)
    a._speak("Ответ.")
    assert speaker.said == []
    a._speak("Таймер!", force=True)
    assert speaker.said == ["Таймер!"]
    assert not a._voiced()


def test_typing_only_waits_instead_of_sleeping():
    a, _speaker, _ui = make(inp="text", listener=False)
    assert a.state is State.WAITING
    a.submit("расскажи про чёрные дыры")  # typed: answered by the model (fake), no microphone anywhere
    assert a.state is not State.SLEEPING and a.listener is None


def test_with_voice_input_and_no_recogniser_she_still_sleeps_as_before():
    a, _speaker, _ui = make(inp="voice", listener=False)
    assert a.state is State.SLEEPING


# ---------------------------------------------------------------- the voice leaves memory

class Worker:
    def __init__(self):
        self.closed = 0
        self.alive = True

    def close(self):
        self.closed += 1
        self.alive = False


def bare_speaker():
    sp = Speaker.__new__(Speaker)
    sp._voice_lock = threading.Lock()
    sp._lock = threading.Lock()
    sp._buffer_lock = threading.Lock()
    sp._ready = threading.Event()
    sp._ready.set()
    sp._generation = 0
    sp._stream = None
    sp._voice, sp._rvc, sp._xtts, sp._cbx = object(), Worker(), Worker(), Worker()
    sp._cbx_loading = sp._warming = sp._resting = False
    sp._swaps = 0
    sp._active_dir = "uzi"
    return sp


def test_unload_closes_every_voice_model_and_stays_silent():
    sp = bare_speaker()
    rvc, xtts, cbx = sp._rvc, sp._xtts, sp._cbx
    assert sp.unload()
    assert (rvc.closed, xtts.closed, cbx.closed) == (1, 1, 1)
    assert sp._voice is None and sp._rvc is None and sp.off and not sp.ready
    assert not sp.unload()  # nothing left: a second call does nothing
    sp._rvc = Worker()
    sp._rvc.alive = False
    sp.warm_up()  # her name, while answers are text only: nothing comes back
    assert sp._rvc.closed == 0 and sp.off


def test_a_start_finishing_after_unload_goes_again():
    sp = bare_speaker()
    sp.unload()
    late = Worker()
    sp._rvc = late  # what a start under way brought up meanwhile
    sp._close_if_off()
    assert late.closed == 1 and sp._rvc is None


def test_use_voice_while_unloaded_only_remembers_the_drone():
    sp = bare_speaker()
    sp.config = SimpleNamespace(backend="rvc", rvc_model_dir="", rvc_pitch=0)
    sp._active_pitch, sp._xtts_voice, sp._swap_failed = 0, None, False
    sp.unload()
    sp.use_voice("models/rvc/n", 2)
    assert sp._active_dir == "models/rvc/n" and sp._swaps == 0 and sp._rvc is None


# ---------------------------------------------------------------- the recogniser leaves memory

def test_a_shut_down_listener_releases_its_models():
    li = Listener.__new__(Listener)
    li._stop = threading.Event()
    li._worker = ThreadPoolExecutor(max_workers=1)
    li._qwen, li._model, li._english, li._doubt = object(), object(), object(), object()
    li._release()
    assert li._qwen is not None  # not shut down: kept
    li._stop.set()
    li._release()
    assert (li._qwen, li._model, li._english, li._doubt) == (None, None, None, None)


# ---------------------------------------------------------------- the application switches live

from test_app_wiring import FakeListener as AppListener, dronedesk, pump  # noqa: E402,F401


class StoppableListener(AppListener):
    made = []

    def __init__(self, *a, **k):
        super().__init__()
        self.shut = False
        self.started = False
        StoppableListener.made.append(self)

    def start(self):
        self.started = True

    def shutdown(self):
        self.shut = True


class UnloadingSpeaker:
    speaking = busy = False
    current_text = ""

    def __init__(self):
        self.off = False
        self.ready = True
        self.loads = self.unloads = 0

    def unload(self):
        self.unloads += 1
        self.off, self.ready = True, False
        return True

    def load(self):
        self.loads += 1
        self.off, self.ready = False, True

    def say(self, *a, **k):
        pass

    def stop(self):
        pass

    def close(self):
        pass


def wait_for(check, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end and not check():
        pump(0.02)
    return check()


def test_switching_to_text_and_back_unloads_and_reloads(dronedesk, monkeypatch):  # noqa: F811
    import dronedesk.app as module

    monkeypatch.setattr(module, "Listener", StoppableListener)
    app = dronedesk
    old = StoppableListener()
    app.listener = app.assistant.listener = old
    app.speaker = UnloadingSpeaker()
    app._set_io("input", "text")
    assert old.shut and app.listener is None and app.assistant.listener is None
    assert app.assistant.state is State.WAITING
    app._set_io("output", "text")
    assert wait_for(lambda: app.speaker.unloads == 1)
    app._set_io("output", "voice")
    assert wait_for(lambda: app.speaker.loads == 1)
    app._set_io("input", "both")
    assert app.listener is not None and app.listener is not old and app.listener.started
    assert app.assistant.listener is app.listener


def test_switching_never_blocks_the_interface(dronedesk):  # noqa: F811
    app = dronedesk

    class Slow(UnloadingSpeaker):
        def unload(self):
            time.sleep(0.5)
            return super().unload()

    app.speaker = Slow()
    started = time.perf_counter()
    app._set_io("output", "text")
    assert time.perf_counter() - started < 0.1  # the half second happens on another thread
    assert wait_for(lambda: app.speaker.unloads == 1)


def test_a_click_opens_the_typing_box_when_she_is_only_typed_to(dronedesk, monkeypatch):  # noqa: F811
    app = dronedesk
    typed, listened = [], []
    monkeypatch.setattr(app, "_type_command", lambda *a: typed.append(1))
    monkeypatch.setattr(app.assistant, "activate", lambda: listened.append(1))
    app.settings.io.input = "text"
    app._call()
    app.settings.io.input = "both"
    app._call()
    assert typed == [1] and listened == [1]


def test_the_tray_shows_and_offers_the_modes(dronedesk):  # noqa: F811
    app = dronedesk
    state = app._tray_state()
    assert state.io == "Ввод: голос и текст · Ответ: голосом"
    menu = app._fill_modes()
    ticked = [a.text() for a in menu.actions() if a.isCheckable() and a.isChecked()]
    assert ticked == ["Голос и текст", "Голосом"]
    text_out = [a for a in menu.actions() if a.isCheckable()][-2]  # "Текстом" under "How she answers"
    app.speaker = UnloadingSpeaker()
    text_out.trigger()
    assert app.settings.io.output == "text"


def test_the_voice_page_saves_the_switches(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    from PySide6.QtWidgets import QApplication

    from dronedesk.ui.dialogs import SettingsDialog

    QApplication.instance() or QApplication([])
    s = Settings()
    d = SettingsDialog(s, ["Микрофон"], "Голос загружен", lambda _m: "ready")
    d._pick(d.io_input, "text")
    d._pick(d.io_output, "both")
    d.night_text.setChecked(True)
    d.apply()
    assert (s.io.input, s.io.output, s.io.night_text) == ("text", "both", True)
    d.close()
