"""docs/IDEAS_PLAN.md item 14: the second (English) reader rests when unused and comes back when speech starts."""

from __future__ import annotations

import time

from dronedesk.config import SttConfig
from dronedesk.speech import stt


def _listener(monkeypatch, rest_min=15):
    config = SttConfig()
    config.english_rest_min = rest_min
    li = stt.Listener(config, lambda _t: None, lambda *a: None, lambda _l: None, lambda _m: None)
    loads = []
    monkeypatch.setattr(li, "_load_english", lambda: loads.append(1))
    started = []

    class NowThread:
        def __init__(self, target, name="", daemon=False):
            self.target = target

        def start(self):
            started.append(1)
            self.target()

    monkeypatch.setattr(stt.threading, "Thread", NowThread)
    return li, loads


def test_it_rests_after_the_minutes_and_wakes_on_speech(monkeypatch):
    li, loads = _listener(monkeypatch)
    li._english = object()
    li._english_used = time.monotonic()
    li._english_tick(False)
    assert li._english is not None  # used just now
    li._english_used = time.monotonic() - 16 * 60
    li._english_tick(False)
    assert li._english is None and li._english_resting
    li._english_tick(False)
    assert loads == []  # silence: it keeps resting
    li._english_tick(True)
    assert loads == [1] and not li._english_resting  # speech: back, in the background


def test_zero_means_it_never_rests(monkeypatch):
    li, _loads = _listener(monkeypatch, rest_min=0)
    li._english = object()
    li._english_used = time.monotonic() - 10 * 3600
    li._english_tick(False)
    assert li._english is not None


def test_released_for_text_only_it_does_not_come_back_by_itself(monkeypatch):
    li, loads = _listener(monkeypatch)
    li._english = None  # never loaded, or released because input is text only
    li._english_tick(True)
    assert loads == []


def test_a_reading_keeps_it_awake(monkeypatch):
    li, _loads = _listener(monkeypatch)

    class Pipeline:
        def get_generation_config(self):
            from types import SimpleNamespace

            return SimpleNamespace(language="", task="", initial_prompt="")

        def generate(self, audio, config):
            from types import SimpleNamespace

            return SimpleNamespace(texts=["Imagine Dragons"])

    li._english = Pipeline()
    li._english_used = time.monotonic() - 14 * 60
    monkeypatch.setattr(stt, "sounds_like_a_call", lambda text: True)
    li._second_reading(b"\x00\x00" * 1600, "включи имэджин драгонс", {})
    assert time.monotonic() - li._english_used < 5
