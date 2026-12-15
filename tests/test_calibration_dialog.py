"""The calibration window, offscreen, with the assistant's usual fakes. Settings go to a temporary folder."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from dronedesk.assistant import State  # noqa: E402
from dronedesk.characters import BY_ID  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.ui.calibration_dialog import NameCalibrationDialog  # noqa: E402

from test_assistant import world  # noqa: E402,F401  (fixture)


@pytest.fixture
def window(world, tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))  # the dialog saves the settings
    QApplication.instance() or QApplication([])
    assistant = world[0]
    assistant.set_character(BY_ID["v"])
    return NameCalibrationDialog(assistant, assistant.settings), world


def test_it_asks_for_the_name_with_a_command_and_takes_the_microphone(window):
    dialog, (assistant, _ran, _speaker, listener, *_) = window
    assert dialog.prompt.text() == "«Ви, который час»" and "Попытка 1 из 3" in dialog.progress.text()
    assert listener.open and assistant.state is State.LISTENING
    assert not dialog.save.isEnabled() and not dialog.again.isEnabled()


def test_a_different_phrase_is_asked_for_each_time(window):
    dialog, (assistant, *_rest) = window
    assistant.on_final("для который час")
    assert dialog.prompt.text() == "«Ви, какая сегодня дата»"
    assistant.on_final("для какая сегодня дата")
    assert dialog.prompt.text() == "«Ви, сколько времени»"


def test_it_shows_each_attempt_and_the_live_text(window):
    dialog, (assistant, *_rest) = window
    assistant.on_partial("для кото")
    assert dialog.live.text() == "для кото" and dialog.status.text() == "Слышу…"
    assistant.on_final("для который час")
    assert "для" in dialog.rows.text() and "Новое написание" in dialog.rows.text() and "Попытка 2 из 3" in dialog.progress.text()
    assert dialog.live.text() == "для который час" and dialog.status.text() == "Слушаю…"  # what was written stays in sight


def test_after_three_attempts_it_offers_to_keep_the_new_spelling(window):
    dialog, (assistant, _ran, speaker, *_rest) = window
    for said in ("для который час", "вы какая сегодня дата", "для сколько времени"):
        assistant.on_final(said)
    assert dialog.progress.text() == "Готово." and dialog.save.isEnabled()
    assert "«для»" in dialog.result.text()
    dialog.save.click()
    assert assistant.settings.wake.learned == {"v": ["для"]}
    assert Settings.load().wake.learned == {"v": ["для"]}  # and it is on disk
    assert assistant.calibration is None and assistant.state is State.WAITING  # the microphone is back to the name
    assert speaker.said == []  # not a word was said in all this


def test_nothing_to_keep_leaves_save_off(window):
    dialog, (assistant, *_rest) = window
    for said in ("ви который час",) * 3:
        assistant.on_final(said)
    assert not dialog.save.isEnabled() and "Добавлять нечего" in dialog.result.text()


def test_cancel_gives_everything_back_and_keeps_nothing(window):
    dialog, (assistant, *_rest) = window
    assistant.on_final("для который час")
    dialog.cancel.click()
    assert assistant.calibration is None and assistant.state is State.WAITING and assistant.settings.wake.learned == {}


def test_again_starts_over_and_forget_clears_what_was_kept(window):
    dialog, (assistant, *_rest) = window
    for said in ("для который час", "для какая сегодня дата", "для сколько времени"):
        assistant.on_final(said)
    dialog.again.click()
    assert dialog.cal.attempts == [] and "Попытка 1 из 3" in dialog.progress.text()
    for said in ("для который час", "для какая сегодня дата", "для сколько времени"):
        assistant.on_final(said)
    dialog.save.click()
    assistant.start_name_calibration()  # a new window would offer the reset
    again = NameCalibrationDialog(assistant, assistant.settings)
    assert again.forget.isEnabled()
    again.forget.click()
    assert assistant.settings.wake.learned == {} and not again.forget.isEnabled()
    again.cancel.click()


def test_the_three_kinds_of_attempt_are_told_apart_in_words(window):
    dialog, (assistant, *_rest) = window
    said = []
    for phrase in ("ви который час", "для какая сегодня дата", "сегодня вечером пойдём гулять в парк"):
        assistant.on_final(phrase)
        said.append(dialog.rows.text().replace(":", ".").split(".")[0])
        assert dialog.last_caption.text() == f"Попытка {len(said)}"
    assert said == ["Имя распознано", "Новое написание", "Неразборчиво"]
    assert dialog.steps.kinds == ["known", "new", "unclear"]


def test_the_phrase_is_the_largest_thing_and_the_privacy_note_is_short(window):
    dialog, _ = window
    dialog.show()
    dialog.ensurePolished()
    biggest = max((w for w in (dialog.head, dialog.prompt, dialog.progress, dialog.status, dialog.live, dialog.hint)), key=lambda w: w.font().pointSizeF())
    assert biggest is dialog.prompt and dialog.hint.text() == "Звук не сохраняется."


def test_nothing_said_here_ever_runs_not_even_after_it_closes(window):
    dialog, (assistant, ran, speaker, listener, *_rest) = window
    assistant.on_final("ви открой телеграм")
    assistant.on_final("открой ютуб")
    assert ran == [] and speaker.said == []
    before = listener.resets
    dialog.reject()  # the recogniser may still be reading the last attempt: it is told to throw it away
    assert listener.resets == before + 1 and assistant.calibration is None


def test_silence_closes_it_and_gives_the_microphone_back(window):
    dialog, (assistant, *_rest) = window
    assert dialog._timeout.isActive() and dialog._timeout.interval() == 180_000
    dialog._timeout.timeout.emit()
    assert assistant.calibration is None and assistant.state is State.WAITING and not dialog._timeout.isActive()
    assert assistant.settings.wake.learned == {}


def test_in_english(window):
    from dronedesk import i18n

    dialog, (assistant, *_rest) = window
    dialog.reject()
    i18n.set_language("en")
    dialog = NameCalibrationDialog(assistant, assistant.settings)
    assert dialog.progress.text() == "Attempt 1 of 3" and dialog.hint.text() == "Audio isn't saved." and dialog.save.text() == "Save tuning"
    dialog.reject()
