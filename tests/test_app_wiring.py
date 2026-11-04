"""The whole application object, offscreen: everything is wired to something that exists. The voice, the microphone, the
hotkey and the program list are stand-ins; the tray menu, the windows, the timers and the signals are the real ones."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402


class FakeHotkey:
    def __init__(self, *_a):
        from PySide6.QtCore import QObject, Signal

        class S(QObject):
            pressed = Signal()
            failed = Signal(str)

        self._s = S()
        self.pressed, self.failed = self._s.pressed, self._s.failed

    def start(self):
        pass

    def stop(self):
        pass


class FakeListener:
    active_device = "тест"
    deaf_source = None

    def __init__(self, *_a, **_k):
        pass

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def open_mic(self):
        pass

    def close_mic(self):
        pass

    def reset(self):
        pass


class FakeSpeaker:
    speaking = False
    busy = False
    current_text = ""
    ready = True

    def __init__(self, config, **_k):
        self.config = config
        self.said = []
        self.voices = []
        self.backends = []

    def say(self, text, append=False):
        self.said.append(text)

    def stop(self):
        pass

    def load(self):
        pass

    def close(self):
        pass

    def use_voice(self, folder, pitch=0, xtts_voice=None):
        self.voices.append((folder, pitch, xtts_voice))

    def use_backend(self, name):
        self.backends.append(name)
        self.config.backend = name


@pytest.fixture
def nori(tmp_path, monkeypatch):
    monkeypatch.setenv("NORI_DATA_DIR", str(tmp_path))
    import nori.app as module

    monkeypatch.setattr(module, "Hotkey", FakeHotkey)
    monkeypatch.setattr(module, "Listener", FakeListener)
    monkeypatch.setattr(module, "Speaker", FakeSpeaker)
    monkeypatch.setattr(module, "check_voice", lambda *a, **k: None)
    monkeypatch.setattr(module.Catalog, "refresh_apps", lambda self: None)
    monkeypatch.setattr(module.LocalAI, "check", lambda self: "unavailable")
    monkeypatch.setattr(module, "_setup_logging", lambda: tmp_path)
    settings = module.Settings()
    settings.ui.intro_seen = True
    settings.ui.character = "uzi"
    settings.save()
    app = QApplication.instance() or QApplication([])
    n = module.NoriApp(app)
    yield n
    n.tick.stop()
    n.power_timer.stop()
    n.show_server.close()
    n.assistant._jobs.put(None)
    n.avatar.hide()
    n.bubble.hide()
    n.tray.hide()


def pump(seconds=0.05):
    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def walk(menu):
    for action in menu.actions():
        yield action
        if action.menu():
            yield from walk(action.menu())


def test_it_starts_and_every_menu_item_exists(nori):
    titles = [a.text() for a in walk(nori.menu)]
    for wanted in ("Подобрать имя по голосу…", "Проверка готовности…", "Экономить батарею", "Тихий режим (отвечать только текстом)",
                   "XTTS-v2: живой голос дрона", "RVC: голос дрона, быстрее", "Обычный (Piper): мгновенно"):
        assert wanted in titles, wanted


def test_the_help_window_opens(nori):
    from nori.ui.help_dialog import COMMANDS, HelpDialog

    dialog = HelpDialog()
    dialog.show()
    pump()
    dialog.grab()
    dialog.accept()
    assert len(COMMANDS) > 10


def test_the_tick_runs_everything_it_should(nori):
    nori._ticks = 14399
    nori.settings.calendar.ics = []
    nori._on_tick()  # the once-an-hour branch included
    nori._ticks = 239
    nori._on_tick()  # the once-a-minute branch included
    nori._ticks = 3
    nori.timers.add(300)
    nori._on_tick()
    assert nori.avatar.timer_text == "5:00"
    nori.timers.cancel()
    nori._ticks = 3
    nori._on_tick()
    assert nori.avatar.timer_text == ""


def test_every_drone_can_be_switched_to(nori):
    from nori.characters import ROSTER

    for c in ROSTER:
        if c.selectable:
            nori._apply_drone(c.id)
            assert nori.assistant.character.id == c.id
            nori.avatar.grab()
    assert nori.speaker.voices  # the voice followed


def test_the_voice_menu_switches_the_engine(nori):
    nori._set_voice("piper")
    deadline = time.time() + 3
    while "piper" not in nori.speaker.backends and time.time() < deadline:
        pump()
    assert nori.settings.voice.backend == "piper"


def test_the_power_check_and_the_saver_switch(nori):
    nori.power_action.setChecked(False)
    nori._toggle_power_saver()
    nori._check_power()
    nori.power_action.setChecked(True)
    nori._toggle_power_saver()


def test_quiet_mode_from_the_tray(nori):
    nori.quiet_action.setChecked(True)
    nori._toggle_quiet()
    assert nori.settings.voice.quiet
    nori.quiet_action.setChecked(False)
    nori._toggle_quiet()
    assert not nori.settings.voice.quiet


def test_quiet_mode_by_voice_ticks_the_menu(nori):
    nori.bridge.quiet.emit(True)
    pump()
    assert nori.quiet_action.isChecked()


def test_the_greeting_and_the_special_days(nori, monkeypatch):
    import datetime

    assert nori._greeting()
    class Day(datetime.date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 1)

    monkeypatch.setattr(datetime, "date", Day)
    assert "Новым годом" in nori._greeting()
    nori.settings.ui.easter_eggs = False
    assert "Новым годом" not in nori._greeting()


def test_a_second_start_brings_her_forward(nori):
    from nori.app import ask_running_to_show

    nori.avatar.hide()
    ask_running_to_show()
    deadline = time.time() + 3
    while not nori.avatar.isVisible() and time.time() < deadline:
        pump()
    assert nori.avatar.isVisible()


def test_the_ambient_surprises_only_when_she_is_idle(nori):
    bubbles = []
    nori._on_bubble = lambda text, kind: bubbles.append(text)
    nori.assistant._set(__import__("nori.assistant", fromlist=["State"]).State.WAITING)
    nori._next_glitch = 0
    nori._ambient()
    assert bubbles
    bubbles.clear()
    nori._next_glitch = time.time() + 99999
    nori.assistant._born = time.time() - 5 * 3600
    nori._ambient()
    assert bubbles
    bubbles.clear()
    nori._ambient()  # once per silence
    assert not bubbles


def test_the_calendars_are_read_off_the_interface_thread(nori, tmp_path):
    (tmp_path / "c.ics").write_text("BEGIN:VEVENT\nDTSTART:20991105T100000\nSUMMARY:x\nEND:VEVENT\n", encoding="utf-8")
    nori.settings.calendar.ics = [str(tmp_path / "c.ics")]
    nori._refresh_calendars()
    assert [e.title for e in nori.schedule.external] == ["x"]


def test_the_context_for_the_model_is_built_from_everything(nori):
    nori.knowledge.remember("пользователя зовут Сардор")
    nori.timers.add(600)
    nori.schedule.add(time.time() + 3600, "созвон")
    context = nori.ai.context()
    assert "Сардор" in context and "Таймер" in context and "созвон" in context


def test_a_command_goes_all_the_way_through(nori):
    nori.assistant.settings.wake.enabled = True
    nori.assistant.start()
    nori.assistant.submit("запиши заметку купить молоко")
    deadline = time.time() + 3
    while not nori.knowledge.find_notes() and time.time() < deadline:
        pump()
    assert nori.knowledge.find_notes() == ["купить молоко"]
