"""The Conversation page: what each state of the local model says, a check that neither freezes the window nor runs twice, and
Save and Cancel as before."""

import threading
import time
import urllib.error

import pytest
from PySide6.QtWidgets import QApplication

from dronedesk.ai import LocalAI
from dronedesk.config import AiConfig, Settings
from dronedesk.ui.dialogs import SettingsDialog

from test_settings_dialog import settle


def page(check, settings=None):
    QApplication.instance() or QApplication([])
    return SettingsDialog(settings or Settings(), [], "ok", check)


@pytest.mark.parametrize("status,title,advice", [
    ("unavailable", "Ollama не запущена", "Запустите Ollama и нажмите «Проверить снова»."),
    ("not_installed", "Модель не установлена", "ollama pull granite4.1:3b"),
    ("loading", "Модель загружается", "проверка повторится сама"),
    ("error", "Проверить не удалось", "Перезапустите её"),
    ("ready", "Модель готова", "можно разговаривать"),
])
def test_every_state_has_its_own_words(status, title, advice):
    d = page(lambda _m: status)
    settle(d)
    assert d.ai_status.text() == title and advice in d.ai_advice.text()
    assert not d.ai_again.isHidden() and d.ai_again.isEnabled()


def test_it_says_that_ordinary_commands_still_work():
    from PySide6.QtWidgets import QLabel

    d = page(lambda _m: "unavailable")
    assert any("голосовые команды работают и без модели" in label.text() for label in d.findChildren(QLabel))


def test_the_order_is_switch_state_model_history():
    d = page(lambda _m: "ready")
    d.resize(900, 620)
    d.sections.setCurrentRow([i for i in range(d.sections.count()) if d.pages.widget(i).isAncestorOf(d.ai_enabled)][0])
    d.show()
    QApplication.processEvents()
    tops = [w.mapTo(d, w.rect().topLeft()).y() for w in (d.ai_enabled, d.ai_box, d.ai_model, d.ai_remember)]
    assert tops == sorted(tops) and len(set(tops)) == 4
    d.close()


def test_started_ollama_is_seen_after_check_again():
    state = ["unavailable"]
    d = page(lambda _m: state[0])
    settle(d)
    assert "не запущена" in d.ai_status.text()
    state[0] = "ready"
    d.ai_again.click()
    settle(d)
    assert d.ai_status.text() == "Модель готова"


def test_a_slow_check_leaves_the_window_alive_and_is_asked_once():
    gate, calls = threading.Event(), []

    def slow(model):
        calls.append(model)
        gate.wait(5)
        return "ready"

    started = time.perf_counter()
    d = page(slow)
    assert time.perf_counter() - started < 2  # the window is there while Ollama has not answered
    assert d.ai_status.text() == "Проверяю…" and not d.ai_again.isEnabled()
    for _ in range(5):
        d.ai_again.click()
        d._check_ai()
    time.sleep(0.05)
    assert len(calls) == 1
    gate.set()
    settle(d)
    assert d.ai_status.text() == "Модель готова" and len(calls) == 1


def test_another_model_typed_meanwhile_is_checked_after_the_first():
    gate, calls = threading.Event(), []

    def check(model):
        calls.append(model)
        gate.wait(5)
        return "ready" if model == "qwen3:1.7b" else "not_installed"

    d = page(check)
    d.ai_model.setText("qwen3:1.7b")
    d.ai_model.editingFinished.emit()
    gate.set()
    end = time.time() + 3
    while time.time() < end and d.ai_status.text() != "Модель готова":
        QApplication.processEvents()
        time.sleep(0.005)
    assert d.ai_status.text() == "Модель готова" and calls == ["granite4.1:3b", "qwen3:1.7b"]


def test_switched_off_nothing_is_asked_and_nothing_warns():
    settings, calls = Settings(), []
    settings.ai.enabled = False
    d = page(lambda m: calls.append(m) or "unavailable", settings)
    assert calls == [] and d.ai_status.text() == "Локальная модель выключена" and d.ai_again.isHidden() and not d.ai_model.isEnabled()
    d.ai_enabled.setChecked(True)
    settle(d)
    assert len(calls) == 1 and d.ai_status.text() == "Ollama не запущена"


def test_a_check_that_breaks_is_a_failed_check():
    def broken(_model):
        raise RuntimeError

    d = page(broken)
    settle(d)
    assert d.ai_status.text() == "Проверить не удалось"


def test_cancel_changes_nothing_and_save_keeps_it(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    d = page(lambda _m: "ready", settings)
    d.ai_enabled.setChecked(False)
    d.ai_model.setText("other:1b")
    d.ai_remember.setChecked(False)
    d.reject()
    assert settings.ai.enabled and settings.ai.model == AiConfig().model and settings.ai.remember_chat
    d.apply()
    assert not settings.ai.enabled and settings.ai.model == "other:1b" and not settings.ai.remember_chat


def answer(body=None, error=None):
    import io

    def urlopen(_request, timeout=None):
        if error is not None:
            raise error
        return io.BytesIO(body)

    return urlopen


@pytest.mark.parametrize("reply,expected", [
    (answer(b'{"models": [{"name": "granite4.1:3b"}]}'), "ready"),
    (answer(b'{"models": []}'), "not_installed"),
    (answer(b"<html>"), "error"),
    (answer(error=urllib.error.HTTPError("u", 500, "x", {}, None)), "error"),
    (answer(error=urllib.error.URLError(TimeoutError())), "error"),
    (answer(error=TimeoutError()), "error"),
    (answer(error=urllib.error.URLError(ConnectionRefusedError())), "unavailable"),
])
def test_the_probe_tells_the_states_apart_and_changes_nothing(monkeypatch, reply, expected):
    monkeypatch.setattr("urllib.request.urlopen", reply)
    ai = LocalAI(AiConfig())
    assert ai.probe() == expected and ai.status == "unknown"
    assert ai.check() == ("unavailable" if expected == "error" else expected)  # for the assistant an error is "not there", as before


def test_a_model_being_loaded_is_loading_only_for_the_window(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", answer(b'{"models": [{"name": "granite4.1:3b"}, {"name": "qwen3:1.7b"}]}'))
    ai = LocalAI(AiConfig())
    ai._loading = "granite4.1:3b"
    assert ai.probe() == "loading" and ai.probe("qwen3:1.7b") == "ready"


def test_a_loading_model_is_asked_about_again_by_itself():
    state = ["loading"]
    d = page(lambda _m: state[0])
    d.show()
    d._ai_again.setInterval(10)
    d._check_ai()
    settle(d)
    state[0] = "ready"
    end = time.time() + 3
    while time.time() < end and d.ai_status.text() != "Модель готова":
        QApplication.processEvents()
        time.sleep(0.005)
    assert d.ai_status.text() == "Модель готова"
    d.close()
    assert not d._ai_again.isActive()
