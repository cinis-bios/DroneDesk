"""A phrase that waited behind a newer one is dropped: the recogniser must not work through a queue of old sound."""

import numpy as np

from nori.config import SttConfig
from nori.speech import stt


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
