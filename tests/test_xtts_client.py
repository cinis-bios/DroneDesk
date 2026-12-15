"""The XTTS client against a stand-in worker that speaks the same protocol (no model, no torch): chunks, stopping in the
middle of a phrase, the cache, a voice that fails, a worker that dies. And the Speaker's use of it."""

import os
import struct
import subprocess
import sys
import textwrap
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.config import VoiceConfig  # noqa: E402
from dronedesk.speech.tts import Speaker, VoiceError, check_voice  # noqa: E402
from dronedesk.speech.xtts_client import MAX_CHARS, XttsClient, XttsError, line_key, speakable, split_for_voice  # noqa: E402

WORKER = textwrap.dedent('''
    import os, struct, sys, threading, time, queue
    args = sys.argv[1:]
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    inp = sys.stdin.buffer
    if "--die-at-start" in os.environ.get("FAKE", ""):
        sys.exit(2)
    out.write(b"RDY1")
    def read(n):
        d = b""
        while len(d) < n:
            p = inp.read(n - len(d))
            if not p:
                raise EOFError
            d += p
        return d
    jobs, stop = queue.Queue(), threading.Event()
    def reader():
        try:
            while True:
                m = read(4)
                if m == b"STOP":
                    stop.set()
                elif m == b"VOX1":
                    jobs.put(("voice", read(struct.unpack("<I", read(4))[0]).decode()))
                elif m == b"TTS1":
                    speed, n = struct.unpack("<II", read(8))
                    voice = read(n).decode()
                    jobs.put(("tts", voice, read(struct.unpack("<I", read(4))[0]).decode()))
        except EOFError:
            jobs.put(None)
    threading.Thread(target=reader, daemon=True).start()
    while True:
        job = jobs.get()
        if job is None:
            sys.exit(0)
        if job[0] == "voice":
            if "bad" in job[1]:
                m = b"no such voice"
                out.write(b"ERR1" + struct.pack("<I", len(m)) + m)
            else:
                out.write(b"RDY1")
            continue
        _k, voice, text = job
        stop.clear()
        if text == "умри":
            os._exit(3)
        if text == "ошибка":
            m = "сломалось".encode()
            out.write(b"ERR1" + struct.pack("<I", len(m)) + m)
            continue
        for i in range(6 if text.startswith("длинно") else 2):
            if stop.is_set():
                break
            samples = struct.pack("<100f", *([0.5] * 100))
            out.write(b"CHK1" + struct.pack("<I", 100) + samples)
            time.sleep(0.03)
        out.write(b"END1")
''')


@pytest.fixture
def client(tmp_path):
    worker = tmp_path / "fake_worker.py"
    worker.write_text(WORKER, encoding="utf-8")
    made = XttsClient(sys.executable, "model", str(worker), cache_dir=tmp_path / "cache", startup_timeout=20)
    yield made
    made.close()


def test_a_phrase_comes_in_chunks_then_from_the_cache(client, tmp_path):
    chunks = list(client.speak("привет", "voice"))
    assert [len(c) for c in chunks] == [100, 100] and chunks[0].dtype == np.float32
    assert len(list((tmp_path / "cache").glob("*.npy"))) == 1
    worker = client._proc
    again = list(client.speak("привет", "voice"))
    assert len(again) == 1 and len(again[0]) == 200  # whole, from disk
    assert np.allclose(again[0], 0.5, atol=1e-2) and client._proc is worker


def test_another_voice_is_another_recording(client, tmp_path):
    list(client.speak("привет", "models/voices/uzi"))
    list(client.speak("привет", "models/voices/v"))
    assert len(list((tmp_path / "cache").glob("*.npy"))) == 2


def test_a_prerendered_line_is_used_without_the_worker(client, tmp_path):
    voice = tmp_path / "uzi"
    (voice / "lines").mkdir(parents=True)
    np.save(voice / "lines" / f"{line_key('готово', 1.0)}.npy", np.ones(50, np.float16), allow_pickle=False)
    assert [len(c) for c in client.speak("готово", str(voice))] == [50]
    assert not client.alive  # the model was not even started


def test_leaving_a_phrase_halfway_does_not_poison_the_next_one(client, tmp_path):
    stream = client.speak("длинно длинно", "voice")
    next(stream)
    stream.close()
    assert list((tmp_path / "cache").glob("*.npy")) == []  # half a phrase is not stored
    chunks = list(client.speak("следующая", "voice"))
    assert [len(c) for c in chunks] == [100, 100]


def test_cancel_from_another_thread_ends_the_phrase_early(client):
    client.start()
    stream = client.speak("длинно длинно", "voice")
    got = [next(stream)]
    client.cancel()
    got += list(stream)
    assert len(got) < 6


def test_an_error_is_said_and_the_next_phrase_works(client):
    with pytest.raises(XttsError, match="сломалось"):
        list(client.speak("ошибка", "voice"))
    assert len(list(client.speak("дальше", "voice"))) == 2


def test_a_worker_that_dies_is_reported_and_restarted(client):
    with pytest.raises(XttsError):
        list(client.speak("умри", "voice"))
    assert not client.alive
    assert len(list(client.speak("снова", "voice"))) == 2


def test_a_worker_that_cannot_start_is_a_russian_error(tmp_path, monkeypatch):
    worker = tmp_path / "w.py"
    worker.write_text("import sys; sys.exit(2)", encoding="utf-8")
    with pytest.raises(XttsError, match="не загрузилась"):
        XttsClient(sys.executable, "m", str(worker), startup_timeout=10).start()


def test_a_voice_that_fails_to_load(client):
    client.load_voice("good")
    with pytest.raises(XttsError, match="no such voice"):
        client.load_voice("bad")


def test_long_text_is_cut_where_it_can_be_said():
    long = "Первая фраза короткая. " + ("очень длинное перечисление, " * 12).strip() + " И конец."
    pieces = split_for_voice(long)
    assert all(len(p) <= MAX_CHARS for p in pieces)
    assert " ".join(pieces).replace("  ", " ") == long
    assert split_for_voice("слово" * 100)[0]  # no space to cut at: still cut
    assert split_for_voice("") == []


def test_times_are_spelled_out():
    assert speakable("Записала: в 15:00, созвон") == "Записала: в 15 часов, созвон"
    assert speakable("Сейчас 7:05 «утра»") == "Сейчас 7 5 утра"
    assert line_key("а", 1.0) != line_key("а", 1.1) and line_key("а", 1.0) != line_key("б", 1.0)


def test_latin_words_are_said_in_russian_letters():
    assert speakable("Открываю YouTube") == "Открываю ютуб"
    assert speakable("Я V, а это N") == "Я ви, а это эн"
    assert speakable("Включаю Imagine Dragons") == "Включаю имагине драгонс"


def test_the_final_stop_goes_and_only_it():
    assert speakable("Таймер запущен.") == "Таймер запущен"
    assert speakable("Ладно... ") == "Ладно"
    assert speakable("Т.е. всё хорошо.") == "Т.е. всё хорошо"
    assert speakable("Правда?") == "Правда?" and speakable("Ура!") == "Ура!"


def test_check_voice_for_xtts(tmp_path):
    (tmp_path / "v.onnx").write_bytes(b"x")
    (tmp_path / "v.onnx.json").write_text("{}", encoding="utf-8")
    config = VoiceConfig(backend="xtts", model_path=str(tmp_path / "v.onnx"), xtts_python=str(tmp_path / "нет"), xtts_model_dir=str(tmp_path))
    with pytest.raises(VoiceError, match="venv-xtts"):
        check_voice(config)
    (tmp_path / "python.exe").write_bytes(b"x")
    config.xtts_python = str(tmp_path / "python.exe")
    with pytest.raises(VoiceError, match="model.pth"):
        check_voice(config)
    (tmp_path / "model.pth").write_bytes(b"x")
    check_voice(config)


class FakeClient:
    alive = True

    def __init__(self):
        self.calls, self.cancelled = [], 0

    def speak(self, text, voice, speed=1.0):
        self.calls.append((text, voice))

        def stream():
            for _ in range(3):
                yield np.ones(240, np.float32)

        return stream()

    def cancel(self):
        self.cancelled += 1

    def close(self):
        pass

    def start(self):
        pass

    def load_voice(self, folder):
        pass


class FakePiper:
    class config:
        sample_rate = 22050


def make_speaker(tmp_path, volume=1.0):
    (tmp_path / "v.onnx").write_bytes(b"x")
    (tmp_path / "v.onnx.json").write_text("{}", encoding="utf-8")
    (tmp_path / "python.exe").write_bytes(b"x")
    (tmp_path / "model.pth").write_bytes(b"x")
    config = VoiceConfig(backend="xtts", model_path=str(tmp_path / "v.onnx"), xtts_python=str(tmp_path / "python.exe"),
                         xtts_model_dir=str(tmp_path), volume=volume)
    speaker = Speaker(config)
    speaker._voice = FakePiper()
    speaker._xtts = FakeClient()
    speaker._xtts_voice = "voices/uzi"
    speaker._ensure_stream = lambda rate: None
    speaker._ready.set()
    return speaker


def test_the_speaker_says_every_sentence_in_the_active_voice(tmp_path):
    speaker = make_speaker(tmp_path, volume=0.5)
    assert speaker._say_xtts(speaker._xtts, "Раз. Два.", speaker._generation)
    assert [c for c in speaker._xtts.calls] == [("Раз.", "voices/uzi"), ("Два.", "voices/uzi")]
    assert len(speaker._buffer) == 240 * 6 and np.allclose(speaker._buffer, 0.5)  # the volume is applied here


def test_a_sentence_starts_only_when_enough_of_it_is_ready(tmp_path):
    speaker = make_speaker(tmp_path)
    speaker._xtts_pace = 2.0
    text = "Сорок два знака примерно столько здесь, да."
    lead = speaker._lead_seconds(text, 1.0)
    assert 0 < lead < len(text) / 14.0  # about half of it at this pace
    seen = []

    class Slow(FakeClient):
        def speak(self, text, voice, speed=1.0):
            def stream():
                for _ in range(5):
                    seen.append(len(speaker._buffer))  # what had reached the player when each chunk arrived
                    yield np.ones(int(24000 * 0.6), np.float32)

            return stream()

    assert speaker._say_xtts(Slow(), text, speaker._generation)
    assert seen[0] == 0 and seen[1] == 0  # nothing played from the first chunks
    assert seen[-1] > 0  # and it did start before the end
    assert len(speaker._buffer) == int(24000 * 0.6) * 5  # nothing was lost


def test_a_fast_machine_starts_at_once(tmp_path):
    speaker = make_speaker(tmp_path)
    speaker._xtts_pace = 0.8
    assert speaker._lead_seconds("Любая длинная фраза здесь.", 1.0) == 0.0


def test_a_short_phrase_that_ends_before_the_lead_is_still_played(tmp_path):
    speaker = make_speaker(tmp_path)
    speaker._xtts_pace = 50.0  # hopelessly slow
    assert speaker._say_xtts(speaker._xtts, "Длинная фраза, которой не хватит на запас.", speaker._generation)
    assert len(speaker._buffer) == 240 * 3


def test_stop_ends_the_phrase_and_tells_the_worker(tmp_path):
    speaker = make_speaker(tmp_path)
    generation = speaker._generation
    speaker.stop()
    assert speaker._xtts.cancelled == 1
    assert speaker._say_xtts(speaker._xtts, "Раз.", generation) is False


def test_a_drone_without_a_voice_folder_speaks_with_the_base_voice(tmp_path):
    speaker = make_speaker(tmp_path)
    speaker._xtts_voice = None
    assert not speaker._xtts_wanted()
    speaker._xtts_voice = "voices/v"
    assert speaker._xtts_wanted()


def test_changing_the_drone_keeps_speech_waiting_until_her_voice_is_there(tmp_path):
    speaker = make_speaker(tmp_path)
    speaker.use_voice(None, 0, "voices/v")
    deadline = time.time() + 3
    while not speaker.ready and time.time() < deadline:
        time.sleep(0.01)
    assert speaker.ready and speaker._xtts_voice == "voices/v"


def test_a_phrase_on_its_way_to_the_speakers_counts_as_busy(tmp_path):
    """Opening the audio output takes a second. She used to be taken as finished in that second, and went back to sleep."""
    speaker = make_speaker(tmp_path)
    release = __import__("threading").Event()
    entered = __import__("threading").Event()

    def slow_output(rate):
        entered.set()
        release.wait(3)

    speaker._ensure_stream = slow_output
    speaker.say("Фраза.")
    assert entered.wait(3)
    assert speaker._requests.empty() and not speaker.speaking
    assert speaker.busy
    release.set()


def test_the_protocol_frames_match_the_real_worker():
    """The real worker's source uses the frames the client expects: they are written by hand in two places."""
    source = open(os.path.join(os.path.dirname(__file__), "..", "scripts", "xtts_worker.py"), encoding="utf-8").read()
    for frame in ("RDY1", "CHK1", "END1", "ERR1", "TTS1", "VOX1", "STOP"):
        assert f'b"{frame}"' in source
    assert struct.calcsize("<II") == 8 and subprocess  # (imports used)


def _voice_threads():
    import threading

    return sum(1 for t in threading.enumerate() if t.name == "dronedesk-tts" and t.is_alive())


def test_a_device_that_stops_taking_sound_does_not_leave_her_speaking_for_ever(tmp_path, monkeypatch):
    """Headphones pulled out: nothing takes the audio any more. She must not stay "speaking" (and so deaf) for ever."""
    import time

    from dronedesk.speech import tts

    monkeypatch.setattr(tts, "DRAIN_STALL_S", 0.1)
    before = _voice_threads()
    speaker = make_speaker(tmp_path)  # its output is a stub: the buffer never gets shorter
    ended = []
    speaker.on_end = ended.append
    speaker.say("Раз.")
    deadline = time.time() + 10
    while (speaker.busy or not ended) and time.time() < deadline:
        time.sleep(0.02)
    assert ended == [False] and not speaker.busy and len(speaker._buffer) == 0
    speaker.close()  # and the thread ends with the speaker
    while _voice_threads() > before and time.time() < deadline:
        time.sleep(0.02)
    assert _voice_threads() == before
