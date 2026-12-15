"""A phrase that waited behind a newer one is dropped: the recogniser must not work through a queue of old sound."""

import numpy as np

from dronedesk.config import SttConfig
from dronedesk.speech import stt


def make(finals):
    listener = stt.Listener(SttConfig(), lambda _t: None, lambda *a: finals.append(a), lambda _l: None, lambda _m: None)
    listener._read = lambda pcm: ("открой ютуб", {})
    return listener


PCM = (np.zeros(16000) + 1).astype(np.int16).tobytes()


def test_the_newest_phrase_is_read():
    finals = []
    listener = make(finals)
    listener._latest = 3
    listener._finished(PCM, 3)
    assert [f[0] for f in finals] == ["открой ютуб"]


def test_an_older_phrase_is_dropped_without_work():
    finals = []
    listener = make(finals)
    listener._read = lambda pcm: (_ for _ in ()).throw(AssertionError("must not be read"))
    listener._latest = 3
    listener._finished(PCM, 2)
    assert finals == []


def test_a_phrase_without_a_serial_is_always_read():
    finals = []
    listener = make(finals)
    listener._latest = 9
    listener._finished(PCM)
    assert len(finals) == 1


def test_a_phrase_that_waited_too_long_is_not_read_at_all():
    import time

    finals = []
    listener = make(finals)
    listener._read = lambda pcm: (_ for _ in ()).throw(AssertionError("must not be read"))
    listener._finished(PCM, None, None, time.monotonic() - stt.STALE_PHRASE_S - 1)
    assert finals == []


def test_a_phrase_read_too_late_is_dropped_after_the_work():
    import time

    finals = []
    listener = make(finals)
    heard_at = time.monotonic() - 5
    listener._read = lambda pcm: (setattr(stt.time, "monotonic", lambda: heard_at + stt.STALE_PHRASE_S + 5) or ("открой ютуб", {}))
    real = stt.time.monotonic
    try:
        listener._finished(PCM, None, None, heard_at)
    finally:
        stt.time.monotonic = real
    assert finals == []


def test_a_fresh_phrase_is_delivered():
    import time

    finals = []
    listener = make(finals)
    listener._finished(PCM, None, None, time.monotonic() - 1)
    assert len(finals) == 1


def test_qwen_gives_up_on_a_reading_that_runs_too_long():
    import numpy as np
    from dronedesk.speech.qwen_asr import QwenAsr

    class Slow:
        def run(self, *_a, **_k):
            import time
            time.sleep(0.05)
            return np.zeros((1, 4, 8), np.float32), np.zeros(1), np.zeros(1)

    asr = QwenAsr.__new__(QwenAsr)
    asr.hint, asr.language = "", ""
    asr.eos, asr.im_start, asr.im_end, asr.audio_start, asr.audio_end, asr.audio_pad = {99}, 1, 2, 3, 4, 5
    asr.tokenizer = type("T", (), {"encode": lambda s, t: type("E", (), {"ids": [7]})(), "decode": lambda s, *a, **k: "частичный текст"})()
    asr._encoder_input = "x"
    asr.encoder = type("E", (), {"run": lambda s, *a: [np.zeros((1, 4, 8), np.float32)]})()
    asr.init = Slow()
    asr.step = Slow()
    asr.embed = np.zeros((10, 8), np.float16)
    audio = np.zeros(16000, np.float32) + 0.01
    assert asr.transcribe(audio, max_seconds=0.12) == ""  # never the half of a sentence
