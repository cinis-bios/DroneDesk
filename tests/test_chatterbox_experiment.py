"""EXPERIMENT 2026-12-20: the live Chatterbox voice is off unless switched on, and picks a tone per phrase."""
from dronedesk.config import VoiceConfig
from dronedesk.speech.chatterbox_client import TONES, tone_for


def test_off_by_default():
    assert VoiceConfig().chatterbox == "off"


def test_every_tone_has_its_parameters():
    for folder, ex, cfg, temp in TONES.values():
        assert folder.startswith("uzi_") and 0 <= ex <= 1 and 0 <= cfg <= 1 and temp > 0


def test_mood_decides_first():
    assert tone_for("Opening YouTube.", "annoyed") == "goryachaya"
    assert tone_for("Opening YouTube.", "sarcastic") == "suhaya"
    assert tone_for("Opening YouTube.", "concerned") == "shirokaya"


def test_words_decide_in_a_neutral_mood():
    assert tone_for("Opening YouTube.") == "bodraya"
    assert tone_for("Ugh, seriously? Again!") == "goryachaya"
    assert tone_for("Sure, whatever.") == "suhaya"
    assert tone_for("I miss my dad.") == "shirokaya"


def test_trim_tail_cuts_the_mumble_after_a_pause() -> None:
    import numpy as np
    from dronedesk.speech import chatterbox_client as cbx
    rate = cbx.RATE
    t = np.arange(rate) / rate
    speech = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)  # 1 s "line"
    pause = np.zeros(rate // 4, np.float32)
    mumble = (0.2 * np.sin(2 * np.pi * 180 * t[: rate // 2])).astype(np.float32)
    out = cbx.trim_tail(np.concatenate([speech, pause, mumble]), chars=15)
    assert rate <= len(out) <= rate + rate // 10


def test_trim_tail_keeps_a_pause_inside_the_line() -> None:
    import numpy as np
    from dronedesk.speech import chatterbox_client as cbx
    rate = cbx.RATE
    t = np.arange(rate // 2) / rate
    word = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    pause = np.zeros(rate // 4, np.float32)
    take = np.concatenate([word, pause, word])
    assert len(cbx.trim_tail(take, chars=40)) == len(take)  # the pause comes before she could have said 40 characters


# ---- 2026-12-20, after the first live try: loading, stopping and failing must never cost her the reply

class _Client:
    """A stand-in for ChatterboxClient: fails on the piece it is told to, counts what it was asked."""

    def __init__(self, fail_on: str | None = None, ready: bool = True):
        self.fail_on, self.ready_now, self.asked = fail_on, ready, []

    def voice_spec(self, tone):
        return tone

    def speak(self, text, voice):
        import numpy as np
        from dronedesk.speech.xtts_client import XttsError
        self.asked.append(text)
        if text == self.fail_on:
            raise XttsError("Chatterbox stopped answering.")
        yield np.ones(2400, np.float32)


def _speaker(client, chatterbox="all", rvc_after=True):
    from types import SimpleNamespace
    from dronedesk.speech import tts
    sp = object.__new__(tts.Speaker)
    sp._cbx, sp._cbx_loading, sp.emotion = client, False, "neutral"
    sp.config = SimpleNamespace(chatterbox=chatterbox, chatterbox_piece_chars=48, chatterbox_rvc=rvc_after)
    sp._closed = False
    sp._ready_folder = lambda: None
    sp._pending_samples = lambda: 0
    sp.usual = []
    sp._pieces = lambda voice, text, syn, rvc: iter([("usual", text)] if not sp.usual.append(text) else [])
    return sp


class _Rvc:
    alive = True

    def __init__(self):
        self.converted = []

    def convert(self, audio, rate):
        self.converted.append(len(audio))
        return audio * 0 + 0.5


def test_a_failure_mid_reply_hands_the_rest_to_the_usual_voice():
    from dronedesk.speech import tts
    client = _Client(fail_on="Second one.")
    sp = _speaker(client)
    out = list(tts.Speaker._pieces_cbx(sp, "First one. Second one. Third one.", _Rvc(), voice="piper", syn=None))
    assert client.asked == ["First one.", "Second one."]
    assert sp.usual == ["Second one. Third one."]  # nothing lost, nothing said twice
    assert len(out) == 2


def test_not_loaded_means_the_usual_voice_now_and_a_start_in_the_background(monkeypatch):
    from dronedesk.speech import tts
    sp = _speaker(_Client(ready=False))
    sp._cbx_wanted = lambda: True
    started = []
    monkeypatch.setattr(tts.threading, "Thread", lambda target, name, daemon: type("T", (), {"start": lambda self: started.append(name)})())
    assert tts.Speaker._cbx_ready(sp) is False
    assert tts.Speaker._cbx_ready(sp) is False
    assert started == ["dronedesk-chatterbox-start"]  # one start, not one per phrase
    sp._cbx.ready_now = True
    assert tts.Speaker._cbx_ready(sp) is True


def test_a_stop_that_reaches_the_model_is_silent():
    import io
    import struct
    from dronedesk.speech import chatterbox_client as cbx
    client = object.__new__(cbx.ChatterboxClient)
    message = b"Engine: synthesis cancelled during S3Gen+HiFT"
    stream = io.BytesIO(b"ERR1" + struct.pack("<I", len(message)) + message)
    import threading
    client._lock, client.loaded, client.last_timing = threading.Lock(), True, {}
    client._proc = type("P", (), {"stdin": io.BytesIO(), "poll": lambda self: None, "pid": 1})()
    client._read = lambda count, timeout: stream.read(count)
    assert list(client.speak("Opening YouTube.", "spec")) == []


def test_scraps_go_with_their_neighbour():
    from dronedesk.speech.chatterbox_client import pieces
    assert pieces("Ugh, humans are kinda predictable, ya know?", 28) == ["Ugh, humans are kinda", "predictable, ya know?"]
    assert all(len(p) >= 12 for p in pieces("No. Wait, what? Yes, okay, sure, fine, go on then, whatever you like.", 20))
    assert " ".join(pieces("Ugh, humans are kinda predictable, ya know?", 28)) == "Ugh, humans are kinda predictable, ya know?"


def test_the_first_piece_is_cut_short_only_at_a_pause():
    from dronedesk.speech import tts
    sp = _speaker(_Client())
    list(tts.Speaker._pieces_cbx(sp, "They think they're the smartest thing ever, but most of the time they mess up.", None))
    assert sp._cbx.asked[0] == "They think they're the smartest thing ever,"
    sp = _speaker(_Client())
    list(tts.Speaker._pieces_cbx(sp, "Well, that is a really long thing to say out loud.", None))
    assert sp._cbx.asked == ["Well, that is a really long thing to say out loud."]  # no pause to cut at but a scrap


def test_turbo_is_the_default_model_with_its_own_files_and_voices(tmp_path):
    from dronedesk.speech import chatterbox_client as cbx
    assert VoiceConfig().chatterbox_model == "turbo"
    p = cbx.server_paths(tmp_path)
    assert p["t3"].name == "t3-turbo-q8_0.gguf" and p["s3gen"].name == "s3gen-turbo-q8_0.gguf"
    assert cbx.server_paths(tmp_path, "mtl")["t3"].name == "t3-mtl-q8_0.gguf"
    client = cbx.ChatterboxClient(tmp_path)
    assert client.voice_spec("suhaya").split("|")[0].endswith("turbo_uzi_D_4s")
    assert cbx.ChatterboxClient(tmp_path, model="mtl").voice_spec("suhaya").split("|")[0].endswith("uzi_D_4s")
    assert not cbx.ChatterboxClient(tmp_path, model="mtl").voice_spec("suhaya").split("|")[0].endswith("turbo_uzi_D_4s")
    assert cbx.ChatterboxClient(tmp_path, model="nonsense").model == "turbo"


def test_turbo_is_installed_for_uzi():
    from pathlib import Path
    import pytest
    from dronedesk.speech import chatterbox_client as cbx
    root = Path(VoiceConfig().chatterbox_dir)
    if not root.exists():
        pytest.skip("no chatterbox-cpp on this machine")
    assert cbx.available(root, "turbo")


def test_trim_silence_keeps_every_sound_and_drops_the_quiet_end():
    import numpy as np
    from dronedesk.speech import chatterbox_client as cbx
    rate = cbx.RATE
    t = np.arange(rate) / rate
    word = (0.3 * np.sin(2 * np.pi * 220 * t[: rate // 2])).astype(np.float32)
    audio = np.concatenate([word, np.zeros(rate // 5, np.float32), word, np.zeros(rate, np.float32)])
    out = cbx.trim_silence(audio)
    assert len(word) * 2 + rate // 5 <= len(out) <= len(word) * 2 + rate // 5 + rate // 20


def test_without_rvc_a_phrase_waits_for_chatterbox_instead_of_loading_rvc(monkeypatch):
    import threading
    import time
    from dronedesk.speech import tts
    client = _Client(ready=False)
    sp = _speaker(client, rvc_after=False)
    sp._cbx_wanted = lambda: True
    sp._cbx_loading = True  # the load already running

    def finish():
        time.sleep(0.3)
        client.ready_now = True
        sp._cbx_loading = False

    threading.Thread(target=finish, daemon=True).start()
    started = time.monotonic()
    assert tts.Speaker._cbx_ready(sp) is True
    assert 0.2 < time.monotonic() - started < 5


def test_without_rvc_a_failure_mid_reply_starts_rvc_and_converts_the_rest(monkeypatch):
    import sys
    import types
    import numpy as np
    from dronedesk.speech import tts
    monkeypatch.setitem(sys.modules, "piper", types.SimpleNamespace(SynthesisConfig=lambda **k: types.SimpleNamespace(**k)))
    client = _Client(fail_on="Second one.")
    sp = _speaker(client, rvc_after=False)
    worker = _Rvc()
    sp._rvc_now = lambda: worker
    chunk = types.SimpleNamespace(audio_float_array=np.ones(100, np.float32), sample_rate=22050)
    sp._pieces = lambda voice, text, syn, rvc: iter([(None, chunk)])
    out = list(tts.Speaker._pieces_cbx(sp, "First one. Second one.", None, voice="piper",
                                      syn=types.SimpleNamespace(length_scale=1.0, volume=0.7)))
    assert worker.converted == [100]  # the rest went through her RVC voice, never the plain Piper one
    assert out[-1][1] is None and float(out[-1][0][0]) == 0.5


def test_rvc_lazy_only_when_chatterbox_speaks_without_it():
    from types import SimpleNamespace
    from dronedesk.speech import tts
    sp = object.__new__(tts.Speaker)
    for wanted, rvc_after, lazy in ((True, False, True), (True, True, False), (False, False, False)):
        sp._cbx_wanted = lambda w=wanted: w
        sp.config = SimpleNamespace(chatterbox_rvc=rvc_after)
        assert tts.Speaker._rvc_lazy(sp) is lazy


class _Resting:
    def __init__(self):
        self.ready_now, self.rested_after = True, None

    def rest(self, idle_s):
        self.rested_after = idle_s
        self.ready_now = False
        return True


def _rest_speaker(client):
    from types import SimpleNamespace
    from dronedesk.speech import tts
    sp = object.__new__(tts.Speaker)
    sp._cbx, sp._cbx_loading, sp._xtts, sp._swaps = client, False, None, 0
    sp._speaking = sp._taking = False
    sp.config = SimpleNamespace(chatterbox_rest_min=15, xtts_rest_min=15)  # switched on for the test
    return sp


def test_a_silent_turbo_leaves_memory_and_comes_back_when_she_is_called(monkeypatch):
    from dronedesk.speech import tts
    client = _Resting()
    sp = _rest_speaker(client)
    monkeypatch.setattr(tts.Speaker, "busy", property(lambda self: False))
    tts.Speaker.rest(sp)
    assert client.rested_after == 15 * 60
    started = []
    sp._cbx_wanted = lambda: True
    sp._xtts_wanted = lambda: False
    monkeypatch.setattr(tts.threading, "Thread", lambda target, name, daemon: type("T", (), {"start": lambda self: started.append(name)})())
    tts.Speaker.warm_up(sp)
    tts.Speaker.warm_up(sp)
    assert started == ["dronedesk-chatterbox-warm"]  # one start, while the usual voice covers the wait


def test_turbo_never_rests_while_she_speaks(monkeypatch):
    from dronedesk.speech import tts
    client = _Resting()
    sp = _rest_speaker(client)
    monkeypatch.setattr(tts.Speaker, "busy", property(lambda self: True))
    tts.Speaker.rest(sp)
    assert client.rested_after is None and client.ready_now


def test_turbo_stays_loaded_by_default():
    assert VoiceConfig().chatterbox_rest_min == 0
