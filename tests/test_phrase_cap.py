"""A phrase in a noisy room: the pause that ends it never comes. It is cut at stt.max_phrase_s and read, never thrown away
(the log of 2026-12-21: "skipped a 10 s stretch of sound (not a command)", over and over, with the user's words in it)."""

from __future__ import annotations

import queue
import threading

import numpy as np

from dronedesk.config import Settings, SttConfig
from dronedesk.speech.stt import BLOCK, Endpointer, Listener, MAX_COMMAND_S, NoiseGate, phrase_blocks


class _Now:
    def submit(self, fn, *args):
        fn(*args)


def _listener(max_phrase_s: float, listening: bool):
    config = SttConfig(backend="qwen", max_phrase_s=max_phrase_s)
    listener = Listener.__new__(Listener)
    listener.config = config
    listener._open, listener._reset, listener._switch, listener._stop = (threading.Event() for _ in range(4))
    listener._open.set()
    listener.deaf_source = None
    listener.listening_source = lambda: listening
    listener._endpointer = Endpointer(max_blocks=phrase_blocks(max_phrase_s), drop_long=True)
    listener._worker = _Now()
    listener._generation = listener._latest = listener._epoch = 0
    listener._qwen = object()
    listener._partial_busy = False
    read: list[float] = []
    listener._finished = lambda pcm, *_rest: read.append(len(pcm) / 2 / 16000)
    return listener, read


def _run(listener, seconds: float, level: float = 0.2):
    blocks: queue.Queue[bytes] = queue.Queue()
    loud = (np.ones(BLOCK) * level * 32767).astype(np.int16).tobytes()
    count = int(seconds * 10)
    for _ in range(count):
        blocks.put(loud)
    fed = [0]

    def on_level(_value):
        fed[0] += 1
        if fed[0] >= count:
            listener._stop.set()

    listener.on_level = on_level
    listener._pump(blocks)


def test_a_phrase_with_no_pause_is_cut_and_read_when_listening():
    listener, read = _listener(5, listening=True)
    _run(listener, 12)
    assert read and abs(read[0] - 5.0) < 0.3  # cut at 5 s and read, not dropped


def test_waiting_still_reads_it_once_and_takes_the_noise_as_the_room():
    listener, read = _listener(7, listening=False)
    _run(listener, 20)
    assert len(read) == 1 and abs(read[0] - 7.0) < 0.3  # her name may be in it; then the same noise doesn't start phrases


def test_the_cap_is_kept_between_3_and_10_seconds():
    assert phrase_blocks(1) == 30 and phrase_blocks(7) == 70 and phrase_blocks(60) == int(MAX_COMMAND_S * 10)


def test_the_setting_survives_a_save():
    import dataclasses
    import json

    s = Settings()
    s.stt.max_phrase_s = 5.0
    again = Settings._from_dict(json.loads(json.dumps(dataclasses.asdict(s))))
    assert again.stt.max_phrase_s == 5.0


def test_shutdown_while_the_microphone_runs_does_not_raise():
    listener, _read = _listener(5, listening=True)
    from concurrent.futures import ThreadPoolExecutor

    listener._worker = ThreadPoolExecutor(max_workers=1)
    listener._stop.set()
    listener._worker.shutdown()
    listener._submit(print, "never")  # the 2026-12-14 crash: "cannot schedule new futures after shutdown"


def test_noise_gate_still_absorbs():
    gate = NoiseGate(85)
    gate.absorb(0.05)
    assert not gate.update(0.06)


def test_autostart_change_does_not_crash_the_settings_save(monkeypatch):
    """2026-12-21: set_autostart named a module that wasn't imported; every settings save stopped there, before the
    language was applied (the language could not be changed)."""
    from contextlib import contextmanager

    from dronedesk import app

    done: list[tuple] = []

    class FakeReg:
        HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = 0, 0, 1

        @staticmethod
        @contextmanager
        def OpenKey(*_a):
            yield "key"

        @staticmethod
        def SetValueEx(_key, name, *_rest):
            done.append(("set", name))

        @staticmethod
        def DeleteValue(_key, name):
            done.append(("delete", name))

    monkeypatch.setattr(app, "winreg", FakeReg)
    app.set_autostart(True)
    app.set_autostart(False)
    assert ("set", app.PRODUCT) in done and ("delete", app.PRODUCT) in done
