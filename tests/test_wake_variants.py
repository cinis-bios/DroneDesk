"""The wake name is judged on its own (assistant._strip_wake), apart from the command transcription.

Real failures: both recognisers heard "Нори" as "Мари" ("мари поставь музыку имэджин драгонс" was dropped as not
addressed to her), "Ну ари", "Нари". A looser rule must not wake her on ordinary speech: a weak shape counts
only in front of a command that would actually run.
"""

import pytest

from test_assistant import world  # noqa: F401  (fixture)


@pytest.mark.parametrize("said", ["нори открой телеграм", "Нори, открой телеграм", "мари открой телеграм", "нари открой телеграм",
                                  "норе открой телеграм", "мори открой телеграм", "ноль открой телеграм"])
def test_the_name_as_it_was_heard_wakes_her_before_a_command(world, said):
    assistant, ran, *_ = world
    assistant.on_final(said)
    assert ran == [("open", "tg")]


@pytest.mark.parametrize("said", ["мари дала мне книгу", "мари пошла домой", "нари такая красивая", "мори сегодня тепло",
                                  "открой телеграм"])
def test_ordinary_speech_with_a_name_like_word_does_not(world, said):
    assistant, ran, *_ = world
    assistant.on_final(said)
    assert ran == []


def test_a_name_like_word_alone_is_not_a_command(world):
    assistant, ran, *_ = world
    assistant.on_final("мари")
    assert ran == []


def test_the_second_reading_can_supply_the_name_the_first_missed(world):
    """GigaAM heard 'кори', Whisper 'Нори': the name is judged on both texts."""
    assistant, ran, *_ = world
    assistant.on_final("кори открой телеграм", "Нори, открой телеграм")
    assert ran == [("open", "tg")]
