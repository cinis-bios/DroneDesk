"""Where a phrase starts and ends, and how a reading is combined with another one when two are given.

MOCKED: no model is loaded here. Real recognition is scripts/audio_check.py.
"""

from dronedesk.assistant import State
from dronedesk.speech.stt import Endpointer

from test_assistant import world  # noqa: F401  (fixture)

QUIET, LOUD = b"\x00\x00" * 1600, b"\x40\x00" * 1600


def run(ep, pattern, take=True):
    """pattern like "q10 l8 q6": blocks of quiet/loud; returns the events seen. Like the listener,
    it takes the phrase away when one has ended (take=False leaves it for the test to inspect)."""
    events = []
    for part in pattern.split():
        for _ in range(int(part[1:])):
            event = ep.feed(LOUD if part[0] == "l" else QUIET, part[0] == "l")
            if event:
                events.append(event)
                if take and event in ("end", "drop"):
                    ep.take()
    return events


def test_a_phrase_starts_after_two_loud_blocks_and_ends_after_half_a_second_of_quiet():
    ep = Endpointer()
    assert run(ep, "q20 l8 q4", take=False) == ["start"]
    assert run(ep, "q1", take=False) == ["end"]


def test_the_beginning_of_the_first_word_is_kept():
    ep = Endpointer()
    run(ep, "q30 l8 q5", take=False)
    phrase = ep.take()
    # five blocks of pre-roll + the loud blocks: the syllable that was still below the threshold is inside
    assert len(phrase) >= (Endpointer().preroll + 8) * len(QUIET)


def test_a_click_is_not_a_phrase():
    ep = Endpointer()
    events = run(ep, "q20 l2 q6")  # 200 ms: a knock
    assert events == ["start", "drop"]


def test_a_single_loud_block_never_starts_anything():
    assert run(Endpointer(), "q10 l1 q10") == []


def test_a_pause_inside_a_phrase_does_not_end_it():
    ep = Endpointer()
    assert run(ep, "q10 l5 q3 l5 q5") == ["start", "end"]  # 300 ms pause is part of the phrase


def test_a_monologue_is_cut_at_the_limit():
    ep = Endpointer(max_blocks=50)
    assert "end" in run(ep, "q5 l200")  # a very long speech is read in pieces: the cut is an ordinary "end"


def test_the_closing_silence_is_trimmed_and_the_detector_starts_over():
    ep = Endpointer()
    run(ep, "q10 l10 q5", take=False)
    phrase = ep.take()
    assert len(phrase) < (Endpointer().preroll + 10 + 5) * len(QUIET)
    assert not ep.active and ep.take() == b""


# ----------------------------------------------------------------- combining two readings


def test_the_command_is_taken_from_the_accurate_reading(world):  # noqa: F811
    assistant, ran, *_ = world
    assistant.on_final("нори открой телегам", "ноль открой телеграм")
    assert ran == [("open", "tg")]


def test_the_garbled_name_in_the_accurate_reading_is_dropped(world):  # noqa: F811
    assistant, ran, _s, _l, _ui, ai, _c = world
    assistant.on_final("нори расскажи что такое дерево", "ноль расскажи что такое дерево")
    assert ai.calls == ["расскажи что такое дерево"]


def test_without_a_second_reading_nothing_changes(world):  # noqa: F811
    assistant, ran, *_ = world
    assistant.on_final("нори открой телеграм")
    assert ran == [("open", "tg")]


def test_a_command_the_first_reading_understood_is_not_broken_by_a_worse_second_one(world):  # noqa: F811
    assistant, ran, *_ = world
    assistant.on_final("нори открой телеграм", "ноль откройте граммы")
    assert ran == [("open", "tg")]


def test_the_name_is_still_required(world):  # noqa: F811
    assistant, ran, _s, _l, _ui, ai, _c = world
    assistant.on_final("открой телеграм", "открой телеграм")
    assert ran == [] and ai.calls == []


def test_a_follow_up_command_without_the_name(world):  # noqa: F811
    assistant, ran, _s, _l, _ui, _ai, clock = world
    assistant.on_final("нори открой телеграм")
    assistant.speech_finished()
    clock.now += 2
    ran.clear()
    assistant.on_final("открой ютуб")
    assert ran == [("web", "https://www.youtube.com")]
    assert assistant.state is not State.OFF
