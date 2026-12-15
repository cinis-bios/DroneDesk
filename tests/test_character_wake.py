"""The wake word belongs to the ACTIVE drone: Uzi answers to "Узи", not to "Джей"; only a command switches her.

The short names were probed through Qwen3-ASR with a synthetic voice (not the user's): "Джей" came back as "джей",
"Ви" as "Для"/"Вы", "Эн" as "От кого"/"Н,", "Син" was dropped. So "вы"/"н" are weak forms (count only before a
command that runs) and the user can add their own forms per character in settings (wake.extra).
"""

import pytest

from dronedesk.characters import BY_ID
from test_assistant import world  # noqa: F401  (fixture)


def use(assistant, character_id):
    assistant.set_character(BY_ID[character_id])


@pytest.mark.parametrize("who,said", [
    ("uzi", "узи открой телеграм"), ("uzi", "Uzi, открой телеграм"), ("uzi", "узи дурман открой телеграм"),
    ("v", "ви открой телеграм"), ("v", "V, открой телеграм"),
    ("n", "эн открой телеграм"), ("n", "N открой телеграм"),
    ("j", "джей открой телеграм"), ("j", "J, открой телеграм"), ("j", "джейоткрой телеграм"),
    ("cyn", "син открой телеграм"), ("cyn", "цин открой телеграм"),
    ("nori", "нори открой телеграм"), ("nori", "норе открой телеграм"),
])
def test_the_active_drone_wakes_on_her_name_and_aliases(world, who, said):
    assistant, ran, *_ = world
    use(assistant, who)
    assistant.on_final(said)
    assert ran == [("open", "tg")]


@pytest.mark.parametrize("who,said", [("uzi", "джей открой телеграм"), ("uzi", "нори открой телеграм"),
                                      ("j", "узи открой телеграм"), ("v", "эн открой телеграм"),
                                      ("n", "мари открой телеграм")])
def test_another_drones_name_does_nothing(world, who, said):
    assistant, ran, *_ = world
    use(assistant, who)
    assistant.on_final(said)
    assert ran == [] and assistant.character.id == who  # not run, and not switched either


@pytest.mark.parametrize("who,said", [("v", "вы открой телеграм"), ("n", "н открой телеграм")])
def test_a_weak_mishearing_counts_only_in_front_of_a_command(world, who, said):
    assistant, ran, *_ = world
    use(assistant, who)
    assistant.on_final(said)
    assert ran == [("open", "tg")]


@pytest.mark.parametrize("who,said", [("v", "вы сегодня придёте"), ("v", "вы"), ("n", "н да"),
                                      ("uzi", "узина дача"), ("j", "джейсон пришёл"), ("cyn", "сын пошёл в школу")])
def test_ordinary_speech_does_not_wake_her(world, who, said):
    assistant, ran, *_ = world
    use(assistant, who)
    assistant.on_final(said)
    assert ran == []


def test_the_users_own_form_wakes_only_that_drone(world):
    assistant, ran, *_ = world
    assistant.settings.wake.extra = {"v": ["вишка"]}
    use(assistant, "v")
    assistant.on_final("вишка открой телеграм")
    use(assistant, "n")
    assistant.on_final("вишка открой телеграм")
    assert ran == [("open", "tg")]


def test_switching_is_an_explicit_command_and_takes_effect_at_once(world):
    assistant, ran, *_ = world
    switched = []
    assistant.on_character = switched.append
    use(assistant, "uzi")
    assistant.on_final("узи переключись на джей")
    assert switched == ["j"] and assistant.character.id == "j"
    assistant.on_final("узи открой телеграм")  # the old name no longer wakes her
    assert ran == []
    assistant.on_final("джей открой телеграм")
    assert ran == [("open", "tg")]


@pytest.mark.parametrize("said", ["узи смени персонажа на ви", "узи переключись на V", "узи позови эн"])
def test_the_switch_command_understands_both_alphabets(world, said):
    assistant, *_ = world
    use(assistant, "uzi")
    assistant.on_final(said)
    assert assistant.character.id in ("v", "n")


def test_nori_cannot_be_switched_to_until_her_avatar_exists(world):
    assistant, *_ = world
    use(assistant, "uzi")
    assistant.on_final("узи переключись на нори")
    assert assistant.character.id == "uzi"


def test_switching_to_a_window_is_still_a_window_command(world):
    assistant, *_ = world
    outcome = assistant.engine.match("переключись на следующее окно")
    assert getattr(outcome, "tool", None) != "assistant.character"


def test_one_phrase_runs_once(world):
    assistant, ran, *_ = world
    use(assistant, "j")
    assistant.on_final("джей открой телеграм", "Джей, открой телеграм")  # two readings of the same phrase
    assert ran == [("open", "tg")]
