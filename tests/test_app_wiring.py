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
    mic_open = False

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
def dronedesk(tmp_path, monkeypatch, request):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    import dronedesk.app as module

    monkeypatch.setattr(module, "Hotkey", FakeHotkey)
    monkeypatch.setattr(module, "held_elsewhere", lambda spec: False)  # never this computer's own hotkeys
    monkeypatch.setattr(module, "Listener", FakeListener)
    monkeypatch.setattr(module, "Speaker", FakeSpeaker)
    monkeypatch.setattr(module, "check_voice", lambda *a, **k: None)
    monkeypatch.setattr(module.Catalog, "refresh_apps", lambda self: None)
    monkeypatch.setattr(module.LocalAI, "check", lambda self: "unavailable")
    monkeypatch.setattr(module, "_setup_logging", lambda: tmp_path)
    settings = module.Settings()
    settings.ui.intro_seen = True
    settings.ui.intro_on_start = False  # the short intro has its own test (test_intro_characters.py)
    settings.ui.character = "uzi"
    settings.media.folders = [str(tmp_path / "Media")]  # never the user's own folders
    settings.media.show_external = False  # nor the Windows media sessions of this computer
    # @pytest.mark.parametrize("dronedesk", [{"media.enabled": False}], indirect=True): settings of its own
    for name, value in getattr(request, "param", {}).items():
        section, field = name.split(".")
        setattr(getattr(settings, section), field, value)
    settings.save()
    import dronedesk.tools.media as media_tools

    monkeypatch.setattr(media_tools, "PLAYER", None)  # restored after the test: no player outlives its app
    monkeypatch.setattr(media_tools, "HISTORY", None)  # the same for the history of played songs
    app = QApplication.instance() or QApplication([])
    n = module.DroneDeskApp(app)
    yield n
    if n.player is not None:
        n.player.close_player()
    n.tick.stop()
    n.power_timer.stop()
    n.show_server.close()
    n.assistant._jobs.put(None)
    n.avatar.hide()
    n.bubble.hide()
    n.tray.hide()
    n._esc_watch.stop()
    n.status_line.hide()
    n.pointer.hide()
    if n.type_box is not None:
        n.type_box.hide()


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


def test_it_starts_and_every_menu_item_exists(dronedesk):
    titles = [a.text() for a in walk(dronedesk.menu)]
    for wanted in ("Подобрать имя по голосу…", "Проверка готовности…", "Экономить батарею",
                   "XTTS-v2: живой голос дрона", "RVC: голос дрона, быстрее", "Обычный (Piper): мгновенно"):
        assert wanted in titles, wanted


def test_the_help_window_opens(dronedesk):
    from dronedesk.ui.help_dialog import COMMANDS

    dronedesk._show_help()
    pump()
    assert dronedesk.window.isVisible() and dronedesk.window.pages.currentWidget() is dronedesk.window.commands
    dronedesk.window.grab()
    assert len(COMMANDS) > 10 and len(dronedesk.window.commands.rows) > 30
    dronedesk.window.reject()


def test_the_tick_runs_everything_it_should(dronedesk):
    dronedesk._ticks = 14399
    dronedesk.settings.calendar.ics = []
    dronedesk._on_tick()  # the once-an-hour branch included
    dronedesk._ticks = 239
    dronedesk._on_tick()  # the once-a-minute branch included
    dronedesk._ticks = 3
    dronedesk.timers.add(300)
    dronedesk._on_tick()
    assert dronedesk.avatar.timer_text == "5:00"
    dronedesk.timers.cancel()
    dronedesk._ticks = 3
    dronedesk._on_tick()
    assert dronedesk.avatar.timer_text == ""


def test_every_drone_can_be_switched_to(dronedesk):
    from dronedesk.characters import ROSTER

    for c in ROSTER:
        if c.selectable:
            dronedesk._apply_drone(c.id)
            assert dronedesk.assistant.character.id == c.id
            dronedesk.avatar.grab()
    assert dronedesk.speaker.voices  # the voice followed


def test_the_voice_menu_switches_the_engine(dronedesk):
    dronedesk._set_voice("piper")
    deadline = time.time() + 3
    while "piper" not in dronedesk.speaker.backends and time.time() < deadline:
        pump()
    assert dronedesk.settings.voice.backend == "piper"


def test_the_power_check_and_the_saver_switch(dronedesk):
    dronedesk.power_action.setChecked(False)
    dronedesk._toggle_power_saver()
    dronedesk._check_power()
    dronedesk.power_action.setChecked(True)
    dronedesk._toggle_power_saver()


def test_quiet_mode_from_the_tray(dronedesk):
    dronedesk.popup.refresh()
    dronedesk.popup.quiet.click()
    assert dronedesk.settings.voice.quiet
    dronedesk.popup.quiet.click()
    assert not dronedesk.settings.voice.quiet


def test_quiet_mode_by_voice_shows_in_the_tray(dronedesk):
    dronedesk.bridge.quiet.emit(True)
    pump()
    dronedesk.popup.refresh()
    assert dronedesk.popup.quiet.isChecked()


def test_the_greeting_and_the_special_days(dronedesk, monkeypatch):
    import datetime

    assert dronedesk._greeting()
    class Day(datetime.date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 1)

    monkeypatch.setattr(datetime, "date", Day)
    assert "Новым годом" in dronedesk._greeting()
    dronedesk.settings.ui.easter_eggs = False
    assert "Новым годом" not in dronedesk._greeting()


def test_a_second_start_brings_her_forward(dronedesk):
    from dronedesk.app import ask_running_to_show

    dronedesk.avatar.hide()
    ask_running_to_show()
    deadline = time.time() + 3
    while not dronedesk.avatar.isVisible() and time.time() < deadline:
        pump()
    assert dronedesk.avatar.isVisible()


def test_the_ambient_surprises_only_when_she_is_idle(dronedesk):
    bubbles = []
    dronedesk._on_bubble = lambda text, kind: bubbles.append(text)
    dronedesk.assistant._set(__import__("dronedesk.assistant", fromlist=["State"]).State.WAITING)
    dronedesk._next_glitch = 0
    dronedesk._ambient()
    assert bubbles
    bubbles.clear()
    dronedesk._next_glitch = time.time() + 99999
    dronedesk.assistant._born = time.time() - 5 * 3600
    dronedesk._ambient()
    assert bubbles
    bubbles.clear()
    dronedesk._ambient()  # once per silence
    assert not bubbles


def test_the_calendars_are_read_off_the_interface_thread(dronedesk, tmp_path):
    (tmp_path / "c.ics").write_text("BEGIN:VEVENT\nDTSTART:20991105T100000\nSUMMARY:x\nEND:VEVENT\n", encoding="utf-8")
    dronedesk.settings.calendar.ics = [str(tmp_path / "c.ics")]
    dronedesk._refresh_calendars()
    assert [e.title for e in dronedesk.schedule.external] == ["x"]


def test_the_context_for_the_model_is_built_from_everything(dronedesk):
    dronedesk.knowledge.remember("пользователя зовут Сардор")
    dronedesk.timers.add(600)
    dronedesk.schedule.add(time.time() + 3600, "созвон")
    context = dronedesk.ai.context()
    assert "Сардор" in context and "Таймер" in context and "созвон" in context


def test_a_command_goes_all_the_way_through(dronedesk):
    dronedesk.assistant.settings.wake.enabled = True
    dronedesk.assistant.start()
    dronedesk.assistant.submit("запиши заметку купить молоко")
    deadline = time.time() + 3
    while not dronedesk.knowledge.find_notes() and time.time() < deadline:
        pump()
    assert dronedesk.knowledge.find_notes() == ["купить молоко"]


def test_the_language_switches_without_a_restart(dronedesk):
    """Settings -> Language: English. The menu, her name, her lines, the voice (her English model) and the help follow at
    once; back to Russian restores all of it."""
    from dronedesk import i18n
    from dronedesk.config import MODELS_DIR

    dronedesk.settings.ui.language = "en"
    dronedesk._apply_language()
    for _ in range(100):  # the voice follows on a thread
        pump(0.02)
        if dronedesk.speaker.voices and dronedesk.speaker.voices[-1][0] and "en" in dronedesk.speaker.voices[-1][0]:
            break
    assert i18n.en()
    titles = [a.text() for a in walk(dronedesk.menu)]
    for wanted in ("What she can do…", "Advanced", "Quit"):
        assert wanted in titles, wanted
    assert not any(any("а" <= ch <= "я" for ch in t.lower()) for t in titles if t), titles
    assert (dronedesk.popup.settings.text(), dronedesk.popup.type.text(), dronedesk.popup.quiet.text()) == ("Settings", "Type a command", "Quiet mode")
    assert dronedesk.speaker.voices[-1][:2] == (str(MODELS_DIR / "rvc" / "en" / "uzi"), 1)
    assert dronedesk.bubble.name == "Uzi"
    assert dronedesk.assistant.reactions.lines.get("success")[0].isascii()
    assert "Uzi Doorman" in dronedesk.ai.persona
    dronedesk._show_help()
    assert dronedesk.window.sections.currentItem().toolTip() == "Commands"
    dronedesk.window.reject()
    dronedesk._on_bubble("Настройки сохранены.", "success")
    assert dronedesk.bubble.text == "Settings saved."

    dronedesk.settings.ui.language = "ru"
    dronedesk._apply_language()
    for _ in range(100):
        pump(0.02)
        if dronedesk.speaker.voices[-1][0] and "en" not in dronedesk.speaker.voices[-1][0].split(os.sep):
            break
    assert not i18n.en()
    assert dronedesk.popup.settings.text() == "Настройки" and "Выход" in [a.text() for a in walk(dronedesk.menu)]
    assert dronedesk.speaker.voices[-1][:2] == (str(MODELS_DIR / "rvc" / "uzi"), 3)
    assert dronedesk.bubble.name == "Узи"


def _texts(widget):
    """Every text a person can read in a window: titles, labels, buttons, boxes, tabs, list items, tool tips."""
    from PySide6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QTabWidget,
                                   QTableWidget, QWidget)

    out = [widget.windowTitle(), widget.toolTip()]
    for w in widget.findChildren(QWidget):
        out.append(w.toolTip())
        if isinstance(w, (QLabel, QAbstractButton)):
            out.append(w.text())
        if isinstance(w, QGroupBox):
            out.append(w.title())
        if isinstance(w, QLineEdit):
            out.append(w.placeholderText())
        if isinstance(w, QComboBox):
            out += [w.itemText(i) for i in range(w.count()) if w.itemText(i) != "Русский"]
        if isinstance(w, QTabWidget):
            out += [w.tabText(i) for i in range(w.count())]
        if isinstance(w, QListWidget):
            out += [w.item(i).text() for i in range(w.count())]
        if isinstance(w, QTableWidget):
            out += [w.horizontalHeaderItem(i).text() for i in range(w.columnCount()) if w.horizontalHeaderItem(i)]
    return [t for t in out if t]


def _russian(texts):
    return [t for t in texts if any("а" <= ch <= "я" or ch == "ё" for ch in t.lower())]


def test_every_window_is_english_in_english(dronedesk, tmp_path, monkeypatch):
    """Settings -> English: every window a person can open reads in English (her own data, like a reminder's words, may
    be in any language; there is none here)."""
    from dronedesk import i18n
    from dronedesk.power import Power
    from dronedesk.selfcheck import run_checks
    from dronedesk.ui.calibration_dialog import NameCalibrationDialog
    from dronedesk.ui.dialogs import AliasDialog, SettingsDialog
    from dronedesk.ui.productivity_panels import MemoryPanel, RemindersPanel
    from dronedesk.ui.selfcheck_dialog import SelfCheckDialog

    dronedesk.settings.ui.language = "en"
    dronedesk._apply_language()
    pump(0.2)
    assert i18n.en()
    windows = {
        "settings": SettingsDialog(dronedesk.settings, ["USB mic"], "ok", lambda _m: "ready", hub=dronedesk._hub()),
        "names": AliasDialog(dronedesk.aliases),
        "readiness": SelfCheckDialog(lambda: run_checks(dronedesk.settings, character=dronedesk.assistant.character,
                                                        devices=lambda: ["USB mic"], ai_status=lambda: "unavailable",
                                                        power=Power(15, True), autostart=lambda: None,
                                                        available_gb=lambda: 1.0)),
        "reminders": RemindersPanel(dronedesk.productivity.reminders, dronedesk.knowledge),
        "memory": MemoryPanel(dronedesk.productivity.memory, dronedesk.knowledge, dronedesk.settings, dronedesk.settings.save, lambda: tmp_path),
        "calibration": NameCalibrationDialog(dronedesk.assistant, dronedesk.settings),
    }
    for name, window in windows.items():
        assert _russian(_texts(window)) == [], (name, _russian(_texts(window)))
    assert windows["calibration"].prompt.text() == "“Uzi, what time is it”"
    dronedesk.reminder_card.push(1, "call mom")
    assert _russian(_texts(dronedesk.reminder_card)) == []
    shown = {}
    monkeypatch.setattr("dronedesk.app.QMessageBox.about", lambda _p, title, text: shown.update(title=title, text=text))
    dronedesk._about()
    assert shown["title"] == "About DroneDesk" and not _russian([shown["text"]])
    windows["calibration"].reject()


def test_glasses_are_put_on_per_model_remembered_and_the_desk_stays_put(dronedesk, tmp_path):
    """V's model has glasses that none of its toggles shows: the user puts them on and takes them off from the menu."""
    import json

    from PySide6.QtGui import QColor, QImage

    def model(name, accessories):
        folder = tmp_path / "avatar" / name
        folder.mkdir(parents=True)
        image = QImage(10, 10, QImage.Format_ARGB32)
        image.fill(QColor("#8844cc"))
        image.save(str(folder / "p.png"))
        piece = {"file": "p.png", "x": 5, "y": 5, "w": 10, "h": 10}
        manifest = {"format": 1, "name": name, "width": 40, "height": 40, "outfits": {"default": {"bottom": [piece]}},
                    "eyes": {"normal": {"open": [piece], "closed": [piece]}}, "mouths": {"normal": {"closed": [piece]}},
                    "looks": {"idle": {"eyes": "normal"}}, "extras": {"accessories": accessories}}
        (folder / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")

    model("mini_v", {"glasses": [{"file": "p.png", "x": 6, "y": 6, "w": 10, "h": 10}]})
    model("mini_uzi", {})
    dronedesk._set_character("mini_v", announce=False)
    rig = dronedesk.avatar.rig
    assert rig is not None and list(rig.accessories) == ["glasses"]
    dronedesk._fill_accessories()
    assert [a.text() for a in dronedesk.wear_menu.actions()] == ["Очки"] and not dronedesk.wear_menu.actions()[0].isChecked()
    dronedesk._toggle_accessory("glasses")
    assert dronedesk.avatar.worn == ("glasses",) and dronedesk.settings.ui.worn == {"mini_v": ["glasses"]}
    from dronedesk.config import Settings

    assert Settings.load().ui.worn == {"mini_v": ["glasses"]}  # still on after a restart
    dronedesk._fill_accessories()
    assert dronedesk.wear_menu.actions()[0].isChecked()
    dronedesk._set_character("mini_uzi", announce=False)  # another model: what V wears is not hers
    assert dronedesk.avatar.worn == ()
    dronedesk._fill_accessories()
    assert len(dronedesk.wear_menu.actions()) == 1 and not dronedesk.wear_menu.actions()[0].isEnabled()  # "this drone has none"
    dronedesk._set_character("mini_v", announce=False)
    assert dronedesk.avatar.worn == ("glasses",)  # and V has hers on again when she comes back
    dronedesk._toggle_accessory("glasses")
    assert dronedesk.avatar.worn == () and dronedesk.settings.ui.worn == {"mini_v": []}
    dronedesk.avatar.rig.accessories.clear()
    dronedesk._fill_accessories()
    assert len(dronedesk.wear_menu.actions()) == 1 and not dronedesk.wear_menu.actions()[0].isEnabled()


def test_the_voice_stays_loaded_when_something_is_about_to_be_said(dronedesk):
    calls = []
    dronedesk.speaker.rest, dronedesk.speaker.warm_up = lambda: calls.append("rest"), lambda: calls.append("warm")

    def run():
        dronedesk._rest_voice()
        deadline = time.time() + 2
        while not calls and time.time() < deadline:
            time.sleep(0.01)
        return calls.pop()

    assert run() == "rest"
    dronedesk.timers.add(3600)
    assert run() == "rest"
    dronedesk.productivity.reminders.add(time.time() + 90, "выпить воды")
    assert run() == "warm"
