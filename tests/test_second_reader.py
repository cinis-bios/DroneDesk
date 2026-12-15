"""Whisper as the second reader: which of its answers are used. MOCKED: no model is loaded here."""

import pytest

from dronedesk.speech.stt import usable_second_reading


@pytest.mark.parametrize("text", ["Продолжение следует...", "Субтитры сделал DimaTorzok", "", "...", "ну"])
def test_noise_hallucinations_are_dropped(text):
    assert usable_second_reading(text, "нори открой дискорд") == ""


def test_the_same_text_is_not_a_second_opinion():
    assert usable_second_reading("Нори открой дискорд", "нори открой дискорд") == ""


def test_a_different_reading_is_kept():
    assert usable_second_reading("Нори, включи Imagine Dragons.", "нори включи имэджин драгонс") == "Нори, включи Imagine Dragons."


def test_the_prompt_read_back_on_noise_is_dropped_but_the_same_words_said_aloud_are_not():
    from dronedesk.speech.stt import sounds_like_a_call

    assert usable_second_reading("Нори, включи Imagine Dragons.", "ы") == ""  # nothing like it was heard
    assert usable_second_reading("Нори, включи Imagine Dragons.", "мари включи имэджин драгонс") != ""
    assert sounds_like_a_call("мари поставь музыку") and not sounds_like_a_call("нори поставь музыку") and not sounds_like_a_call("привет всем")
