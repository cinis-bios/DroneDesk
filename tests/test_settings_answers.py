"""docs/IDEAS_PLAN.md item 17: the settings search answers a complaint ("voice is too quiet") with the setting it means."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from dronedesk import i18n
from dronedesk.config import Settings
from dronedesk.ui import settings_search
from dronedesk.ui.dialogs import SettingsDialog


@pytest.fixture
def lang():
    def use(code):
        i18n.set_language(code)

    yield use
    i18n.set_language("ru")


def _dialog():
    QApplication.instance() or QApplication([])
    return SettingsDialog(Settings(), ["Микрофон"], "Голос загружен", lambda _m: "ready")


@pytest.mark.parametrize("code", ["ru", "en"])
def test_every_answer_still_finds_its_setting(lang, code):
    """The words of each answer must stay a part of a row's search words: a renamed setting must not leave it dangling."""
    lang(code)
    d = _dialog()
    try:
        for _pattern, (ru, en) in settings_search.ANSWERS:
            words = settings_search.normal(ru if code == "ru" else en)
            assert any(words in row_words for _p, _row, row_words in d._rows), words
    finally:
        d.close()


@pytest.mark.parametrize("typed, meant", [
    ("голос слишком тихий", "громкость голоса"),
    ("её не слышно", "громкость голоса"),
    ("говорит очень громко", "громкость голоса"),
    ("музыка заглушает её", "приглушать музыку"),
    ("тараторит", "скорость речи"),
    ("говорит слишком быстро", "скорость речи"),
    ("не слышит меня", "чувствительность"),
    ("реагирует на телевизор", "чувствительность"),
    ("не откликается на имя", "свои варианты имени"),
    ("обрывает меня на полуслове", "длина команды"),
    ("много болтает", "реплики от себя"),
    ("тормозит", "производительность"),
    ("ест много памяти", "производительность"),
    ("садится батарея", "экономить заряд"),
    ("запускается сама при включении", "запускать вместе с windows"),
    ("аватар слишком большой", "размер больше меньше"),
    ("плеер мешает", "показывать плеер"),
    ("хочу по-английски", "язык"),
    ("не тот микрофон", "микрофон устройство"),
])
def test_russian_complaints(lang, typed, meant):
    lang("ru")
    assert settings_search.answer(typed) == meant


@pytest.mark.parametrize("typed, meant", [
    ("voice is too quiet", "voice volume"),
    ("i can't hear her", "voice volume"),
    ("music drowns her out", "lower the music"),
    ("she talks too fast", "speech speed"),
    ("she doesn't hear me", "sensitivity"),
    ("reacts to the tv", "sensitivity"),
    ("doesn't respond to her name", "your own forms of the name"),
    ("she cuts me off", "command length"),
    ("she talks too much", "her own remarks"),
    ("it lags", "performance"),
    ("uses a lot of ram", "performance"),
    ("battery drains", "save battery"),
    ("starts with windows", "start with windows"),
    ("avatar is too big", "size bigger smaller"),
    ("wrong microphone", "microphone input device"),
])
def test_english_complaints(lang, typed, meant):
    lang("en")
    assert settings_search.answer(typed) == meant


def test_plain_names_still_search_as_before(lang):
    lang("ru")
    assert settings_search.answer("ab") is None
    d = _dialog()
    try:
        d.search.setText("громкость")
        assert not d.meant.isVisible() and d.meant.isHidden()  # a name: the old search, no answer line
    finally:
        d.close()


def test_typing_a_complaint_opens_the_setting(lang):
    lang("en")
    d = _dialog()
    d.show()
    try:
        d.search.setText("voice is too quiet")
        QApplication.processEvents()
        page = d.sections.currentRow()
        shown = [row for p, row, words in d._rows if p == page and not row.isHidden() and "voice volume" in words]
        assert shown, "the voice volume row is shown"
        assert not d.meant.isHidden() and "Voice volume" in d.meant.text()
        assert d.nothing.isHidden()
        d.search.setText("")
        assert d.meant.isHidden()
    finally:
        d.close()
