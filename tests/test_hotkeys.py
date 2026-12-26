"""Shortcuts (25.12.2026). On the user's laptop the chat's Ctrl+Alt+Space opened the Claude app instead (it holds those keys),
and the shortcut field "did nothing": her own Ctrl+Alt+X never reached it, because a registered combination goes to the
program holding it, not to the window in front. Now the field lets her keys through while it waits, refuses keys that
cannot be used with the reason, the chat moves off a default another program holds, and both keys apply at once.

A few tests register RARE for real for a moment (no one uses Ctrl+Alt+Shift+F11); the rest use fakes."""

import time

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from dronedesk import i18n
from dronedesk.config import Settings
from dronedesk.ui import hotkey
from dronedesk.ui.hotkey import Hotkey, held_elsewhere, pause_all
from test_app_wiring import FakeHotkey, dronedesk, pump  # noqa: F401

RARE = "ctrl+alt+shift+f11"
CTRL_ALT = Qt.ControlModifier | Qt.AltModifier


@pytest.fixture(autouse=True)
def _never_left_paused():
    QApplication.instance() or QApplication([])
    yield
    pause_all(False)


def _until(condition, seconds: float = 2.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return bool(condition())


def _press(field, key, mods=Qt.NoModifier) -> None:
    field.keyPressEvent(QKeyEvent(QEvent.KeyPress, key, mods))


def _release(field, key, mods=Qt.NoModifier) -> None:
    field.keyReleaseEvent(QKeyEvent(QEvent.KeyRelease, key, mods))


def _field(monkeypatch, taken=()):
    from dronedesk.ui.widgets import KeyField

    paused: list[bool] = []
    monkeypatch.setattr(hotkey, "pause_all", paused.append)
    monkeypatch.setattr(hotkey, "held_elsewhere", lambda spec: spec in taken)
    field = KeyField()
    field.setText("ctrl+alt+c")
    notes: list[tuple[str, str]] = []
    field.noted.connect(lambda text, kind: notes.append((text, kind)))
    return field, paused, notes


# ------------------------------------------------------------------ the hotkey itself (real keys, for a moment)

def test_a_paused_hotkey_lets_its_keys_go_and_takes_them_back():
    keys = Hotkey(RARE)
    failed: list[str] = []
    keys.failed.connect(failed.append)
    keys.start()
    try:
        assert held_elsewhere(RARE)  # start() returns once they are registered
        pause_all(True)  # a shortcut is being recorded: the keys reach the field
        assert _until(lambda: not held_elsewhere(RARE))
        pause_all(False)
        time.sleep(0.05)
        assert _until(lambda: held_elsewhere(RARE))
    finally:
        keys.stop()
    assert not held_elsewhere(RARE)  # stop() waits until they are free (keys swapped between hers and the chat's)
    assert not failed


def test_keys_another_program_holds_are_said_in_the_language_of_the_app():
    i18n.set_language("en")
    holder = Hotkey(RARE)  # as another program would
    holder.start()
    try:
        second = Hotkey(RARE)
        said: list[str] = []
        second.failed.connect(said.append)
        second.start()
        assert _until(lambda: said)
        assert second.taken
        assert said == ["Ctrl+Alt+Shift+F11 is already used by another program. Choose other keys in Settings → Voice Setup."]
    finally:
        holder.stop()


def test_keys_it_cannot_read_are_said_in_english_too():
    i18n.set_language("en")
    keys = Hotkey("ctrl+alt+-")
    said: list[str] = []
    keys.failed.connect(said.append)
    keys.start()
    assert _until(lambda: said)
    assert said == ["I don't understand the shortcut “ctrl+alt+-”."] and not keys.taken
    assert hotkey.parse("ctrl+alt+ß") is None  # once a crash: "ß".upper() is two letters


# ------------------------------------------------------------------ the field in Settings

def test_while_the_field_waits_her_hotkeys_let_their_keys_through(monkeypatch):
    field, paused, notes = _field(monkeypatch)
    field.mousePressEvent(None)
    assert paused == [True] and notes[-1] == ("Нажмите новые клавиши. Esc — оставить прежние.", "hint")
    _press(field, Qt.Key_Control, Qt.ControlModifier)
    _press(field, Qt.Key_Alt, CTRL_ALT)
    _press(field, Qt.Key_X, CTRL_ALT)  # her own keys: they arrive now instead of calling her
    assert field.text() == "ctrl+alt+x" and paused == [True, False] and notes[-1] == ("", "")


def test_escape_keeps_the_old_keys_and_lets_her_keys_work_again(monkeypatch):
    field, paused, notes = _field(monkeypatch)
    field.mousePressEvent(None)
    _press(field, Qt.Key_Escape)
    assert field.text() == "ctrl+alt+c" and paused == [True, False] and notes[-1] == ("", "")


def test_a_closed_window_never_leaves_her_keys_paused(monkeypatch):
    field, paused, _notes = _field(monkeypatch)
    field.show()
    field.mousePressEvent(None)
    field.hide()
    assert paused == [True, False]


def test_keys_another_program_holds_are_refused_with_the_reason(monkeypatch):
    i18n.set_language("en")
    field, _paused, notes = _field(monkeypatch, taken={"ctrl+alt+j"})
    field.mousePressEvent(None)
    _press(field, Qt.Key_J, CTRL_ALT)
    assert field.text() == "ctrl+alt+c"  # the old ones stay
    assert notes[-1] == ("Another program already uses Ctrl+Alt+J. Choose other keys.", "problem")


def test_keys_taken_before_they_arrive_are_noticed(monkeypatch):
    """Ctrl+Alt+Space with the Claude app running: Ctrl and Alt reach the field, Space never does."""
    i18n.set_language("en")
    field, paused, notes = _field(monkeypatch)
    field.mousePressEvent(None)
    _press(field, Qt.Key_Control, Qt.ControlModifier)
    _press(field, Qt.Key_Alt, CTRL_ALT)
    _release(field, Qt.Key_Alt, Qt.ControlModifier)
    assert notes[-1][1] == "hint"  # Ctrl is still held
    _release(field, Qt.Key_Control)
    assert notes[-1] == ("Those keys never got here: another program seems to hold them. Choose others.", "problem")
    assert paused == [True] and field.text() == "ctrl+alt+c"  # still waiting for keys that work


def test_keys_that_cannot_be_used_are_explained(monkeypatch):
    field, _paused, notes = _field(monkeypatch)
    field.mousePressEvent(None)
    _press(field, Qt.Key_Slash, Qt.ControlModifier | Qt.ShiftModifier)
    _press(field, Qt.Key_N)  # a bare letter would stop being typed everywhere
    assert notes[-1][1] == "problem" and notes[-1][0].startswith("Такие клавиши назначить нельзя.")
    assert field.text() == "ctrl+alt+c"


def _settings_page(monkeypatch, taken=()):
    from dronedesk.ui.dialogs import SettingsDialog

    monkeypatch.setattr(hotkey, "pause_all", lambda on: None)
    monkeypatch.setattr(hotkey, "held_elsewhere", lambda spec: spec in taken)
    settings = Settings()
    settings.wake.hotkey = "ctrl+alt+x"
    return settings, SettingsDialog(settings, ["Микрофон"], "Голос загружен", lambda _m: "ready")


def test_her_keys_in_the_chat_field_are_refused_there_and_then(monkeypatch):
    i18n.set_language("en")
    settings, window = _settings_page(monkeypatch)
    field = window.chat_hotkey
    field.mousePressEvent(None)
    _press(field, Qt.Key_X, CTRL_ALT)
    assert field.text() == "ctrl+alt+c"
    assert not field.note.isHidden() and field.note.text() == "Ctrl+Alt+X already calls her by voice. Choose other keys."
    field.mousePressEvent(None)
    _press(field, Qt.Key_T, CTRL_ALT)
    assert field.text() == "ctrl+alt+t" and field.note.isHidden()
    window.apply()
    assert settings.chat.hotkey == "ctrl+alt+t"


def test_the_chat_keys_in_her_field_are_refused_too(monkeypatch):
    _settings, window = _settings_page(monkeypatch)
    field = window.hotkey
    field.mousePressEvent(None)
    _press(field, Qt.Key_C, CTRL_ALT)
    assert field.text() == "ctrl+alt+x" and field.note.text() == "Ctrl+Alt+C уже открывает поле для команды. Выберите другие клавиши."


def test_the_rows_say_what_each_key_does(monkeypatch):
    i18n.set_language("en")
    _settings, window = _settings_page(monkeypatch)
    from PySide6.QtWidgets import QLabel

    names = [label.text() for label in window.findChildren(QLabel)]
    assert "Voice command" in names and "Type a command" in names


# ------------------------------------------------------------------ the app

def test_the_chat_moves_off_a_default_another_program_holds(dronedesk, monkeypatch):  # noqa: F811
    import dronedesk.app as module

    i18n.set_language("en")
    taken = {"ctrl+alt+space", "ctrl+alt+c"}  # the Claude app's keys, and say C as well
    monkeypatch.setattr(module, "held_elsewhere", lambda spec: spec in taken)
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(dronedesk, "_on_bubble", lambda text, kind: said.append((text, kind)))
    monkeypatch.setattr(dronedesk, "NOTICE_AFTER_MS", 0)  # 6 s in the app: after her waking up and the intro
    dronedesk.settings.chat.hotkey = "ctrl+alt+space"
    dronedesk._start_hotkeys()
    assert dronedesk._chat_keys == "ctrl+alt+t" and dronedesk.chat_hotkey is not None
    assert not said  # not under "Просыпаюсь…"
    pump()
    assert Settings.load().chat.hotkey == "ctrl+alt+t"  # kept, so Settings shows the keys that work
    assert said == [("Ctrl+Alt+Space is used by another program, so you type to me with Ctrl+Alt+T now. "
                     "You can change it in Settings → Voice Setup.", "reply")]
    dronedesk._start_hotkeys()  # the next start: nothing moves, nothing is said
    pump()
    assert dronedesk._chat_keys == "ctrl+alt+t" and len(said) == 1


def test_keys_the_user_chose_are_never_moved(dronedesk, monkeypatch):  # noqa: F811
    import dronedesk.app as module

    monkeypatch.setattr(module, "held_elsewhere", lambda spec: True)
    dronedesk.settings.chat.hotkey = "ctrl+alt+j"
    dronedesk._start_hotkeys()
    assert dronedesk._chat_keys == "ctrl+alt+j" and dronedesk.settings.chat.hotkey == "ctrl+alt+j"


def test_new_keys_from_settings_apply_at_once(dronedesk, monkeypatch):  # noqa: F811
    import dronedesk.app as module

    made: list[str] = []

    class Recording(FakeHotkey):
        def __init__(self, spec):
            super().__init__()
            made.append(spec)

    monkeypatch.setattr(module, "Hotkey", Recording)
    monkeypatch.setattr(module, "set_autostart", lambda enabled: None)  # never the real Run key

    class Window:
        def __init__(self, her, chat):
            self.keys = her, chat

        def apply(self):
            dronedesk.settings.wake.hotkey, dronedesk.settings.chat.hotkey = self.keys

    # Three keys since dictation (docs/V3_PLAN.md F1): hers, the typing box's and dictation's, (re)started together.
    dronedesk._settings_saved(Window("ctrl+alt+j", dronedesk.settings.chat.hotkey))  # her keys: no restart needed
    assert made == ["ctrl+alt+j", "ctrl+alt+c", "ctrl+alt+d"] and dronedesk._her_keys == "ctrl+alt+j"
    dronedesk._settings_saved(Window("ctrl+alt+c", "ctrl+alt+j"))  # swapped: all let go first, then taken
    assert made[3:] == ["ctrl+alt+c", "ctrl+alt+j", "ctrl+alt+d"]
    dronedesk._settings_saved(Window("ctrl+alt+c", "ctrl+alt+j"))  # nothing changed: nothing restarted
    assert len(made) == 6


def test_dictation_keys_never_share_hers_or_the_typing_boxs(dronedesk, monkeypatch):  # noqa: F811
    import dronedesk.app as module

    made: list[str] = []

    class Recording(FakeHotkey):
        def __init__(self, spec):
            super().__init__()
            made.append(spec)

    monkeypatch.setattr(module, "Hotkey", Recording)
    dronedesk.settings.dictation.hotkey = dronedesk.settings.chat.hotkey  # the same as the typing box's
    dronedesk._start_hotkeys()
    assert made.count(dronedesk.settings.chat.hotkey) == 1 and dronedesk.dictation_hotkey is None
    dronedesk.settings.dictation.enabled = False
    dronedesk.settings.dictation.hotkey = "ctrl+alt+w"
    made.clear()
    dronedesk._start_hotkeys()
    assert "ctrl+alt+w" not in made  # switched off: no keys taken at all
