"""Hearing check shows what was heard even when it was not addressed to DroneDesk; mixed-alphabet words are repaired.

MOCKED recognisers, as in test_second_pass.py.
"""

import pytest

from dronedesk.assistant import State
from dronedesk.speech.stt import unmix_script

from test_assistant import world  # noqa: F401  (fixture)


@pytest.mark.parametrize(
    "heard,fixed",
    [("imagine дraгons", "imagine dragons"), ("включи imagine dragons", "включи imagine dragons"),
     ("беливер", "беливер"), ("open discord", "open discord"), ("дискорд", "дискорд"), ("sкриншот", "скриншот"),
     ("", "")],
)
def test_unmix_script(heard, fixed):
    assert unmix_script(heard) == fixed


def test_hearing_check_shows_the_text_even_when_not_addressed(world):  # noqa: F811
    assistant, ran, speaker, _l, ui, ai, _c = world
    assistant.settings.stt.diagnostic = True
    assistant.state = State.WAITING
    assistant.on_final("imagine dragons")  # no «нори»: nothing runs, but she shows what she heard
    kind, text = ui.bubbles[-1]
    assert kind == "diag" and "imagine dragons" in text
    assert ran == [] and ai.calls == [] and speaker.said == []


def test_hearing_check_for_an_addressed_phrase_shows_the_understanding(world):  # noqa: F811
    assistant, ran, _s, _l, ui, _ai, _c = world
    assistant.settings.stt.diagnostic = True
    assistant.on_final("нори открой телеграм")
    text = ui.bubbles[-1][1]
    assert "Услышала" in text and "apps.open" in text
    assert ran == []  # still executes nothing
