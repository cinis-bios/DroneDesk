"""The main window's pages that act at once (the drones, the commands, the connections), and the live parts of the voice page:
each asks the running application through live.Hub and changes nothing by itself."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from dronedesk.assistant import State
from dronedesk.ui.pages import runs_at_once
from dronedesk.ui.widgets import KeyField

from test_app_wiring import dronedesk, pump  # noqa: F401  (fixture)


@pytest.fixture
def window(dronedesk):  # noqa: F811
    dronedesk._open_settings()
    pump()
    yield dronedesk.window
    dronedesk.window.reject()


def test_there_is_one_window_and_every_entry_opens_its_page(dronedesk, window):  # noqa: F811
    dronedesk._open_connections()
    assert dronedesk.window is window and window.pages.currentWidget() is window.connections and window.save.isHidden()  # acts at once: nothing to save
    dronedesk._show_help()
    assert dronedesk.window is window and window.pages.currentWidget() is window.commands
    window.sections.setCurrentRow(1)
    assert not window.save.isHidden()


def test_looking_at_a_drone_changes_nothing_until_use(dronedesk, window, monkeypatch):  # noqa: F811
    from dronedesk.avatar.rig import Rig

    page = window.drones
    before = dronedesk.assistant.character.id
    other = "n" if before != "n" else "v"
    assert Rig is not None and list(page.cards) == ["uzi", "v", "n", "j", "cyn", "nori"] and not page.cards["nori"].isEnabled()
    page.look_at(other)
    assert page.chosen == other and dronedesk.assistant.character.id == before
    window.wake_words.setText("моё слово")
    page.take.click()
    assert dronedesk.assistant.character.id == other == window.character.id
    assert window.wake_words.text() != "моё слово"  # each drone has forms of her own
    page.look_at(before)
    page.take.click()
    assert window.wake_words.text() == "моё слово"  # and what was typed for the first is still there
    window.apply()
    assert dronedesk.settings.wake.extra[before] == ["моё слово"] and dronedesk.settings.wake.extra.get(other, []) == []


def test_a_drone_changed_by_voice_is_followed_by_the_open_window(dronedesk, window):  # noqa: F811
    other = "v" if dronedesk.assistant.character.id != "v" else "n"
    dronedesk._apply_drone(other)
    from dronedesk.characters import BY_ID

    assert window.character.id == other and BY_ID[other].call_name in window.voice_wake.text()


def test_the_voice_of_another_drone_is_shown_and_given_back(dronedesk, window, monkeypatch):  # noqa: F811
    used, said = [], []
    monkeypatch.setattr(dronedesk, "_follow_voice", lambda c: used.append(c.id))
    monkeypatch.setattr(dronedesk.assistant, "greet", lambda text: said.append(text) or True)
    monkeypatch.setattr(dronedesk.assistant, "_speech_busy", lambda: False)
    me = dronedesk.assistant.character.id
    other = "v" if me != "v" else "n"
    dronedesk._preview_voice(other)
    assert used == [other] and len(said) == 1 and dronedesk.assistant.character.id == me
    dronedesk.bridge.speech_ended.emit()
    pump()
    assert used == [other, me] and not dronedesk._foreign_voice.isActive()
    dronedesk.settings.voice.quiet = True
    dronedesk._preview_voice(other)
    assert len(said) == 1  # quiet mode: no sound


def test_a_phrase_is_run_or_goes_to_the_field_first(dronedesk, window, monkeypatch):  # noqa: F811
    ran, typed = [], []
    window.hub.run, window.hub.type = ran.append, typed.append
    page = window.commands
    row = next(r for r in page.rows if r.at_once)
    page.choose(row)
    assert not row.go.isHidden() and sum(not r.go.isHidden() for r in page.rows) == 1
    row.go.click()
    assert ran == [row.phrase]
    own = next(r for r in page.rows if not r.at_once)
    page.start(own)
    assert typed == [own.phrase] and len(ran) == 1
    page.search.setText("таймер")
    assert page.rows and all("таймер" in name.lower() or "таймер" in phrase.lower() for name, found in page.groups() for _c, phrase in found)
    page.search.setText("ъъъ")
    assert page.rows == []


@pytest.mark.parametrize(("category", "phrase", "expected"), [
    (0, "открой ютуб", True), (3, "поставь таймер на 5 минут", True), (5, "прочитай заметки", True),
    (5, "напомни через час выпить воды", False), (0, "найди в интернете…", False), (8, "создай документ план", False),
])
def test_an_example_that_would_write_something_is_not_run(category, phrase, expected):
    assert runs_at_once(category, phrase) is expected


def test_the_switches_of_the_connections_are_the_connectors(dronedesk, window):  # noqa: F811
    manager = dronedesk.productivity.connectors
    _dot, state, switch = window.connections.rows["files"]
    assert switch.isChecked() and state.text() == "Готово"
    switch.click()
    assert not manager.get("files").enabled and state.text() == "Выключено"
    switch.click()
    assert manager.get("files").enabled
    assert not window.connections.connect_button.isEnabled()  # no client file yet: that is the first step


def test_the_microphone_test_runs_nothing_and_leaves_no_trace(dronedesk, window, monkeypatch):  # noqa: F811
    dronedesk.settings.stt.diagnostic = False
    window.sections.setCurrentRow(1)
    window._test_mic(True)
    assert dronedesk.settings.stt.diagnostic and window._mic_testing
    dronedesk.avatar.mic_level = 0.7
    window._tick()
    assert window.meter.level == 0.7
    window.sections.setCurrentRow(0)  # leaving the page ends it
    assert not dronedesk.settings.stt.diagnostic and not window._mic_testing
    window.sections.setCurrentRow(1)
    window._test_mic(True)
    window.reject()
    assert not dronedesk.settings.stt.diagnostic


def test_the_state_beside_the_voice_settings_is_hers(dronedesk, window):  # noqa: F811
    window.sections.setCurrentRow(1)
    dronedesk.assistant._set(State.WAITING)
    window._tick()
    assert window.drone_status.state.text() == "Готова"


def test_the_narrow_sidebar_still_says_the_names(window):
    window.open_page(window.commands)
    assert window.sections.item(0).text() == "" and window.sections.item(0).toolTip() == "Главная" and window.search.isHidden()
    window.find()
    assert not window.search.isHidden() and window.sections.item(0).text() == "Главная"
    window.search.setText("собственных")
    window.search.setText("")


def press(field, key, mods=Qt.NoModifier):
    field.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, mods))


def test_a_new_shortcut_is_pressed_not_typed():
    QApplication.instance() or QApplication([])
    field = KeyField()
    field.setText("ctrl+alt+n")
    press(field, Qt.Key_Return)
    press(field, Qt.Key_Escape)
    assert field.text() == "ctrl+alt+n"  # Escape keeps the old one
    press(field, Qt.Key_Return)
    press(field, Qt.Key_K)  # a bare letter would stop being typed everywhere
    assert field.text() == "ctrl+alt+n"
    press(field, Qt.Key_K, Qt.ControlModifier | Qt.ShiftModifier)
    assert field.text() == "ctrl+shift+k"
    press(field, Qt.Key_F9)  # not asking now: nothing changes
    assert field.text() == "ctrl+shift+k"
    press(field, Qt.Key_Return)
    press(field, Qt.Key_F9)
    assert field.text() == "f9"


def test_one_footer_on_every_page_and_activity_lives_in_permissions(window):
    """Fix pass: the same buttons under every page; pages that act at once say so instead of offering Save."""
    for row in range(window.sections.count()):
        window.sections.setCurrentRow(row)
        assert not window.footer.isHidden()
        acting = row in window._acting
        assert window.save.isHidden() == acting and (not window.foot_note.isHidden() if acting else True)
    names = [window.sections.item(i).data(Qt.AccessibleTextRole) for i in range(window.sections.count())]
    assert "Журнал" not in names and "Голос" not in names and "Расписание" not in names and "Батарея" not in names
    if hasattr(window, "activity_page"):
        window.open_page(window.activity_page)
        assert window.activity_page.isVisibleTo(window._agent_stack) or window._agent_stack.currentWidget() is window.activity_page


def test_the_sidebar_keeps_its_names_when_the_window_is_wide(window):
    window.resize(1200, 700)
    window.open_page(window.commands)
    assert not window.search.isHidden() and window.sections.item(0).text() == "Главная"


def test_the_sidebar_is_grouped_with_true_counts_and_her_header(window):
    from dronedesk.ui import widgets

    window.resize(1240, 720)  # wide: names and headings (narrow, the sidebar is icons alone)
    groups = [window.sections.item(i).data(widgets.GROUP) for i in range(window.sections.count())]
    assert groups[0] == "Компаньон" and groups[-1] == "Система" and len(set(groups)) == 4
    rows = window.sections.itemDelegate()
    headed = [i for i in range(window.sections.count()) if rows.heading(i)]
    assert len(headed) == 4  # one heading per group, over its first row
    row = next(i for i in range(window.pages.count()) if window.pages.widget(i) is window.commands)
    assert window.sections.item(row).data(widgets.COUNT) == window.commands.phrase_count() > 0
    assert window.header is not None and window.header.name
    window.header.click()
    assert window.pages.currentWidget() is window.drones


# ---------------------------------------------------------------- IDEAS_PLAN item 18: what she can do

def test_every_listed_example_is_understood():
    """The Commands page lists nothing she does not understand: each example (Russian, and English through the English
    rules) reaches a command. Her easter eggs and the talk with the model are handled before the command list."""
    from test_assistant import Resolver

    from dronedesk import capabilities
    from dronedesk.commands import english
    from dronedesk.commands.engine import Engine, NoMatch

    engine = Engine(Resolver())
    missed = []
    for in_english in (False, True):
        for phrase in capabilities.phrases(english=in_english):
            if phrase.group in ("Разговор", "Conversation", "Сама она", "Herself") or "…" in phrase.text:
                continue
            text = phrase.text.lower()
            said = english.to_russian(text) if in_english else text
            if not said or isinstance(engine.match(said), NoMatch):
                missed.append(phrase.text)
    assert missed == []


def test_a_phrase_with_a_comma_stays_one_phrase():
    from dronedesk import capabilities

    texts = [p.text for p in capabilities.phrases(english=False)]
    assert "запомни, что я люблю кофе" in texts and "запомни" not in texts
    assert not any("—" in t for t in texts)  # "Esc два раза — стоп" is a key to press, never a suggestion


def test_groups_keep_their_icon_and_rule_by_name():
    from dronedesk.ui.help_dialog import COMMANDS, COMMANDS_EN
    from dronedesk.ui.pages import _LOOK, runs_at_once

    for name, _examples in (*COMMANDS, *COMMANDS_EN):
        assert name in _LOOK, name  # a new group gets its icon and rule here, by name
    assert runs_at_once("Google", "открой гугл диск") is True  # asks nothing, writes nothing: "открой" may run
    assert runs_at_once("Google", "новая гугл таблица") is False  # would make a file
    assert runs_at_once("Правка и окна", "вставь") is False  # would paste into whatever window is in front
    assert runs_at_once("Экран", "нажми кнопку сохранить") is False
    assert runs_at_once("Таймеры", "поставь таймер на 5 минут") is True


def test_the_users_own_commands_come_first_and_run(dronedesk, window):  # noqa: F811
    ran = []
    window.hub.run = ran.append
    window.hub.custom = lambda: ["время учёбы"]
    page = window.commands
    page.categories.setCurrentRow(0)
    page._fill()
    title, first = page.groups()[0]
    assert title == "Мои команды" and [p for _c, p in first] == ["время учёбы"]
    row = page.rows[0]
    assert row.phrase == "время учёбы" and row.at_once
    page.start(row)
    assert ran == ["время учёбы"]
    page.search.setText("учёб")
    assert page.rows and page.rows[0].phrase == "время учёбы"
