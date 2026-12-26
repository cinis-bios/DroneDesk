"""Every drone speaks in her own voice. The converter is replaced by a stand-in (no torch, no model, no sound)."""

import sys
import textwrap
import threading

import numpy as np
import pytest

from dronedesk.characters import BY_ID, ROSTER
from dronedesk.config import MODELS_DIR, VoiceConfig
from dronedesk.speech.rvc_client import PITCH_BIAS, RvcClient, RvcError
from dronedesk.speech.tts import Speaker, VoiceError, check_voice
from dronedesk.ui.placement import anchored

# ------------------------------------------------------------------ who has which voice


def test_each_drone_has_her_own_model_and_nori_has_none():
    folders = [c.rvc for c in ROSTER if c.selectable]
    assert all(folders) and len(set(folders)) == len(folders)  # five drones, five different voices
    assert BY_ID["nori"].rvc == ""  # no model: the plain base voice
    assert (BY_ID["uzi"].rvc, BY_ID["uzi"].rvc_pitch) == ("uzi", 3)  # Uzi's voice is as it was


@pytest.mark.parametrize("character", [c for c in ROSTER if c.rvc], ids=lambda c: c.id)
def test_the_installed_model_is_there(character):
    folder = MODELS_DIR / "rvc" / character.rvc
    if not folder.is_dir():
        pytest.skip("voice models are not part of the project folder")
    assert list(folder.glob("*.pth")) and list(folder.glob("*.index"))


def test_the_voice_check_looks_in_the_folder_it_is_given(tmp_path):
    config = VoiceConfig(backend="rvc")
    with pytest.raises(VoiceError, match="empty_voice"):
        check_voice(config, str(tmp_path / "empty_voice"))


# -------------------------------------------------------------- the speaker follows the drone


class FakeRvc:
    def __init__(self, fail=False):
        self.calls, self.closed, self.alive, self.fail = [], False, True, fail

    def load_model(self, folder, pitch):
        if self.fail:
            raise RvcError("Не удалось загрузить голос: boom")
        self.calls.append((folder, pitch))

    def start(self):
        pass

    def close(self):
        self.closed = True
        self.alive = False


@pytest.fixture
def speaker():
    config = VoiceConfig(backend="piper")  # the constructor wants the real Piper model, nothing else
    problems = []
    s = Speaker(config, on_problem=problems.append, rvc=FakeRvc())
    s.problems = problems
    s._voice = object()  # "loaded"
    s.config.backend = "rvc"
    s._ready.set()
    started = []
    s._start_rvc = lambda: started.append(s._active_dir)  # a restart would launch the real converter
    s.started = started
    return s


def wait_for(condition, seconds=5.0):
    for _ in range(int(seconds / 0.02)):
        if condition():
            return True
        threading.Event().wait(0.02)
    return False


def settle(s):
    assert wait_for(lambda: s._ready.is_set() and s._swaps == 0), "the voice never became ready again"


def test_another_drone_loads_her_model_into_the_running_converter(speaker):
    speaker.use_voice(str(MODELS_DIR / "rvc" / "v"), 4)
    settle(speaker)
    assert speaker._rvc.calls == [(str(MODELS_DIR / "rvc" / "v"), 4)]
    assert speaker.config.rvc_model_dir.endswith("v") and speaker.config.rvc_pitch == 4  # the settings name it


def test_the_same_voice_again_reloads_nothing(speaker):
    speaker.use_voice(str(MODELS_DIR / "rvc" / "j"), 4)
    settle(speaker)
    speaker.use_voice(str(MODELS_DIR / "rvc" / "j"), 4)
    settle(speaker)
    assert len(speaker._rvc.calls) == 1


def test_speech_waits_for_the_new_voice(speaker):
    gate = threading.Event()
    original = speaker._rvc.load_model
    speaker._rvc.load_model = lambda folder, pitch: (gate.wait(5), original(folder, pitch))
    speaker.use_voice(str(MODELS_DIR / "rvc" / "n"), 0)
    assert not speaker._ready.is_set()  # anything said now is held back, not said in the old voice
    gate.set()
    settle(speaker)


def test_a_drone_without_a_model_speaks_with_the_base_voice(speaker):
    client = speaker._rvc
    speaker.use_voice(None, 0)
    settle(speaker)
    assert client.closed and speaker._rvc is None and not speaker._rvc_wanted()


def test_when_the_model_will_not_load_she_is_silent_not_somebody_else(speaker):
    speaker._rvc.fail = True
    speaker.use_voice(str(MODELS_DIR / "rvc" / "cyn"), 3)
    assert wait_for(lambda: bool(speaker.problems))
    assert "boom" in speaker.problems[0]
    assert wait_for(lambda: speaker._swaps == 0)
    assert not speaker._ready.is_set()  # no stand-in voice
    speaker.use_voice(str(MODELS_DIR / "rvc" / "cyn"), 3)  # asking again tries again
    assert wait_for(lambda: bool(speaker.started))


def test_with_re_voicing_off_the_choice_is_only_remembered(speaker):
    speaker.config.backend = "piper"
    speaker.use_voice(str(MODELS_DIR / "rvc" / "v"), 4)
    assert speaker._rvc.calls == [] and speaker._active_dir.endswith("v") and speaker._ready.is_set()


# ------------------------------------------------------- the converter client changes model


FAKE_WORKER = textwrap.dedent('''
    import os, struct, sys
    mode = os.environ.get("FAKE_MODE", "ok")
    out = os.fdopen(os.dup(1), "wb", buffering=0)
    out.write(b"RDY1")
    while True:
        head = sys.stdin.buffer.read(12)
        if len(head) < 12:
            break
        magic, rate, count = struct.unpack("<4sII", head)
        if magic == b"MDL1":
            path = sys.stdin.buffer.read(count)
            with open(os.environ["FAKE_LOG"], "ab") as log:
                log.write(path + b"|" + str(rate - 100).encode())
            if mode == "mdl_error":
                msg = b"no such model"
                out.write(b"ERR1" + struct.pack("<I", len(msg)) + msg)
            else:
                out.write(b"RDY1")
            continue
        raw = sys.stdin.buffer.read(count * 4)
        out.write(b"OK01" + struct.pack("<I", count) + raw)
''')

AUDIO = (np.sin(np.linspace(0, 200, 4000)) * 0.3).astype(np.float32)


@pytest.fixture
def client(tmp_path, monkeypatch):
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER)
    for name, size in (("a", 1), ("b", 2)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "m.pth").write_bytes(b"x" * size)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log.txt"))

    def make(mode="ok"):
        monkeypatch.setenv("FAKE_MODE", mode)
        return RvcClient(sys.executable, str(tmp_path / "a"), str(tmp_path), 3, 2, tmp_path / "cache", startup_timeout=20,
                         worker_script=str(script))

    make.tmp = tmp_path
    return make


def test_a_running_worker_loads_the_other_model_in_place(client):
    c = client()
    c.start()
    pid = c._proc.pid
    before = c._key(AUDIO, 22050)
    c.load_model(str(client.tmp / "b"), -2)
    assert c._proc.pid == pid  # the same process: torch is not loaded again
    assert (c.folder, c.pitch) == (str(client.tmp / "b"), -2)
    assert (client.tmp / "log.txt").read_bytes() == (str(client.tmp / "b") + "|-2").encode()
    assert c._key(AUDIO, 22050) != before  # another voice never picks up the first one's cached phrases
    assert np.allclose(c.convert(AUDIO, 22050), AUDIO)
    c.close()


def test_without_a_worker_the_next_start_uses_the_new_model(client):
    c = client()
    c.load_model(str(client.tmp / "b"), 4)
    assert c.alive and c.folder.endswith("b")
    c.close()


def test_a_model_that_will_not_load_is_an_error_and_leaves_no_old_voice_running(client):
    c = client("mdl_error")
    c.start()
    with pytest.raises(RvcError, match="no such model"):
        c.load_model(str(client.tmp / "b"), 4)
    assert not c.alive


def test_pitch_travels_as_an_unsigned_number():
    assert PITCH_BIAS - 24 > 0 and PITCH_BIAS + 24 < 2**32


# ----------------------------------------------------------------- where the avatar stands


AREA = (0, 0, 1535, 863)  # an available desktop: the taskbar is under the last row


def test_the_desk_stays_where_it_was_put_when_the_picture_changes_size():
    x, y = anchored((1200, 800), (230, 172), AREA)
    assert (x + 115, y + 171) == (1200, 800)  # bottom centre unchanged
    x2, y2 = anchored((1200, 800), (249, 172), AREA)  # a wider drone
    assert (x2 + 249 // 2, y2 + 171) == (1200, 800)


def test_she_is_kept_whole_on_the_screen():
    assert anchored((1530, 2000), (230, 172), AREA) == (1535 - 230 + 1, 863 - 172 + 1)  # past the corner: pulled back in
    assert anchored((1200, 860), (230, 172), AREA) == (1085, 689)  # inside: exactly where it was put
    assert anchored((10, 10), (230, 172), AREA) == (0, 0)


def test_swapping_through_all_the_drones_keeps_the_desk_in_place(tmp_path):
    """The real windows: the five installed pictures have five sizes; the desk (bottom centre) does not move."""
    import os
    import types

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication

    from dronedesk.app import DroneDeskApp as App
    from tests.conftest import REAL_DATA  # read only: the drones imported on this machine
    from dronedesk.ui.avatar import Avatar

    folders = [REAL_DATA / "avatar" / c.avatar for c in ROSTER if c.avatar]
    if not all((f / "avatar.json").is_file() for f in folders):
        pytest.skip("the characters are not imported on this machine")
    QApplication.instance() or QApplication([])
    avatar = Avatar(150, "off", None)
    saved = types.SimpleNamespace(ui=types.SimpleNamespace(x=None, y=None, corner=""), save=lambda: None)
    fake = types.SimpleNamespace(avatar=avatar, settings=saved, _edges=App._edges)
    fake._ground = types.MethodType(App._ground, fake)
    avatar.load_avatar(folders[0])
    middle = QApplication.primaryScreen().availableGeometry().center()  # the offscreen screen is small
    avatar.move(middle.x() - 100, middle.y() - 60)
    sizes = set()
    for folder in folders[1:] + folders[:1]:
        old = avatar.frameGeometry()
        keep = QPoint(old.center().x(), old.bottom() - avatar.below)  # the desk's lower edge: a tail's room under it is not "where"
        avatar.load_avatar(folder)
        App._move_to_anchor(fake, keep)
        sizes.add((avatar.width(), avatar.height()))
        now = avatar.frameGeometry()
        assert abs(now.center().x() - keep.x()) <= 1 and now.bottom() - avatar.below == keep.y()  # at most the rounding of an odd width
        assert (saved.ui.x, saved.ui.y) == (now.x(), now.y())  # remembered
    assert len(sizes) > 1  # the sizes really differed
