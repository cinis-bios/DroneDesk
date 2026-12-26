"""Part D of docs/V3_PLAN.md: the night auto-switch (typed at night -> text, spoken -> voice), a file attached to the chat,
and a pinned answer."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from dronedesk import attach
from dronedesk.assistant import Assistant, State
from dronedesk.chat_log import ChatLog
from dronedesk.commands.engine import Engine
from dronedesk.tools.base import Registry
from test_assistant import Clock, FakeAI, FakeSpeaker, FakeUi, Resolver
from test_io_modes import AssistantListener, at, settings_with


def make(night=True, hour=23):
    s = settings_with("both", "voice", night)
    speaker, ui = FakeSpeaker(), FakeUi()
    a = Assistant(s, Engine(Resolver()), Registry(), speaker, AssistantListener(), ui, ai=FakeAI(), clock=Clock(),
                  threaded=False)
    a.wall = at(hour)
    a.start()
    return a, speaker, ui


# ---------------------------------------------------------------- the night auto-switch

def test_at_night_a_typed_question_is_answered_in_text():
    a, speaker, ui = make()
    a.submit("расскажи про чёрные дыры", via="text")
    assert speaker.said == []
    assert any(kind == "reply" for kind, _t in ui.bubbles)


def test_at_night_a_spoken_question_is_answered_aloud():
    a, speaker, ui = make()
    a.submit("расскажи про чёрные дыры", via="voice")
    assert speaker.said  # asked by voice: she answers by voice
    assert any(kind == "reply" for kind, _t in ui.bubbles)


def test_by_day_both_are_answered_aloud():
    for via in ("text", "voice"):
        a, speaker, _ui = make(hour=12)
        a.submit("расскажи про чёрные дыры", via=via)
        assert speaker.said, via


def test_without_night_text_typed_questions_are_said_at_night_as_before():
    a, speaker, _ui = make(night=False)
    a.submit("расскажи про чёрные дыры", via="text")
    assert speaker.said


def test_after_a_spoken_answer_her_unasked_words_stay_text_at_night():
    a, speaker, _ui = make()
    a.submit("расскажи про чёрные дыры", via="voice")
    said = len(speaker.said)
    a._set(State.WAITING)
    a._speak("Кстати, уже поздно.")  # nothing asked for this: night text holds
    assert len(speaker.said) == said
    a._speak("Таймер!", force=True)  # a timer is still said
    assert speaker.said[-1] == "Таймер!"


def test_the_chat_and_chips_submit_as_text(monkeypatch):
    sent = []
    a, _speaker, _ui = make()
    monkeypatch.setattr(a, "_queue", lambda job, doubtful, via="voice": sent.append(via))
    a.submit("привет", via="text")
    from dronedesk.commands.engine import Call

    a.run_call(Call("system.time", {}, "chip"))
    assert sent == ["text", "text"]


# ---------------------------------------------------------------- a file attached to the chat

def test_check_refuses_honestly(tmp_path):
    picture = tmp_path / "фото.png"
    picture.write_bytes(b"\x89PNG....")
    empty = tmp_path / "пусто.txt"
    empty.write_text("", encoding="utf-8")
    text = tmp_path / "отчёт.txt"
    text.write_text("Итоги квартала: выручка выросла.", encoding="utf-8")
    assert "Картинки" in attach.check(str(picture))
    assert attach.check(str(empty)) == "Файл пустой."
    assert attach.check(str(tmp_path / "нет.txt")) == "Не нашла этот файл."
    assert attach.check(str(text)) == ""


def test_check_refuses_a_file_over_the_cap(tmp_path, monkeypatch):
    big = tmp_path / "big.txt"
    big.write_text("x", encoding="utf-8")
    monkeypatch.setattr(attach, "SIZE_CAP", 0)
    assert "20 МБ" in attach.check(str(big))


class _App:
    def __init__(self, tmp_path):
        self.chat_log = ChatLog(tmp_path / "chat_log.json")
        self.calls = []

        class _Assistant:
            class character:
                id = "uzi"

            def run_call(inner, call, shown=""):
                self.calls.append((call, shown))

        self.assistant = _Assistant()


def test_an_attached_text_file_is_summed_up_by_the_usual_tool(tmp_path):
    app = _App(tmp_path)
    file = tmp_path / "отчёт.txt"
    file.write_text("Итоги квартала: выручка выросла.", encoding="utf-8")
    attach.run(app, str(file))
    (call, shown), = app.calls
    assert call.tool == "docs.summarize" and call.params == {"path": str(file)}
    assert shown == "Файл: отчёт.txt — перескажи"


def test_an_attached_picture_is_answered_in_the_chat_without_the_model(tmp_path):
    app = _App(tmp_path)
    picture = tmp_path / "фото.jpg"
    picture.write_bytes(b"\xff\xd8\xff")
    attach.run(app, str(picture))
    assert app.calls == []
    me, her = app.chat_log.messages[-2:]
    assert me["who"] == "me" and "фото.jpg" in me["text"]
    assert her["who"] == "her" and "Картинки" in her["text"]


def test_the_app_attaches_through_the_panel(dronedesk, tmp_path):
    app = dronedesk
    file = tmp_path / "заметки.txt"
    file.write_text("Купить молоко. Позвонить маме.", encoding="utf-8")
    called = []
    app.assistant.run_call = lambda call, shown="": called.append((call.tool, shown))
    panel = app._chat_window()
    panel.attach.emit(str(file))
    assert called == [("docs.summarize", "Файл: заметки.txt — перескажи")]


# ---------------------------------------------------------------- a pinned answer

@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_pin_and_unpin_from_the_panel(dronedesk, qapp):
    app = dronedesk
    app.chat_log.her("Код от домофона: 1234.", "reply", "uzi")
    app.chat_log.her("Готово.", "status", "uzi")
    first = app.chat_log.messages[0]["id"]
    panel = app._chat_window()
    panel.pin.emit(first, True)
    qapp.processEvents()
    assert [m["id"] for m in app.chat_log.pinned()] == [first]
    assert not panel.pins.isHidden()
    assert "1234" in panel.pins_layout.itemAt(0).widget().text()
    panel.pin.emit(first, False)
    qapp.processEvents()
    assert app.chat_log.pinned() == [] and panel.pins.isHidden()


def test_a_pinned_answer_survives_a_restart_and_the_cap(tmp_path):
    log = ChatLog(tmp_path / "chat_log.json")
    log.her("Важное: пароль от wifi на холодильнике.", "reply", "uzi")
    log.set_pinned(log.messages[0]["id"], True)
    for i in range(600):
        log.me(f"сообщение {i}", "text")
    log.save()
    again = ChatLog(tmp_path / "chat_log.json")
    assert [m["text"] for m in again.pinned()] == ["Важное: пароль от wifi на холодильнике."]


from test_app_wiring import dronedesk  # noqa: E402,F401
