"""The new interface pieces inside the real application window: tray entries, the three panels, the reminder card.

MOCKED as in test_app_wiring: voice, microphone, hotkey, program discovery, the local model; the data folder is tmp_path.
"""

import time

from test_app_wiring import nori, pump, walk  # noqa: F401  (fixture)


def test_the_tray_has_the_three_new_panels_and_they_open(nori):  # noqa: F811
    titles = [a.text() for a in walk(nori.menu)]
    for wanted in ("Напоминания и задачи…", "Память…", "Подключения…"):
        assert wanted in titles
    nori._open_reminders()
    nori._open_memory()
    nori._open_connections()
    pump()
    for key in ("reminders", "memory", "connections"):
        panel = nori._panels[key]
        assert panel.isVisible()
        panel.close()


def test_the_reminder_card_buttons_change_the_reminder(nori):  # noqa: F811
    book = nori.productivity.reminders
    first = book.add(time.time() + 60, "выпить воды")
    second = book.add(time.time() + 120, "позвонить")
    nori._show_reminder_card(first.id, "Напоминаю: выпить воды.", "")
    nori._show_reminder_card(second.id, "Напоминаю: позвонить.", "")
    pump()
    card = nori.reminder_card
    assert card.isVisible() and card.text.text() == "Напоминаю: позвонить." and "Ещё ждут: 1" in card.more.text()
    card._act("snooze")
    assert book.get(second.id).status == "pending" and book.get(second.id).due > time.time() + 500
    card._act("done")
    assert book.get(first.id).status == "done" and not card.isVisible()


def test_the_productivity_database_lives_in_the_data_folder(nori, tmp_path):  # noqa: F811
    assert (tmp_path / "productivity.db").is_file()
    assert nori.registry.get("reminder.add") is not None and nori.registry.get("gmail.send") is not None
    assert nori.engine.projects is nori.productivity.memory
