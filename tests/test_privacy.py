"""Secrets stay out of everything kept between runs (dronedesk/privacy.py): the chat history and the saved memory."""

import json
import threading

import pytest

from dronedesk.ai import LocalAI
from dronedesk.config import AiConfig
from dronedesk.privacy import looks_secret, without_secrets

from test_ai_memory import Response


@pytest.fixture
def sent(monkeypatch):
    box = type("Box", (), {"bodies": [], "answer": ["Хорошо."]})()

    def urlopen(request, timeout=None, cancel=None):
        box.bodies.append(json.loads(request.data))
        return Response(box.answer)

    monkeypatch.setattr("dronedesk.ai._open", urlopen)
    return box


def ask(ai, text):
    return ai.ask(text, lambda _s: None, threading.Event())


@pytest.mark.parametrize("text", [
    "мой пароль кошка123", "my password is hunter2", "пин-код 4821", "код из смс 551203", "номер карты запиши",
    "4276 1234 5678 9010", "ключ sk-abcdefghijklmnop1234567890", "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "вот он: Zx81kQp02LmN93vbTTy477aaQ0", "seed phrase apple river stone", "токен бота такой",
])
def test_these_look_like_secrets(text):
    assert looks_secret(text)


@pytest.mark.parametrize("text", [
    "расскажи про чёрные дыры", "включи Imagine Dragons", "что такое https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "сколько будет 1234 умножить на 5678", "позвони по номеру 2024", "открой папку C:\\Users\\Surface\\Documents\\Projects2026",
    "what is the capital of France", "напомни в 21:30 про встречу",
])
def test_ordinary_phrases_do_not(text):
    assert not looks_secret(text)


def test_an_exchange_with_a_secret_is_not_remembered_or_written(sent, tmp_path):
    path = tmp_path / "chat.json"
    ai = LocalAI(AiConfig(), path)
    ask(ai, "привет")
    ask(ai, "мой пароль от почты кошка123, запомни")
    assert [m["content"] for m in ai.history] == ["привет", "Хорошо."]
    assert "кошка123" not in path.read_text(encoding="utf-8")
    ask(ai, "как дела")
    assert all("кошка123" not in m["content"] for m in sent.bodies[-1]["messages"])  # nor sent back to the model


def test_a_secret_in_her_answer_drops_the_exchange_too(sent, tmp_path):
    path = tmp_path / "chat.json"
    ai = LocalAI(AiConfig(), path)
    sent.answer = ["Ваш пароль qwerty."]
    ask(ai, "что я тебе говорил")
    assert ai.history == [] and not path.exists()


def test_a_history_written_before_the_filter_is_cleaned_on_load(tmp_path):
    path = tmp_path / "chat.json"
    old = [{"role": "user", "content": "привет", "who": "uzi"}, {"role": "assistant", "content": "Привет.", "who": "uzi"},
           {"role": "user", "content": "мой пин-код 4821", "who": "uzi"}, {"role": "assistant", "content": "Запомнила.", "who": "uzi"}]
    path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    ai = LocalAI(AiConfig(), path)
    assert [m["content"] for m in ai.history] == ["привет", "Привет."]
    assert "4821" not in path.read_text(encoding="utf-8")  # removed from the disk as well


def test_without_secrets_takes_the_pair():
    history = [{"role": "user", "content": "раз"}, {"role": "assistant", "content": "ваш token abc"},
               {"role": "user", "content": "два"}, {"role": "assistant", "content": "ответ"}]
    assert [m["content"] for m in without_secrets(history)] == ["два", "ответ"]


def test_the_memory_uses_the_same_filter():
    from dronedesk.productivity import memory

    assert memory.looks_secret is looks_secret
