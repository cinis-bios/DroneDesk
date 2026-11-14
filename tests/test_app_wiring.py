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
    settings.ui.intro_on_start = False  # the short intro has its own test (test_intro_characters.py)
    settings.ui.character = "uzi"
    settings.media.folders = [str(tmp_path / "Media")]  # never the user's own folders
    settings.media.show_external = False  # nor the Windows media sessions of this computer
    settings.save()
    import nori.tools.media as media_tools

    monkeypatch.setattr(media_tools, "PLAYER", None)  # restored after the test: no player outlives its app
    app = QApplication.instance() or QApplication([])
    n = module.NoriApp(app)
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


def test_the_language_switches_without_a_restart(nori):
    """Settings -> Language: English. The menu, her name, her lines, the voice (her English model) and the help follow at
    once; back to Russian restores all of it."""
    from nori import i18n
    from nori.config import MODELS_DIR
    from nori.ui.help_dialog import HelpDialog

    nori.settings.ui.language = "en"
    nori._apply_language()
    for _ in range(100):  # the voice follows on a thread
        pump(0.02)
        if nori.speaker.voices and nori.speaker.voices[-1][0] and "en" in nori.speaker.voices[-1][0]:
            break
    assert i18n.en()
    titles = [a.text() for a in walk(nori.menu)]
    for wanted in ("Settings…", "What she can do…", "Quiet mode (text answers only)", "Quit", "Drone"):
        assert wanted in titles, wanted
    assert not any(any("а" <= ch <= "я" for ch in t.lower()) for t in titles if t), titles
    assert nori.speaker.voices[-1][:2] == (str(MODELS_DIR / "rvc" / "en" / "uzi"), 1)
    assert nori.bubble.name == "Uzi"
    assert nori.assistant.reactions.lines.get("success")[0].isascii()
    assert "Uzi Doorman" in nori.ai.persona
    help_window = HelpDialog()
    assert help_window.windowTitle() == "What she can do"
    nori._on_bubble("Настройки сохранены.", "success")
    assert nori.bubble.text == "Settings saved."

    nori.settings.ui.language = "ru"
    nori._apply_language()
    for _ in range(100):
        pump(0.02)
        if nori.speaker.voices[-1][0] and "en" not in nori.speaker.voices[-1][0].split(os.sep):
            break
    assert not i18n.en()
    assert "Настройки…" in [a.text() for a in walk(nori.menu)]
    assert nori.speaker.voices[-1][:2] == (str(MODELS_DIR / "rvc" / "uzi"), 3)
    assert nori.bubble.name == "Узи"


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


def test_every_window_is_english_in_english(nori, tmp_path, monkeypatch):
    """Settings -> English: every window a person can open reads in English (her own data, like a reminder's words, may
    be in any language; there is none here)."""
    from nori import i18n
    from nori.power import Power
    from nori.selfcheck import run_checks
    from nori.ui.calibration_dialog import NameCalibrationDialog
    from nori.ui.dialogs import AliasDialog, SettingsDialog
    from nori.ui.help_dialog import HelpDialog
    from nori.ui.productivity_panels import ConnectionsPanel, MemoryPanel, RemindersPanel
    from nori.ui.selfcheck_dialog import SelfCheckDialog

    nori.settings.ui.language = "en"
    nori._apply_language()
    pump(0.2)
    assert i18n.en()
    windows = {
        "settings": SettingsDialog(nori.settings, ["USB mic"], "ok", lambda _m: "ready"),
        "help": HelpDialog(),
        "names": AliasDialog(nori.aliases),
        "readiness": SelfCheckDialog(lambda: run_checks(nori.settings, character=nori.assistant.character,
                                                        devices=lambda: ["USB mic"], ai_status=lambda: "unavailable",
                                                        power=Power(15, True), autostart=lambda: None,
                                                        available_gb=lambda: 1.0)),
        "reminders": RemindersPanel(nori.productivity.reminders, nori.knowledge),
        "memory": MemoryPanel(nori.productivity.memory, nori.knowledge, nori.settings, nori.settings.save, lambda: tmp_path),
        "connections": ConnectionsPanel(nori.productivity.connectors, nori.productivity.auth, nori.settings,
                                        nori.settings.save, "UTC"),
        "calibration": NameCalibrationDialog(nori.assistant, nori.settings),
    }
    for name, window in windows.items():
        assert _russian(_texts(window)) == [], (name, _russian(_texts(window)))
    assert windows["calibration"].prompt.text() == "“Uzi, what time is it”"
    nori.reminder_card.push(1, "call mom")
    assert _russian(_texts(nori.reminder_card)) == []
    shown = {}
    monkeypatch.setattr("nori.app.QMessageBox.about", lambda _p, title, text: shown.update(title=title, text=text))
    nori._about()
    assert shown["title"] == "About DroneDesk" and not _russian([shown["text"]])
    windows["calibration"].reject()


def test_glasses_are_put_on_per_model_remembered_and_the_desk_stays_put(nori, tmp_path):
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
    nori._set_character("mini_v", announce=False)
    rig = nori.avatar.rig
    assert rig is not None and list(rig.accessories) == ["glasses"]
    nori._fill_accessories()
    assert [a.text() for a in nori.wear_menu.actions()] == ["Очки"] and not nori.wear_menu.actions()[0].isChecked()
    nori._toggle_accessory("glasses")
    assert nori.avatar.worn == ("glasses",) and nori.settings.ui.worn == {"mini_v": ["glasses"]}
    from nori.config import Settings

    assert Settings.load().ui.worn == {"mini_v": ["glasses"]}  # still on after a restart
    nori._fill_accessories()
    assert nori.wear_menu.actions()[0].isChecked()
    nori._set_character("mini_uzi", announce=False)  # another model: what V wears is not hers
    assert nori.avatar.worn == ()
    nori._fill_accessories()
    assert len(nori.wear_menu.actions()) == 1 and not nori.wear_menu.actions()[0].isEnabled()  # "this drone has none"
    nori._set_character("mini_v", announce=False)
    assert nori.avatar.worn == ("glasses",)  # and V has hers on again when she comes back
    nori._toggle_accessory("glasses")
    assert nori.avatar.worn == () and nori.settings.ui.worn == {"mini_v": []}
    nori.avatar.rig.accessories.clear()
    nori._fill_accessories()
    assert len(nori.wear_menu.actions()) == 1 and not nori.wear_menu.actions()[0].isEnabled()
