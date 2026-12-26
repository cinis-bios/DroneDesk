"""English lines rendered ahead of time (models/voices/<id>/lines_en/<key>.wav) are played instead of Piper + RVC."""
import wave
from types import SimpleNamespace

import numpy as np

from dronedesk import i18n
from dronedesk.speech import tts
from dronedesk.speech.tts import RVC_RATE, Speaker, en_line_key, ready_line, ru_line_key


def _write(folder, text, seconds=0.5, rate=RVC_RATE):
    samples = (np.sin(np.arange(int(seconds * rate)) / 9) * 8000).astype(np.int16)
    with wave.open(str(folder / f"{en_line_key(text)}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())


class FakeVoice:
    def __init__(self):
        self.said = []

    def synthesize(self, text, syn_config=None):
        self.said.append(text)
        yield SimpleNamespace(audio_float_array=np.zeros(100, np.float32), sample_rate=22050)


def _speaker(folder, rvc_wanted=False):
    speaker = Speaker.__new__(Speaker)
    speaker._ready_folder = lambda: folder
    speaker._rvc_wanted = lambda: rvc_wanted
    return speaker


def test_recorded_lines_play_while_her_converter_is_still_starting(tmp_path):
    _write(tmp_path, "Done.")
    _write(tmp_path, "On it.")
    voice = FakeVoice()
    pieces = list(_speaker(tmp_path, rvc_wanted=True)._pieces(voice, "Done. On it.", None, rvc=None))
    assert [ready is not None for ready, _ in pieces] == [True, True] and voice.said == []


def test_all_recorded_knows_when_no_conversion_is_needed(tmp_path):
    _write(tmp_path, "Done.")
    _write(tmp_path, "On it. Don't thank me.")
    speaker = _speaker(tmp_path, rvc_wanted=True)
    assert speaker._all_recorded("Done.")
    assert speaker._all_recorded("On it. Don't thank me.")  # the whole reply is one file
    assert not speaker._all_recorded("Done. Timer set for 7 minutes.")
    assert not speaker._all_recorded("")
    assert not _speaker(None, rvc_wanted=True)._all_recorded("Done.")


def test_key_ignores_spacing():
    assert en_line_key("Hey.  What do you need? ") == en_line_key("Hey. What do you need?")
    assert en_line_key("Done.") != en_line_key("Done!")


def test_ready_line_reads_only_finished_files_at_the_voice_rate(tmp_path):
    _write(tmp_path, "Done.")
    _write(tmp_path, "Paused.", rate=16000)
    (tmp_path / f"{en_line_key('Next.')}.part").write_bytes(b"half")
    audio = ready_line(tmp_path, "Done.")
    assert audio is not None and audio.dtype == np.float32 and len(audio) == RVC_RATE // 2
    assert ready_line(tmp_path, "Paused.") is None  # another rate: not one of hers
    assert ready_line(tmp_path, "Next.") is None  # still being written
    assert ready_line(None, "Done.") is None


def test_whole_reply_on_disk_is_not_synthesised(tmp_path):
    _write(tmp_path, "Opening YouTube. Don't thank me.")
    voice = FakeVoice()
    pieces = list(_speaker(tmp_path)._pieces(voice, "Opening YouTube. Don't thank me.", None, rvc=object()))
    assert len(pieces) == 1 and pieces[0][0] is not None
    assert voice.said == []


def test_sentences_on_disk_mix_with_synthesised_ones(tmp_path):
    _write(tmp_path, "Done.")
    voice = FakeVoice()
    pieces = list(_speaker(tmp_path)._pieces(voice, "Done. Timer set for 7 minutes.", None, rvc=object()))
    assert [ready is not None for ready, _ in pieces] == [True, False]
    assert voice.said == ["Timer set for 7 minutes."]


def test_without_rvc_or_folder_piper_says_it_all(tmp_path):
    _write(tmp_path, "Done.")
    voice = FakeVoice()
    assert [r for r, _ in _speaker(tmp_path)._pieces(voice, "Done.", None, rvc=None)] == [None]
    voice = FakeVoice()
    assert [r for r, _ in _speaker(None)._pieces(voice, "Done.", None, rvc=object())] == [None]
    assert voice.said == ["Done."]


def test_folder_follows_the_language(tmp_path, monkeypatch):
    (tmp_path / "voices" / "uzi" / "lines_en").mkdir(parents=True)
    monkeypatch.setattr("dronedesk.config.MODELS_DIR", tmp_path)
    speaker = Speaker.__new__(Speaker)
    speaker._xtts_voice = None
    speaker._active_dir = str(tmp_path / "rvc" / "en" / "uzi")
    saved = i18n._state["lang"]
    try:
        i18n._state["lang"] = "en"
        assert speaker._ready_folder() == tmp_path / "voices" / "uzi" / "lines_en"
        i18n._state["lang"] = "ru"
        assert speaker._ready_folder() is None  # she has no Russian lines yet
        (tmp_path / "voices" / "uzi" / "lines_ru").mkdir()
        speaker._active_dir = str(tmp_path / "rvc" / "uzi")
        assert speaker._ready_folder() == tmp_path / "voices" / "uzi" / "lines_ru"
        speaker._active_dir, speaker._xtts_voice = None, str(tmp_path / "voices" / "uzi" / "ref.wav")  # the XTTS backend
        assert speaker._ready_folder() == tmp_path / "voices" / "uzi" / "lines_ru"
        i18n._state["lang"] = "en"
        speaker._xtts_voice, speaker._active_dir = None, str(tmp_path / "rvc" / "en" / "v")  # no folder for her
        assert speaker._ready_folder() is None
    finally:
        i18n._state["lang"] = saved
    assert tts  # the module under test


def test_russian_lines_use_their_own_key_and_folder(tmp_path):
    folder = tmp_path / "lines_ru"
    folder.mkdir()
    samples = (np.sin(np.arange(RVC_RATE // 2) / 9) * 8000).astype(np.int16)
    with wave.open(str(folder / f"{ru_line_key('Ну привет.')}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RVC_RATE)
        w.writeframes(samples.tobytes())
    assert ru_line_key("Ну  привет. ") == ru_line_key("Ну привет.")
    assert ru_line_key("Ну привет.") != en_line_key("Ну привет.")
    assert ready_line(folder, "Ну привет.") is not None
    assert ready_line(folder, "Пока.") is None


def test_xtts_path_plays_a_rendered_line_without_synthesis(tmp_path):
    folder = tmp_path / "lines_ru"
    folder.mkdir()
    samples = (np.sin(np.arange(RVC_RATE // 4) / 9) * 8000).astype(np.int16)
    for text in ("Готово.",):
        with wave.open(str(folder / f"{ru_line_key(text)}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RVC_RATE)
            w.writeframes(samples.tobytes())

    class NoSynthesis:
        def speak(self, *args, **kwargs):
            raise AssertionError("must not synthesise a line that is on disk")

    speaker = Speaker.__new__(Speaker)
    speaker._ready_folder = lambda: folder
    speaker.config = SimpleNamespace(volume=1.0, speed=1.0)
    speaker._buffer = np.zeros(0, np.float32)
    import threading
    speaker._buffer_lock = threading.Lock()
    assert speaker._say_xtts(NoSynthesis(), "Готово.", 0) is True
    assert len(speaker._buffer) == RVC_RATE // 4
