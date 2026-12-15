"""The voice-conversion client, tested against a stand-in worker (no torch, no model, no sound).

MOCKED: the real worker needs .venv-rvc and ~1 GB of models; what is checked here is the protocol,
the cache, the failure handling and the "never speak in another voice" rule.
"""

import struct
import sys
import textwrap

import numpy as np
import pytest

from dronedesk.config import VoiceConfig
from dronedesk.speech.rvc_client import RvcClient, RvcError
from dronedesk.speech.tts import VoiceError, check_voice

FAKE_WORKER = textwrap.dedent('''
    import os, struct, sys
    mode = os.environ.get("FAKE_MODE", "ok")
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    if mode == "never_ready":
        sys.exit(2)
    out.write(b"RDY1")
    while True:
        head = sys.stdin.buffer.read(12)
        if len(head) < 12:
            break
        _, rate, count = struct.unpack("<4sII", head)
        raw = sys.stdin.buffer.read(count * 4)
        if mode == "error":
            msg = b"boom"
            out.write(b"ERR1" + struct.pack("<I", len(msg)) + msg)
        elif mode == "die":
            sys.exit(3)
        else:
            out.write(b"OK01" + struct.pack("<I", count) + raw)   # "conversion" = identity
''')


@pytest.fixture
def worker(tmp_path):
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER)
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "v.pth").write_bytes(b"x")

    def make(mode="ok", cache=True):
        import os
        os.environ["FAKE_MODE"] = mode
        return RvcClient(sys.executable, str(folder), str(tmp_path), 3, 2, (tmp_path / "cache") if cache else None,
                         startup_timeout=20, worker_script=str(script))

    yield make
    import os
    os.environ.pop("FAKE_MODE", None)


AUDIO = (np.sin(np.linspace(0, 200, 4000)) * 0.3).astype(np.float32)


def test_round_trip_and_cache(worker):
    client = worker()
    client.start()
    out = client.convert(AUDIO, 22050)
    assert np.allclose(out, AUDIO)
    client.close()
    assert not client.alive
    # the same phrase again needs no worker at all: it comes from the cache
    assert np.allclose(client.convert(AUDIO, 22050), AUDIO, atol=1e-3)
    assert not client.alive


def test_a_different_phrase_is_not_served_from_the_cache(worker):
    client = worker()
    client.start()
    client.convert(AUDIO, 22050)
    client.close()
    other = (AUDIO * 0.5).astype(np.float32)
    assert np.allclose(client.convert(other, 22050), other)  # no cached answer: the worker is restarted on demand
    assert client.alive
    client.close()


def test_worker_error_is_reported_not_hidden(worker):
    client = worker("error", cache=False)
    client.start()
    with pytest.raises(RvcError, match="boom"):
        client.convert(AUDIO, 22050)
    client.close()


def test_worker_dying_mid_conversion_raises_and_next_call_restarts(worker):
    client = worker("die", cache=False)
    client.start()
    with pytest.raises(RvcError):
        client.convert(AUDIO, 22050)
    assert not client.alive
    import os
    os.environ["FAKE_MODE"] = "ok"
    assert np.allclose(client.convert(AUDIO, 22050), AUDIO)
    client.close()


def test_a_worker_that_never_gets_ready_is_an_error(worker):
    client = worker("never_ready")
    with pytest.raises(RvcError):
        client.start()


def test_cache_key_depends_on_the_pitch(worker, tmp_path):
    a = worker()
    key_a = a._key(AUDIO, 22050)
    a.pitch = 8
    a._signature = ""
    assert a._key(AUDIO, 22050) != key_a


# ----------------------------------------------------- settings and the voice rule


def test_unknown_backend_is_refused():
    with pytest.raises(VoiceError):
        check_voice(VoiceConfig(backend="sapi"))


def test_rvc_without_its_files_says_what_is_missing(tmp_path):
    config = VoiceConfig(backend="rvc", rvc_model_dir=str(tmp_path / "none"), rvc_python=str(tmp_path / "none.exe"))
    with pytest.raises(VoiceError) as error:
        check_voice(config)
    assert "pth" in str(error.value) or "модель" in str(error.value)
