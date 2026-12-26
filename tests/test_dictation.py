"""Dictation anywhere (dronedesk/dictation.py, docs/V3_PLAN.md F1): hold the keys, speak, let go, and the words are written
where the cursor is. No real keyboard, clipboard or microphone here: fakes stand in for each."""

from __future__ import annotations

import dataclasses
import json
import threading

import numpy as np
import pytest

from dronedesk import dictation
from dronedesk.config import Settings
from dronedesk.dictation import (RATE, VK_CONTROL, VK_ESCAPE, Dictation, apply_words, digit_groups, pieces, tidy,
                                 write_at_cursor)

VK_D = ord("D")


# ================================================================== the words

def test_tidy_spaces_capital_and_spoken_breaks():
    assert tidy("  привет   мир  ") == "Привет мир"
    assert tidy("first line new line second line") == "First line\nSecond line"
    assert tidy("Первый абзац. Новый абзац. второй абзац") == "Первый абзац.\n\nВторой абзац"
    assert tidy("купить хлеб, новая строка, молоко") == "Купить хлеб\nМолоко"


def test_tidy_never_changes_a_number():
    for text in ("встреча в 15:30, комната 204", "call 8 800 555 35 35 new line code 0042", "version 3.2.1 new paragraph 10%"):
        assert digit_groups(tidy(text)) == digit_groups(text)
    assert "0042" in tidy("code 0042") and "15:30" in tidy("в 15:30")


def test_tidy_keeps_words_written_the_way_they_are():
    assert tidy("iPhone and macOS") == "iPhone and macOS"  # only a lower-case first word gets its capital
    assert tidy("") == "" and tidy("   ") == ""


def test_your_words_fix_close_readings_but_not_numbers_or_other_words():
    words = ["DroneDesk", "Kubernetes", "Узи"]
    assert apply_words("open drondesk now", words) == "open DroneDesk now"
    assert apply_words("deploy to kubernetis today", words) == "deploy to Kubernetes today"
    assert apply_words("скажи узи привет", words) == "скажи Узи привет"
    assert apply_words("room 204", words) == "room 204"
    assert apply_words("the desk is ready", words) == "the desk is ready"  # far from every word of theirs: as it was


def test_your_words_take_two_word_names_whole():
    assert apply_words("ask ivan petrof about it", ["Ivan Petrov"]) == "ask Ivan Petrov about it"
    assert apply_words("ivan, petrof", ["Ivan Petrov"]) == "ivan, petrof"  # a comma between: not one name


# ================================================================== the sound

def _speech(seconds: float, gaps: list[float] = ()) -> bytes:
    """Loud sound for `seconds`, quiet (a breath) around each time in `gaps`."""
    t = np.arange(int(seconds * RATE)) / RATE
    wave = (np.sin(2 * np.pi * 220 * t) * 12000).astype(np.float32)
    for at in gaps:
        wave[int((at - 0.15) * RATE):int((at + 0.15) * RATE)] = 0
    return wave.astype(np.int16).tobytes()


def test_long_dictation_is_cut_at_its_quietest_moments():
    pcm = _speech(30, gaps=[9.0, 20.0])
    parts = pieces(pcm)
    assert b"".join(parts) == pcm  # nothing lost, nothing twice
    assert all(len(p) / (2 * RATE) <= 12.01 for p in parts)
    first = len(parts[0]) / (2 * RATE)
    assert 8.8 <= first <= 9.2  # cut in the breath, not in the middle of a word


def test_short_dictation_is_one_piece():
    pcm = _speech(5)
    assert pieces(pcm) == [pcm]


# ================================================================== the clipboard and the keys

class FakeBoard:
    def __init__(self, content=None, private=False, saveable=True, puts=True):
        self.content = list(content or [(13, "user's own copy".encode("utf-16-le") + b"\0\0")])
        self._private, self.saveable, self.puts = private, saveable, puts
        self.history: list[str] = []

    def private(self):
        return self._private

    def save(self):
        return list(self.content) if self.saveable else None

    def put(self, text):
        if not self.puts:
            return False
        self.content = [(13, text.encode("utf-16-le") + b"\0\0")]
        self.history.append(text)
        return True

    def restore(self, saved):
        self.content = list(saved)


class FakeKeys:
    def __init__(self, board=None):
        self.held: set[int] = set()
        self.board = board
        self.pasted: list[str] = []
        self.typed: list[str] = []
        self.fail_paste = False

    def down(self, vk):
        return vk in self.held

    def paste(self):
        if self.fail_paste:
            raise OSError("blocked")
        self.pasted.append(self.board.content[0][1][:-2].decode("utf-16-le"))

    def type(self, text):
        self.typed.append(text)


def test_paste_gives_the_clipboard_back_as_it_was():
    board = FakeBoard()
    before = list(board.content)
    keys = FakeKeys(board)
    assert write_at_cursor("Hello there", board, keys, sleep=lambda _s: None) == "pasted"
    assert keys.pasted == ["Hello there"] and not keys.typed
    assert board.content == before


def test_a_private_clipboard_is_never_read_or_replaced():
    board = FakeBoard(private=True)
    before = list(board.content)
    keys = FakeKeys(board)
    assert write_at_cursor("secret-free words", board, keys, sleep=lambda _s: None) == "typed"
    assert keys.typed == ["secret-free words"] and not board.history and board.content == before


def test_a_clipboard_too_big_to_hold_is_left_alone_and_the_words_are_typed():
    board = FakeBoard(saveable=False)
    keys = FakeKeys(board)
    assert write_at_cursor("words", board, keys, sleep=lambda _s: None) == "typed"
    assert not board.history


def test_paste_waits_for_ctrl_and_alt_to_be_let_go():
    board = FakeBoard()
    keys = FakeKeys(board)
    keys.held = {VK_CONTROL}
    slept: list[float] = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 3:
            keys.held.clear()  # the user lets go

    write_at_cursor("words", board, keys, sleep=sleep, clock=lambda: 0.0)
    assert keys.pasted == ["words"] and len(slept) >= 3


def test_keys_that_cannot_be_pressed_there_leave_the_words_on_the_clipboard():
    board = FakeBoard()
    keys = FakeKeys(board)
    keys.fail_paste = True
    assert write_at_cursor("words", board, keys, sleep=lambda _s: None) == "clipboard"
    assert board.history == ["words"]


# ================================================================== the dictation itself

class FakeListener:
    def __init__(self, ready=True, text="привет новая строка мир"):
        self.ready, self.text = ready, text
        self.dictating = False
        self.pcm = b""
        self.read: list[tuple[int, str]] = []

    def begin_dictation(self):
        if self.ready:
            self.dictating = True
        return self.ready

    def end_dictation(self):
        self.dictating = False
        return self.pcm

    def read_dictation(self, pcm, language, on_text):
        self.read.append((len(pcm), language))
        on_text(self.text)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def _dictation(listener=None, **over):
    clock, keys, written, said, problems, chimes = Clock(), FakeKeys(), [], [], [], []
    listener = listener if listener is not None else FakeListener()
    d = Dictation(lambda: listener, keys=keys, write=written.append, status=said.append, problem=problems.append,
                  chime=chimes.append, clock=clock, **over)
    return d, listener, keys, clock, written, said, problems, chimes


def test_hold_speak_let_go_writes_the_words():
    d, listener, keys, clock, written, said, _problems, chimes = _dictation()
    keys.held = {VK_D}
    d.pressed(VK_D)
    assert d.state == "hold" and listener.dictating and chimes == ["start"]
    clock.now += 2.5
    d.tick()
    assert "0:02" in said[-1]
    listener.pcm = b"\0\0" * int(RATE * 2.5)
    keys.held.clear()
    d.tick()
    assert written == ["Привет\nМир"] and d.state == "idle" and not listener.dictating
    assert chimes == ["start", "stop"] and listener.read == [(len(listener.pcm), "auto")]


def test_a_short_tap_keeps_dictating_until_the_next_press():
    d, listener, keys, clock, written, *_ = _dictation()
    keys.held = {VK_D}
    d.pressed(VK_D)
    clock.now += 0.15
    keys.held.clear()
    d.tick()
    assert d.state == "tap" and listener.dictating  # let go quickly: a tap
    clock.now += 6
    d.tick()
    assert d.state == "tap" and not written
    listener.pcm = b"\0\0" * int(RATE * 6)
    d.pressed(VK_D)  # the second press ends it
    assert written and d.state == "idle"


def test_esc_throws_it_away():
    d, listener, keys, clock, written, said, _problems, chimes = _dictation()
    keys.held = {VK_D}
    d.pressed(VK_D)
    clock.now += 1
    keys.held = {VK_D, VK_ESCAPE}
    d.tick()
    assert d.state == "idle" and not written and not listener.read and chimes[-1] == "cancel"
    assert "cancel" in said[-1].lower() or "отмен" in said[-1].lower()


def test_a_slip_of_the_finger_writes_nothing():
    d, listener, keys, clock, written, *_ = _dictation()
    keys.held = {VK_D}
    d.pressed(VK_D)
    clock.now += 0.5
    listener.pcm = b"\0\0" * int(RATE * 0.2)  # a fraction of a second of sound
    keys.held.clear()
    d.tick()  # 0.5 s is over the tap time: it ends
    assert not written and not listener.read and d.state == "idle"


def test_no_hearing_means_a_plain_explanation():
    problems: list[str] = []
    d = Dictation(lambda: None, keys=FakeKeys(), write=lambda _t: None, problem=problems.append, chime=lambda _k: None)
    d.pressed(VK_D)
    assert d.state == "idle" and problems and ("hearing" in problems[0] or "слух" in problems[0].lower())


def test_hearing_still_loading_is_said_and_nothing_starts():
    d, listener, _keys, _clock, _written, _said, problems, chimes = _dictation(FakeListener(ready=False))
    d.pressed(VK_D)
    assert d.state == "idle" and problems and not chimes


def test_the_longest_dictation_is_written_when_its_time_is_up():
    d, listener, keys, clock, written, *_ = _dictation(longest=lambda: 30)
    keys.held = {VK_D}
    d.pressed(VK_D)
    listener.pcm = b"\0\0" * int(RATE * 30)
    clock.now += 31
    d.tick()
    assert written and d.state == "idle"


def test_a_late_reading_of_an_older_dictation_is_not_written():
    class Slow(FakeListener):
        def read_dictation(self, pcm, language, on_text):
            self.later = on_text  # comes back later

    listener = Slow()
    d, _l, keys, clock, written, *_ = _dictation(listener)
    keys.held = {VK_D}
    d.pressed(VK_D)
    listener.pcm = b"\0\0" * RATE
    clock.now += 1
    keys.held.clear()
    d.tick()
    first = listener.later
    keys.held = {VK_D}
    d.pressed(VK_D)  # still reading: it says so and does not start another
    assert d.state == "reading"
    d.finish("", None)  # the reading came back empty
    assert d.state == "idle" and not written
    first("старые слова")
    assert not written


def test_no_sounds_when_they_are_off():
    d, _listener, keys, clock, _written, _said, _problems, chimes = _dictation(sounds=lambda: False)
    keys.held = {VK_D}
    d.pressed(VK_D)
    assert chimes == []


def test_the_language_is_passed_to_the_recogniser():
    d, listener, keys, clock, *_ = _dictation(language=lambda: "en")
    keys.held = {VK_D}
    d.pressed(VK_D)
    listener.pcm = b"\0\0" * RATE
    clock.now += 1
    keys.held.clear()
    d.tick()
    assert listener.read[-1][1] == "en"


# ================================================================== the listener's side

def _listener(qwen=None, model=object()):
    from dronedesk.speech.stt import Listener

    listener = Listener.__new__(Listener)
    listener._open, listener._reset, listener._switch, listener._stop = (threading.Event() for _ in range(4))
    listener._qwen, listener._model = qwen, model
    listener._epoch = 0
    listener._dictation, listener._dictation_lock, listener._mic_for_dictation = None, threading.Lock(), False
    listener.on_dictation_partial = None
    listener._partial_busy = False
    return listener


def test_while_dictating_nothing_heard_is_a_command_and_the_sound_is_kept():
    import queue

    from dronedesk.speech.stt import BLOCK, Endpointer

    listener = _listener()
    listener._open.set()
    listener.config = Settings().stt
    listener.deaf_source = None
    listener.listening_source = lambda: True
    listener._endpointer = Endpointer()
    listener._generation = listener._latest = 0
    commands: list[int] = []
    listener._finished = lambda pcm, *_r: commands.append(len(pcm))
    listener._worker = type("Now", (), {"submit": lambda self, fn, *a: fn(*a)})()
    assert listener.begin_dictation()
    loud = (np.ones(BLOCK) * 0.3 * 32767).astype(np.int16).tobytes()
    blocks: queue.Queue[bytes] = queue.Queue()
    for _ in range(40):
        blocks.put(loud)
    fed = [0]

    def on_level(_value):
        fed[0] += 1
        if fed[0] >= 40:
            listener._stop.set()

    listener.on_level = on_level
    listener._pump(blocks)
    pcm = listener.end_dictation()
    assert len(pcm) == 40 * len(loud) and not commands


def test_sleeping_mid_dictation_keeps_the_microphone_until_it_ends():
    listener = _listener()
    assert listener.begin_dictation()  # she was asleep: the microphone opens for the dictation
    assert listener._open.is_set() and listener._mic_for_dictation
    listener.close_mic()  # something puts her to sleep meanwhile
    assert listener._open.is_set()
    listener.end_dictation()
    assert not listener._open.is_set()  # and now it closes, as it was


def test_no_recogniser_yet_no_dictation():
    listener = _listener(qwen=None, model=None)
    assert not listener.begin_dictation() and listener._dictation is None


def test_a_qwen_reading_follows_the_dictation_language_and_puts_it_back():
    seen: list[str] = []

    class Qwen:
        language = "Russian"

        def transcribe(self, audio, max_new_tokens=96, max_seconds=8.0):
            seen.append(self.language)
            assert max_seconds >= 8.0 and max_new_tokens > 16
            return "hello"

    listener = _listener(qwen=Qwen(), model=None)
    got: list[str] = []
    listener._read_dictation(b"\0\0" * RATE * 3, "en", got.append)
    listener._read_dictation(b"\0\0" * RATE * 3, "auto", got.append)
    assert seen == ["English", ""] and listener._qwen.language == "Russian" and got == ["hello", "hello"]


# ================================================================== settings

def test_dictation_settings_survive_a_save():
    s = Settings()
    s.dictation.hotkey, s.dictation.words, s.dictation.language = "ctrl+alt+w", ["Uzi", "DroneDesk"], "ru"
    again = Settings._from_dict(json.loads(json.dumps(dataclasses.asdict(s))))
    assert (again.dictation.hotkey, again.dictation.words, again.dictation.language) == ("ctrl+alt+w", ["Uzi", "DroneDesk"], "ru")
    assert Settings().dictation.hotkey == "ctrl+alt+d" and Settings().phone.enabled is False


def test_the_chimes_are_small_wav_files(tmp_path, monkeypatch):
    played: list[str] = []
    import winsound

    monkeypatch.setattr(winsound, "PlaySound", lambda path, _flags: played.append(path))
    dictation.chime("start", tmp_path)
    assert played and (tmp_path / "sounds" / "dictation_start.wav").stat().st_size < 20_000


@pytest.mark.parametrize("spec", ["ctrl+alt+d"])
def test_the_default_keys_parse(spec):
    from dronedesk.ui.hotkey import parse

    assert parse(spec)[1] == VK_D
